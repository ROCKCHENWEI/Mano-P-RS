"""Hugging Face Hub access for the Mano-P upgrade pipeline.

The mirror endpoint is always honoured (``HF_ENDPOINT`` env var, then
``--endpoint``), because direct huggingface.co access is blocked on this host.
Every call is bounded in wall-clock time and falls back to a stdlib HTTP
backend, so a flaky mirror degrades into a readable error instead of a hang.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

DEFAULT_ENDPOINT = "https://hf-mirror.com"
AUTHOR = "Mininglamp-2718"
HTTP_TIMEOUT = 30
HTTP_ATTEMPTS = 3
HUB_CALL_TIMEOUT = 45  # wall-clock bound for a single Hub API call
# The mirror's WAF rejects unknown/short user agents (403) and sometimes stalls
# the TLS handshake, so the stdlib fallback uses a browser-like UA and retries.
HTTP_UA = "Mozilla/5.0 (compatible; mano-upgrade/1.0)"


class HubError(RuntimeError):
    """Raised when the Hugging Face API cannot be reached or understood."""


@dataclass
class RepoInfo:
    """A Hub repository, normalised across the HfApi and urllib backends."""

    repo_id: str
    created_at: str = ""
    sha: str = ""
    total_bytes: int = 0
    file_count: int = 0

    @property
    def basename(self) -> str:
        return self.repo_id.split("/")[-1]


class time_limit:
    """Bound a blocking call on Unix with a repeating SIGALRM.

    The mirror occasionally stalls the TLS handshake and the HTTP client
    retries internally, which can hang the CLI for minutes. A repeating alarm
    interrupts the retry loop so the caller can degrade to another backend.
    """

    def __init__(self, seconds: int) -> None:
        self.seconds = seconds
        self._previous = None
        self._armed = False

    def __enter__(self) -> "time_limit":
        def handler(_signum, _frame):
            raise TimeoutError(f"Hub 调用超过 {self.seconds}s 未完成")

        try:
            self._previous = signal.signal(signal.SIGALRM, handler)
            signal.setitimer(signal.ITIMER_REAL, self.seconds, self.seconds)
            self._armed = True
        except (AttributeError, ValueError, OSError):
            self._armed = False  # not the main thread, or no SIGALRM support
        return self

    def __exit__(self, *_exc) -> bool:
        if self._armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, self._previous)
        return False


def resolve_endpoint(args: argparse.Namespace) -> str:
    """Pick the Hub endpoint: --endpoint > HF_ENDPOINT > default mirror."""
    if getattr(args, "endpoint", None):
        return args.endpoint.rstrip("/")
    env = os.environ.get("HF_ENDPOINT", "").strip()
    return env.rstrip("/") if env else DEFAULT_ENDPOINT


def _hf_api(endpoint: str):
    """Return an HfApi bound to `endpoint`, or None when it is unavailable."""
    try:
        from huggingface_hub import HfApi
    except Exception:
        return None
    try:
        return HfApi(endpoint=endpoint)
    except Exception:
        return None


def _http_json(url: str):
    """GET a JSON document with the stdlib, retrying transient mirror errors."""
    last_error: Exception | None = None
    for attempt in range(HTTP_ATTEMPTS):
        request = urllib.request.Request(url, headers={"User-Agent": HTTP_UA})
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - retried below
            last_error = exc
            if attempt + 1 < HTTP_ATTEMPTS:
                # Rate limiting (429) needs a longer pause than a flaky socket.
                delay = 5.0 * (attempt + 1) if "429" in str(exc) else 1.5 * (attempt + 1)
                time.sleep(delay)
    assert last_error is not None
    raise last_error


def list_author_models(endpoint: str) -> list[RepoInfo]:
    """List every Mano-CUA repository published by AUTHOR.

    Tries the HfApi backend first and falls back to the plain REST endpoint so
    the tool keeps working when huggingface_hub is missing.
    """
    api = _hf_api(endpoint)
    api_error: Exception | None = None
    if api is not None:
        try:
            infos = []
            with time_limit(HUB_CALL_TIMEOUT):
                for model in api.list_models(author=AUTHOR, search="Mano-CUA", full=True):
                    created = getattr(model, "created_at", None)
                    infos.append(
                        RepoInfo(repo_id=model.id, created_at=str(created) if created else "")
                    )
            return infos
        except Exception as exc:  # noqa: BLE001 - degraded to the urllib backend
            api_error = exc

    try:
        query = urllib.parse.urlencode(
            {"author": AUTHOR, "search": "Mano-CUA", "limit": 100, "full": "true"}
        )
        payload = _http_json(f"{endpoint}/api/models?{query}")
        infos = []
        for entry in payload:
            repo_id = str(entry.get("id") or entry.get("modelId") or "")
            if repo_id:
                infos.append(RepoInfo(repo_id=repo_id, created_at=str(entry.get("createdAt") or "")))
        return infos
    except Exception as exc:  # noqa: BLE001 - both backends failed
        detail = f"{type(exc).__name__}: {exc}"
        if api_error is not None:
            detail = f"{type(api_error).__name__}: {api_error} | urllib fallback: {detail}"
        raise HubError(detail) from exc


def fetch_repo_info(endpoint: str, repo_id: str) -> RepoInfo:
    """Fetch metadata (canonical id, sha, total size) for one repository.

    The Hub redirects renamed repositories, so the returned repo_id is the
    canonical one — that is what the download must use.
    """
    api = _hf_api(endpoint)
    if api is not None:
        try:
            with time_limit(HUB_CALL_TIMEOUT):
                info = api.model_info(repo_id, files_metadata=True)
            return RepoInfo(
                repo_id=info.id or repo_id,
                created_at=str(getattr(info, "created_at", "") or ""),
                sha=info.sha or "",
                total_bytes=sum((s.size or 0) for s in (info.siblings or [])),
                file_count=len(info.siblings or []),
            )
        except Exception:  # noqa: BLE001 - fall through to the urllib backend
            pass

    try:
        query = urllib.parse.urlencode({"blobs": "true"})
        payload = _http_json(f"{endpoint}/api/models/{repo_id}?{query}")
    except Exception as exc:  # noqa: BLE001
        raise HubError(f"{type(exc).__name__}: {exc}") from exc

    siblings = payload.get("siblings") or []
    return RepoInfo(
        repo_id=str(payload.get("id") or payload.get("modelId") or repo_id),
        created_at=str(payload.get("createdAt") or ""),
        sha=str(payload.get("sha") or ""),
        total_bytes=sum(int(s.get("size") or 0) for s in siblings),
        file_count=len(siblings),
    )
