"""Local filesystem state for the Mano-P upgrade pipeline.

Covers the model directories under ``Model/``, the CLI registry at
``~/.mano/config.json`` (atomic write + backup), and the download step.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime

from . import HF_CLI, MANO_CONFIG, MODEL_DIR, VENV_DIR, human_bytes
from .hub import HubError

MIN_MODEL_BYTES = 1024 ** 3  # 1 GiB floor for a believable model directory


def read_mano_config() -> dict:
    """Load ~/.mano/config.json (the CLI's hard-coded registry)."""
    try:
        with open(MANO_CONFIG, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError as exc:
        raise HubError(f"{MANO_CONFIG} not found — is mano-cua installed?") from exc
    except json.JSONDecodeError as exc:
        raise HubError(f"{MANO_CONFIG} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise HubError(f"{MANO_CONFIG} does not contain a JSON object")
    return data


def write_mano_config(updates: dict) -> dict:
    """Atomically update ~/.mano/config.json.

    The new content is written to a temp file inside the same directory, then
    fsync'd and moved over the target with os.replace(). A reader either sees
    the old file or the new one, never a truncated write.
    """
    config = read_mano_config()
    config.update(updates)
    directory = os.path.dirname(MANO_CONFIG)
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".config.json.tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(config, handle, indent=2, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copymode(MANO_CONFIG, tmp_path)
        os.replace(tmp_path, MANO_CONFIG)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise
    return config


def backup_mano_config() -> str:
    """Copy the current config to config.json.bak-<timestamp>; return its path."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = f"{MANO_CONFIG}.bak-{stamp}"
    shutil.copy2(MANO_CONFIG, backup_path)
    return backup_path


def dir_size(path: str) -> int:
    """Total size of every regular file below `path`."""
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            full = os.path.join(root, name)
            try:
                if not os.path.islink(full):
                    total += os.path.getsize(full)
            except OSError:
                continue
    return total


def local_commit_sha(model_dir: str) -> str:
    """Read the commit sha recorded by a previous `hf download` in this dir.

    Returns an empty string when the directory was not produced by the Hub CLI.
    """
    meta_dir = os.path.join(model_dir, ".cache", "huggingface", "download")
    if not os.path.isdir(meta_dir):
        return ""
    shas = set()
    try:
        names = os.listdir(meta_dir)
    except OSError:
        return ""
    for name in names:
        if not name.endswith(".metadata"):
            continue
        try:
            with open(os.path.join(meta_dir, name), encoding="utf-8") as handle:
                first = handle.readline().strip()
        except OSError:
            continue
        if first:
            shas.add(first)
    return shas.pop() if len(shas) == 1 else ""


def validate_model_dir(model_dir: str) -> tuple[bool, list[str], int]:
    """Check that a directory looks like a usable MLX model.

    Returns (ok, problems, total_bytes).
    """
    problems: list[str] = []
    if not os.path.isdir(model_dir):
        return False, [f"目录不存在: {model_dir}"], 0

    config_path = os.path.join(model_dir, "config.json")
    if not os.path.isfile(config_path):
        problems.append("缺少 config.json")
    else:
        try:
            with open(config_path, encoding="utf-8") as handle:
                json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            problems.append(f"config.json 不可解析: {exc}")

    weights = []
    for root, _dirs, files in os.walk(model_dir):
        if os.path.basename(root) == ".cache":
            continue
        for name in files:
            if name.endswith(".safetensors"):
                weights.append(os.path.join(root, name))
    if not weights:
        problems.append("缺少 .safetensors 权重文件")

    total = dir_size(model_dir)
    if total < MIN_MODEL_BYTES:
        problems.append(f"总体积 {human_bytes(total)} < 1 GB，疑似下载不完整")

    return (not problems), problems, total


def info_matches(model_dir: str, local_sha: str, remote_sha: str) -> bool:
    """True when a local directory holds exactly the remote commit."""
    if not model_dir or not remote_sha or not local_sha:
        return False
    return local_sha == remote_sha


def find_reusable_dir(sha: str) -> str:
    """Find a local model directory that already holds the given commit sha."""
    if not sha or not os.path.isdir(MODEL_DIR):
        return ""
    try:
        entries = sorted(os.listdir(MODEL_DIR))
    except OSError:
        return ""
    for name in entries:
        candidate = os.path.join(MODEL_DIR, name)
        if os.path.isdir(candidate) and local_commit_sha(candidate) == sha:
            return candidate
    return ""


def download_model(repo_id: str, target_dir: str, endpoint: str) -> None:
    """Download `repo_id` into `target_dir` with the Hub CLI (resumable)."""
    if not os.path.isfile(HF_CLI):
        raise HubError(
            f"找不到 {HF_CLI} — 请先在 {VENV_DIR} 中安装 huggingface_hub "
            f"(pip install huggingface_hub)"
        )
    os.makedirs(target_dir, exist_ok=True)
    env = os.environ.copy()
    env["HF_ENDPOINT"] = endpoint
    print(f"[下载] hf download {repo_id} -> {target_dir}")
    print(f"[下载] HF_ENDPOINT={endpoint}")
    proc = subprocess.run(
        [HF_CLI, "download", repo_id, "--local-dir", target_dir], env=env, check=False
    )
    if proc.returncode != 0:
        raise HubError(f"hf download 失败，退出码 {proc.returncode}")
