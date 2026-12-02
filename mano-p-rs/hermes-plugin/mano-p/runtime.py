"""Shared runtime helpers for the mano_p tool: config, subprocess, focus, evidence."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

MANO_CUA = "mano-cua"
SHORT_TIMEOUT_SECONDS = 30
OUTPUT_TAIL_CHARS = 2000

# Resident daemon (optional): keeps the model in memory between tasks and
# saves the ~5s per-task import + load cost. Absent socket = CLI fallback.
DAEMON_SOCKET = os.path.expanduser("~/.mano/daemon.sock")
# Cross-process single-task lock: the in-process lock cannot stop two agents
# (Claude Code + Hermes) from driving the mouse at the same time.
TASK_LOCK_PATH = os.path.expanduser("~/.mano/task.lock")
# Fallback location of the project directory, used only when neither the env
# var nor the CLI's registered model path points at one.
DEFAULT_PROJECT_ROOT = os.path.expanduser("~/Documents/Coding/mano-P")


# -- config ------------------------------------------------------------------

def _config() -> dict:
    """Top-level ``mano:`` section of ~/.hermes/config.yaml ({} on any failure)."""
    try:
        from hermes_constants import get_hermes_home
        config_path = get_hermes_home() / "config.yaml"
        try:
            from utils import fast_safe_load
            with open(config_path, encoding="utf-8") as f:
                data = fast_safe_load(f) or {}
        except Exception:
            import yaml
            with open(config_path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        section = data.get("mano")
        return section if isinstance(section, dict) else {}
    except Exception:
        return {}


def _cfg_int(key: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(_config().get(key, default))))
    except Exception:
        return default


def _cfg_list(key: str, default: tuple) -> list:
    value = _config().get(key)
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item).strip()]
    return list(default)


def _cfg_bool(key: str, default: bool = False) -> bool:
    value = _config().get(key, default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _mano_cli_config() -> dict:
    """python-path / default-model-path as registered in ~/.mano/config.json."""
    try:
        with open(os.path.expanduser("~/.mano/config.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _project_root() -> str:
    """Locate the project directory that holds templates/, tools/, logs/, Model/.

    The plugin lives outside the project (it is copied into
    ``~/.hermes/plugins/mano-p/``), so it cannot derive the path from its own
    location. Resolution order:

    1. ``$MANO_PROJECT_ROOT`` — explicit override;
    2. the parent of the CLI's registered model path (``<root>/Model/<name>``);
    3. the legacy hard-coded location.
    """
    override = os.environ.get("MANO_PROJECT_ROOT")
    if override:
        return os.path.expanduser(override)
    model_path = str(_mano_cli_config().get("default-model-path") or "").rstrip("/")
    if model_path:
        parent = os.path.dirname(model_path)
        # The registered path is normally <root>/Model/<name>; a bare <root>
        # is accepted too, so only step out of a directory literally named Model.
        root = os.path.dirname(parent) if os.path.basename(parent) == "Model" else parent
        if root and os.path.isdir(root):
            return root
    return DEFAULT_PROJECT_ROOT


# -- subprocess --------------------------------------------------------------

def _tail(text: str) -> tuple:
    """(stripped output, truncated?) keeping only the last OUTPUT_TAIL_CHARS chars."""
    text = (text or "").strip()
    if len(text) <= OUTPUT_TAIL_CHARS:
        return text, False
    return text[-OUTPUT_TAIL_CHARS:], True


def _run_cmd(cmd: list, timeout: int) -> tuple:
    """Run an arbitrary argv; return (exit_code | None, combined_output, timed_out)."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        return proc.returncode, out, False
    except subprocess.TimeoutExpired as exc:
        out = ""
        for chunk in (exc.stdout, exc.stderr):
            if not chunk:
                continue
            out += chunk.decode("utf-8", "replace") if isinstance(chunk, bytes) else chunk
        return None, out, True


def _run_cli(cli_args: list, timeout: int) -> tuple:
    """Run mano-cua; return (exit_code | None, combined_output, timed_out)."""
    return _run_cmd([MANO_CUA, *cli_args], timeout)


# -- resident daemon ----------------------------------------------------------

