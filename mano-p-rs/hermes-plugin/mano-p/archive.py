"""Run archive for the mano_p tool: log + final screenshot + metadata per task."""

from __future__ import annotations

import json
import os
import re
import shutil
import time

try:  # package import (Hermes loader) — falls back to a plain import elsewhere
    from .runtime import _cfg_int, _project_root
except ImportError:  # pragma: no cover
    from runtime import _cfg_int, _project_root

LOG_ROOT = os.path.join(_project_root(), "logs")
DEFAULT_LOG_RETENTION_DAYS = 14


def _prune_logs(retention_days: int) -> int:
    """Remove day folders older than the retention window."""
    removed = 0
    try:
        cutoff = time.time() - retention_days * 86400
        for name in os.listdir(LOG_ROOT):
            path = os.path.join(LOG_ROOT, name)
            if os.path.isdir(path) and os.path.getmtime(path) < cutoff:
                shutil.rmtree(path, ignore_errors=True)
                removed += 1
    except OSError:
        pass
    return removed


def log_status(prune: bool = False) -> dict:
    """Report the archive footprint; optionally drop expired day folders.

    ``prune`` is off by default so a read-only caller never deletes anything.
    """
    info = {"root": LOG_ROOT, "retention_days": DEFAULT_LOG_RETENTION_DAYS,
            "days": 0, "files": 0, "expired_days": 0, "removed_days": 0}
    try:
        retention = _cfg_int("log_retention_days", DEFAULT_LOG_RETENTION_DAYS, 1, 365)
        info["retention_days"] = retention
        if not os.path.isdir(LOG_ROOT):
            return info
        cutoff = time.time() - retention * 86400
        names = [name for name in os.listdir(LOG_ROOT)
                 if os.path.isdir(os.path.join(LOG_ROOT, name))]
        info["days"] = len(names)
        info["files"] = sum(len(files) for _r, _d, files in os.walk(LOG_ROOT))
        info["expired_days"] = sum(
            1 for name in names
            if os.path.getmtime(os.path.join(LOG_ROOT, name)) < cutoff)
        if prune:
            info["removed_days"] = _prune_logs(retention)
    except OSError:
        pass
    return info


def _archive_run(task: str, output: str, evidence: "str | None", meta: dict) -> dict:
    """Persist log + screenshot + metadata under mano-P/logs/<date>/."""
    try:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        day_dir = os.path.join(LOG_ROOT, time.strftime("%Y-%m-%d"))
        os.makedirs(day_dir, exist_ok=True)
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", task).strip("-")[:32] or "task"
        stem = f"{stamp}-{slug}"
        log_path = os.path.join(day_dir, stem + ".log")
        with open(log_path, "w", encoding="utf-8") as handle:
            handle.write(output or "")
        meta_path = os.path.join(day_dir, stem + ".json")
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump(meta, handle, ensure_ascii=False, indent=2)
        shot_path = None
        if evidence and os.path.isfile(evidence):
            shot_path = os.path.join(day_dir, stem + ".png")
            shutil.move(evidence, shot_path)
        _prune_logs(_cfg_int("log_retention_days", DEFAULT_LOG_RETENTION_DAYS, 1, 365))
        return {"log_file": log_path, "metadata_file": meta_path, "screenshot": shot_path}
    except Exception as exc:
        return {"archive_error": f"{type(exc).__name__}: {exc}"}
