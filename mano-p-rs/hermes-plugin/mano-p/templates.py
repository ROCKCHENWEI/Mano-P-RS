"""Task-template library for the mano_p tool.

Templates capture the phrasing that actually worked on this machine (the
difference between 2/3 passes and 3/3 passes on the WeChat flow was wording).
The library lives in <project>/templates/index.json and is the
single source of truth — the Claude Code skill only points at it.
"""

from __future__ import annotations

import json
import os
import re

try:  # package import (Hermes loader) — falls back to a plain import elsewhere
    from .runtime import _project_root
except ImportError:  # pragma: no cover
    from runtime import _project_root

TEMPLATE_DIR = os.path.join(_project_root(), "templates")
INDEX_PATH = os.path.join(TEMPLATE_DIR, "index.json")
VERIFIED_LOG = os.path.join(TEMPLATE_DIR, "_verified.jsonl")

_PLACEHOLDER = re.compile(r"\{(TEXT\d*|TARGET)\}")


def load_index() -> dict:
    try:
        with open(INDEX_PATH, encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return {"templates": []}


def list_templates() -> list:
    """All templates, each carrying the library-wide common pitfalls."""
    index = load_index()
    common = list(index.get("common_pitfalls") or [])
    templates = index.get("templates") or []
    for template in templates:
        merged = list(common) + [p for p in (template.get("pitfalls") or []) if p not in common]
        template["pitfalls"] = merged
    return templates


def get_template(template_id: str) -> dict:
    for template in list_templates():
        if template.get("id") == template_id:
            return template
    raise KeyError(template_id)


def suggest(app_name: str) -> list:
    """Templates that fit *app_name* (case-insensitive app match).

    Used to make the template the default path: a caller that only knows the
    target app gets pointed at the phrasing that already works here instead of
    improvising one.
    """
    needle = (app_name or "").strip().lower()
    if not needle:
        return []
    hits = []
    for template in list_templates():
        candidates = [str(template.get("app") or "").lower()]
        title = str(template.get("title") or "").lower()
        keywords = [str(word).lower() for word in (template.get("keywords") or [])]
        if any(needle in name or name in needle for name in candidates if name):
            hits.append(template)
        elif needle in title:
            hits.append(template)
        elif any(needle in word or word in needle for word in keywords):
            hits.append(template)
    return hits


def placeholders(template: dict) -> list:
    found = []
    texts = [template.get("expected_result") or ""] + list(template.get("steps") or [])
    texts += list(template.get("expected_all") or [])
    count = template.get("expected_count") or {}
    if count.get("phrase"):
        texts.append(str(count["phrase"]))
    for text in texts:
        for name in _PLACEHOLDER.findall(text):
            if name not in found:
                found.append(name)
    return found


def expand(template_id: str, values: dict) -> tuple:
    """Render a template into (task_text, expected_result).

    Raises KeyError when a placeholder has no value — expanding a template with
    a missing value would silently produce an unverifiable task.
    """
    task, expected, _extras = expand_full(template_id, values)
    return task, expected


def expand_full(template_id: str, values: dict) -> tuple:
    """Render a template into (task_text, expected_result, extras).

    ``extras`` carries the optional verification hints the template declares:
    ``expected_all`` (every value must be visible) and ``expected_count``
    (a phrase that must appear at least N times).
    """
    template = get_template(template_id)
    missing = [name for name in placeholders(template)
               if not str(values.get(name, "")).strip()]
    if missing:
        raise KeyError("模板 %s 缺少占位值: %s" % (template_id, ", ".join(missing)))

    def render(text: str) -> str:
        return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), text or "")

    task = ",".join(render(step) for step in template.get("steps") or [])
    expected = render(template.get("expected_result") or "")

    extras = {}
    if template.get("expected_all"):
        extras["expected_all"] = [render(item) for item in template["expected_all"]]
    if template.get("expected_count"):
        count = dict(template["expected_count"])
        if count.get("phrase"):
            count["phrase"] = render(str(count["phrase"]))
        extras["expected_count"] = count
    return task, expected, extras


def record_verified(app, task, expected_result) -> None:
    """Append a successful task phrasing to the verified-usage log."""
    try:
        os.makedirs(TEMPLATE_DIR, exist_ok=True)
        with open(VERIFIED_LOG, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "app": app, "task": task, "expected_result": expected_result,
            }, ensure_ascii=False) + "\n")
    except OSError:
        pass