def _daemon_request(payload: dict, timeout: int) -> tuple:
    """Send one request to the resident daemon. Returns (ok, response_dict)."""
    if not os.path.exists(DAEMON_SOCKET):
        return False, {}
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(max(1, timeout))
            client.connect(DAEMON_SOCKET)
            client.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            data = b""
            while not data.endswith(b"\n"):
                chunk = client.recv(65536)
                if not chunk:
                    break
                data += chunk
        if not data.strip():
            return False, {}
        return True, json.loads(data.decode("utf-8"))
    except Exception as exc:
        # Log the reason: a silent fallback hides daemon problems.
        print(f"[mano_p] daemon request failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return False, {}


def _daemon_available() -> bool:
    """True when the resident daemon answers a ping."""
    ok, response = _daemon_request({"cmd": "ping"}, timeout=5)
    return bool(ok and response.get("ok"))


def _frontmost_bundle_id() -> str:
    """Bundle identifier of the frontmost application ("" if unknown)."""
    try:
        result = subprocess.run(
            ["osascript", "-e",
             'tell application "System Events" to get bundle identifier of '
             'first application process whose frontmost is true'],
            capture_output=True, text=True, timeout=10)
        return (result.stdout or "").strip()
    except Exception:
        return ""


_BROWSER_BUNDLES = {
    "com.google.Chrome", "com.apple.Safari", "com.microsoft.edgemac",
    "org.mozilla.firefox", "com.brave.Browser", "com.operasoftware.Opera",
    "com.tencent.xqq", "com.apple.iTunes",
}


def _open_url_focused(url: str) -> str:
    """Open *url* in the browser that is already in front, then focus it.

    ``open <url>`` uses the *default* browser, which may not be the one on
    screen — the GUI model then acts on the wrong window. Opening in the
    frontmost browser keeps the page the model sees and the page it drives.
    """
    bundle = _frontmost_bundle_id()
    target = bundle if bundle in _BROWSER_BUNDLES else ""
    try:
        if target:
            subprocess.run(["open", "-b", target, url], capture_output=True, timeout=15)
        else:
            subprocess.run(["open", url], capture_output=True, timeout=15)
        time.sleep(4)
        if target:
            subprocess.run(
                ["osascript", "-e", f'tell application id "{target}" to activate'],
                capture_output=True, timeout=10)
            time.sleep(1)
        return target or "default"
    except Exception:
        return ""


def _acquire_task_lock() -> "int | None":
    """Take the cross-process single-task lock. Returns the fd, or None if busy."""
    try:
        import fcntl
        os.makedirs(os.path.dirname(TASK_LOCK_PATH), exist_ok=True)
        fd = os.open(TASK_LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return None
        return fd
    except Exception:
        return None


def _release_task_lock(fd: "int | None") -> None:
    if fd is None:
        return
    try:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        os.close(fd)
    except OSError:
        pass


def _check_obstruction(app_name: str) -> dict:
    """Report windows that may cover the target app.

    Returns {"refuse": str|None, "warn": str|None}. Nothing is refused here:
    on a shared desktop the human's own app is often frontmost, and the daemon
    re-activates the target before every screenshot — refusing on a stale
    signal would block every task. The warning travels with the result so the
    caller knows the screen was contested.
    """
    empty = {"refuse": None, "warn": None}
    cfg = _mano_cli_config()
    python_path = str(cfg.get("python-path") or "")
    helper = os.path.join(_project_root(), "tools", "window_check.py")
    if not python_path or not os.path.isfile(helper):
        return empty
    code, out, timed_out = _run_cmd([python_path, helper, app_name], 30)
    if timed_out or code != 0:
        return empty
    try:
        data = json.loads(out)
    except Exception:
        return empty

    notes = []
    frontmost = str(data.get("frontmost") or "")
    if frontmost and not data.get("frontmost_is_target"):
        notes.append(f"当前前台是 {frontmost}")
    covered = [item["owner"] for item in data.get("obstructions") or []]
    if covered:
        notes.append(f"{', '.join(covered)} 覆盖屏幕中心")
    floating = [item["owner"] for item in data.get("floating") or []]
    if floating:
        notes.append(f"{', '.join(floating)} 浮层在顶层")
    if not notes:
        return empty
    return {"refuse": None,
            "warn": "注意:" + "、".join(notes) + "(已在每步截图前重新激活目标应用)"}


def _execute_task(task: str, app: "str | None", url: "str | None",
                  max_steps: int, timeout: int, expected: "str | None" = None,
                  cloud: bool = False) -> tuple:
    """Run a GUI task. Prefers the resident daemon, falls back to the CLI.

    The target app / URL is opened here (focused) rather than by the backend, so
    both paths start from the same, correct window.

    ``cloud=True`` runs the upstream cloud mode (no --local): the screenshots
    leave the device. It is gated by the caller; the resident daemon is local
    only and is therefore bypassed.

    Returns (exit_code | None, output, timed_out, backend).
    """
    if url:
        _open_url_focused(url)

    if cloud:
        cmd = ["run", task, "--minimize", "--max-steps", str(max_steps)]
        if app:
            cmd += ["--app", app]
        lock_fd = _acquire_task_lock()
        if lock_fd is None:
            return 3, "another task is already running on this device", False, "locked"
        try:
            code, out, timed_out = _run_cli(cmd, timeout)
            return code, out, timed_out, "cloud"
        finally:
            _release_task_lock(lock_fd)

    payload = {"cmd": "run", "task": task, "app": app, "url": url,
               "max_steps": max_steps, "expected_result": expected}
    ok, response = _daemon_request(payload, timeout)
    if ok:
        if response.get("ok"):
            status = str(response.get("status") or "")
            # Upstream maps "completed" -> exit 0, everything else -> 1.
            code = 0 if status == "completed" else 1
            return code, str(response.get("output") or ""), False, "daemon"
        if response.get("error") == "busy":
            # The daemon is executing another task — do NOT fall back to the CLI,
            # that would put two agents on the mouse at once.
            return 3, str(response.get("message") or "another task is running"), False, "daemon-busy"

    # CLI path: take the cross-process lock first.
    lock_fd = _acquire_task_lock()
    if lock_fd is None:
        return 3, "another task is already running on this device", False, "locked"
    try:
        cmd = ["run", task, "--local", "--minimize", "--max-steps", str(max_steps)]
        if app:
            cmd += ["--app", app]
        code, out, timed_out = _run_cli(cmd, timeout)
        return code, out, timed_out, "cli"
    finally:
        _release_task_lock(lock_fd)


# -- stop signal -------------------------------------------------------------

def _stop_flag_path() -> str:
    return os.path.expanduser("~/.mano/stop.flag")


def _clear_stale_stop_flag() -> bool:
    """A leftover stop.flag makes the next task stop after its first step."""
    try:
        os.remove(_stop_flag_path())
        return True
    except OSError:
        return False


def _write_stop_flag() -> bool:
    """CLI-documented fallback: the local task loop checks ~/.mano/stop.flag between steps."""
    try:
        flag = _stop_flag_path()
        os.makedirs(os.path.dirname(flag), exist_ok=True)
        open(flag, "w").close()
        return True
    except OSError:
        return False


def _send_stop() -> tuple:
    """Best-effort stop via CLI; flag fallback when the CLI call fails or hangs."""
    code, out, timed_out = _run_cli(["stop"], SHORT_TIMEOUT_SECONDS)
    fallback = _write_stop_flag() if (timed_out or code != 0) else False
    return code, out, timed_out, fallback


# -- focus / evidence / diagnosis --------------------------------------------

def _focus_helper() -> "str | None":
    """Path of the project venv interpreter (used for the AppKit focus helper)."""
    python_path = str(_mano_cli_config().get("python-path") or "")
    if python_path and os.path.isfile(python_path):
        return python_path
    default = os.path.join(_project_root(), "venv", "bin", "python3")
    return default if os.path.isfile(default) else None


def _is_frontmost(app_name: str) -> bool:
    """True when the app owning *app_name* is the frontmost application.

    Uses the AppKit helper rather than System Events: the latter needs an
    Apple-Events grant that can be missing, and a silent failure here would
    make every app-scoped task look like "cannot bring the app forward".
    """
    python_path = _focus_helper()
    helper = os.path.join(_project_root(), "tools", "focus.py")
    if python_path and os.path.isfile(helper):
        code, out, _ = _run_cmd([python_path, helper, "frontmost", app_name], 20)
        if code == 0:
            try:
                return bool(json.loads(out).get("matches"))
            except Exception:
                pass
    # Fallback: System Events (needs an Automation grant).
    try:
        result = subprocess.run(
            ["osascript", "-e",
             'tell application "System Events" to get name of '
             'first application process whose frontmost is true'],
            capture_output=True, text=True, timeout=10)
        current = (result.stdout or "").strip().lower()
        return bool(current) and app_name.lower() in current
    except Exception:
        return False


def _activate_app(app_name: str) -> bool:
    """Bring the target app to the foreground, verifying it landed.

    ``mano-cua --app`` runs ``open -a`` which can leave the app behind whatever
    window currently holds focus. Popup windows (ToDesk, VMs, notifications)
    steal focus right after activation, and the GUI model then drives the wrong
    window — so the check and a second attempt matter.
    """
    python_path = _focus_helper()
    helper = os.path.join(_project_root(), "tools", "focus.py")
    for _attempt in range(2):
        activated = False
        if python_path and os.path.isfile(helper):
            code, out, _ = _run_cmd([python_path, helper, "activate", app_name], 30)
            activated = code == 0
        if not activated:
            try:
                subprocess.run(
                    ["osascript", "-e", f'tell application "{app_name}" to activate'],
                    capture_output=True, timeout=10,
                )
            except Exception:
                pass
        time.sleep(2)
        if _is_frontmost(app_name):
            return True
        time.sleep(1)
    return False


def _capture_evidence(task_text: str) -> "str | None":
    """Screenshot the final screen state (proof the task actually landed)."""
    try:
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", task_text).strip("-")[:24] or "task"
        path = os.path.join(
            tempfile.gettempdir(), f"mano-evidence-{time.strftime('%Y%m%d-%H%M%S')}-{slug}.png")
        subprocess.run(["screencapture", "-x", path], capture_output=True, timeout=10)
        return path if os.path.isfile(path) else None
    except Exception:
        return None


def _diagnose(out: str) -> dict:
    """Extract step-level failure diagnosis from the CLI's verbose output."""
    actions = re.findall(r"\[step (\d+)\] Action: (.*)", out or "")
    reasonings = re.findall(r"\[step (\d+)\] Reasoning: (.*)", out or "")
    diag = {"max_steps_reached": "Max steps" in (out or "")}
    if actions:
        diag["last_step"] = int(actions[-1][0])
        diag["last_action"] = actions[-1][1].strip()[:120]
    if reasonings:
        diag["last_reasoning_tail"] = reasonings[-1][1].strip()[-300:]
    return diag
