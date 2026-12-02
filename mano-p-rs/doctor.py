#!/usr/bin/env python3
"""Mano-P local deployment health check.

Usage: python3 <project>/doctor.py [-v]

Exit code: 0 = all critical checks pass, 1 = at least one critical check failed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

HOME = os.path.expanduser("~")
# The project locates itself: this file's directory IS the project root, so the
# checkout can live anywhere.
PROJECT = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(PROJECT, "Model")
VENV_DIR = os.path.join(PROJECT, "venv")
TESSDATA_DIR = os.path.join(PROJECT, "tessdata")
MANO_CONFIG = os.path.join(HOME, ".mano/config.json")
def _hermes_plugin_dir() -> str:
    """Where the Hermes plugin lives (standard install first, dev checkout second)."""
    for candidate in (os.path.join(HOME, ".hermes/plugins/mano-p"),
                      os.path.join(HOME, "Documents/Coding/hermes/plugins/mano-p")):
        if os.path.isdir(candidate):
            return candidate
    return os.path.join(HOME, ".hermes/plugins/mano-p")


HERMES_PLUGIN = _hermes_plugin_dir()
CLAUDE_SKILL = os.path.join(HOME, ".claude/skills/mano-cua/SKILL.md")
LOG_DIR = os.path.join(PROJECT, "logs")

RESULTS: list[tuple[str, str, str]] = []


def record(level: str, name: str, detail: str = "") -> None:
    RESULTS.append((level, name, detail))


def run(cmd: list, timeout: int = 60) -> tuple:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def check_cli() -> None:
    path = shutil.which("mano-cua")
    if not path:
        record("FAIL", "mano-cua CLI", "not on PATH — brew install Mininglamp-AI/tap/mano-cua")
        return
    code, out = run([path, "check"], timeout=90)
    if code == 0 and "Local mode is ready" in out:
        record("PASS", "mano-cua CLI", path)
    else:
        record("FAIL", "mano-cua CLI", out.strip().replace("\n", " | ")[:200])


def check_config_paths() -> None:
    try:
        with open(MANO_CONFIG, encoding="utf-8") as handle:
            config = json.load(handle)
    except Exception as exc:
        record("FAIL", "CLI config", f"{MANO_CONFIG} unreadable: {exc}")
        return
    python_path = str(config.get("python-path") or "")
    model_path = str(config.get("default-model-path") or "")
    if not python_path.startswith(VENV_DIR):
        record("FAIL", "venv path", f"python-path={python_path!r} — expected under {VENV_DIR}")
    elif not os.path.isfile(python_path):
        record("FAIL", "venv path", f"python-path={python_path!r} does not exist")
    else:
        record("PASS", "venv path", python_path)
    if not model_path.startswith(MODEL_DIR):
        record("FAIL", "model path", f"default-model-path={model_path!r} — expected under {MODEL_DIR}")
    elif not os.path.isdir(model_path):
        record("FAIL", "model path", f"{model_path!r} does not exist")
    else:
        record("PASS", "model path", model_path)


def check_model_weights() -> None:
    """Count the weights of the *registered* model, not every model on disk."""
    configured = ""
    try:
        with open(os.path.join(HOME, ".mano/config.json"), encoding="utf-8") as handle:
            configured = json.load(handle).get("default-model-path") or ""
    except Exception:
        pass
    scan_root = configured if (configured and os.path.isdir(configured)) else MODEL_DIR
    if not os.path.isdir(scan_root):
        record("FAIL", "model weights", f"{scan_root} missing")
        return
    total = 0
    found = False
    for root, _dirs, files in os.walk(scan_root):
        for name in files:
            if name.endswith(".safetensors"):
                found = True
                total += os.path.getsize(os.path.join(root, name))
    label = os.path.basename(scan_root.rstrip("/"))
    if found:
        record("PASS", "model weights", f"{label}: {total / 1024 ** 3:.1f} GB of safetensors")
    else:
        record("FAIL", "model weights", "no .safetensors found under Model/")


def check_venv_imports() -> None:
    python = os.path.join(VENV_DIR, "bin/python3")
    if not os.path.isfile(python):
        record("FAIL", "venv imports", f"{python} missing")
        return
    code, out = run([python, "-c", "import mlx, mlx_vlm; print('ok')"], timeout=120)
    if code == 0 and "ok" in out:
        record("PASS", "venv imports", "mlx + mlx_vlm importable")
    else:
        record("FAIL", "venv imports", out.strip()[:200])


def check_ocr() -> None:
    if not shutil.which("tesseract"):
        record("FAIL", "tesseract", "not installed — brew install tesseract")
    else:
        record("PASS", "tesseract", shutil.which("tesseract"))
    for lang in ("chi_sim.traineddata", "eng.traineddata"):
        path = os.path.join(TESSDATA_DIR, lang)
        if os.path.isfile(path):
            record("PASS", f"tessdata {lang}", f"{os.path.getsize(path) / 1024 ** 2:.1f} MB")
        else:
            record("FAIL", f"tessdata {lang}", f"{path} missing")


def check_frontends() -> None:
    for name in ("plugin.yaml", "__init__.py", "tools.py", "runtime.py",
                 "guardrails.py", "archive.py", "verify.py"):
        path = os.path.join(HERMES_PLUGIN, name)
        if os.path.isfile(path):
            record("PASS", f"hermes plugin {name}", HERMES_PLUGIN)
        else:
            record("FAIL", f"hermes plugin {name}", f"{path} missing")
    if shutil.which("hermes"):
        code, out = run(["hermes", "plugins", "list"], timeout=90)
        if "mano-p" in out and "enabled" in out:
            record("PASS", "hermes plugin enabled", "mano-p enabled")
        else:
            record("WARN", "hermes plugin enabled", "hermes plugins list did not show mano-p as enabled")
    else:
        record("WARN", "hermes plugin enabled", "hermes CLI not on PATH")
    if os.path.isfile(CLAUDE_SKILL):
        record("PASS", "claude code skill", CLAUDE_SKILL)
    else:
        record("FAIL", "claude code skill", f"{CLAUDE_SKILL} missing")


def check_permissions() -> None:
    """Screen Recording can be probed; Accessibility cannot be probed silently."""
    probe = os.path.join("/tmp", "mano-doctor-probe.png")
    try:
        run(["screencapture", "-x", probe], timeout=30)
        if os.path.isfile(probe) and os.path.getsize(probe) > 5000:
            record("PASS", "screen recording", f"probe capture ok ({os.path.getsize(probe)} bytes)")
        else:
            record("FAIL", "screen recording",
                   "probe capture empty — grant Screen Recording to this terminal app")
    finally:
        if os.path.exists(probe):
            os.remove(probe)
    record("INFO", "accessibility", "cannot probe silently — verify with a real task or "
                                    "system settings > privacy > accessibility")


def check_daemon() -> None:
    """The resident daemon is optional: it only saves per-task startup time."""
    socket_path = os.path.join(HOME, ".mano/daemon.sock")
    if not os.path.exists(socket_path):
        record("INFO", "resident daemon", "not running (optional) — start with "
                                          + os.path.join(PROJECT, "daemon", "daemonctl.sh"))
        return
    try:
        import socket
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(5)
            client.connect(socket_path)
            client.sendall(b'{"cmd":"ping"}\n')
            data = client.recv(65536).decode("utf-8", "replace")
        payload = json.loads(data.splitlines()[0]) if data.strip() else {}
        if payload.get("ok"):
            record("PASS", "resident daemon", "running — tasks skip the ~12s model reload")
        else:
            record("WARN", "resident daemon", f"socket present but ping failed: {data[:80]}")
    except Exception as exc:
        record("WARN", "resident daemon", f"socket present but unreachable: {exc}")


def check_logs() -> None:
    if not os.path.isdir(LOG_DIR):
        record("INFO", "task archive", f"{LOG_DIR} not created yet (first run will create it)")
        return
    days = sorted(os.listdir(LOG_DIR))
    count = sum(len(files) for _root, _dirs, files in os.walk(LOG_DIR))
    retention = 14
    try:
        import yaml
        with open(os.path.expanduser("~/.hermes/config.yaml"), encoding="utf-8") as handle:
            section = (yaml.safe_load(handle) or {}).get("mano") or {}
        retention = int(section.get("log_retention_days", retention))
    except Exception:
        pass
    detail = (f"{len(days)} day(s), {count} file(s) in {LOG_DIR} "
              f"(retention {retention}d, pruned after each run)")
    if len(days) > retention:
        record("WARN", "task archive", detail + " — older folders pending prune")
    else:
        record("PASS", "task archive", detail)


def main() -> int:
    verbose = "-v" in sys.argv
    print("Mano-P doctor — local deployment health check\n")
    for check in (check_cli, check_config_paths, check_model_weights, check_venv_imports,
                  check_ocr, check_frontends, check_daemon, check_permissions, check_logs):
        try:
            check()
        except Exception as exc:
            record("FAIL", check.__name__, f"{type(exc).__name__}: {exc}")

    width = max(len(name) for _lvl, name, _detail in RESULTS)
    fails = 0
    for level, name, detail in RESULTS:
        if level == "FAIL":
            fails += 1
        if level == "INFO" and not verbose:
            continue
        print(f"[{level:4}] {name:<{width}}  {detail}")
    print()
    if fails:
        print(f"{fails} critical check(s) failed.")
    else:
        print("All critical checks passed.")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
