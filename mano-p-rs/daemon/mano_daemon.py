#!/usr/bin/env python3
"""Resident Mano-P worker.

Keeps the local VLA model loaded in memory and serves GUI task requests over a
Unix socket, so every task skips the ~5s per-invocation cost of importing
mlx_vlm and loading the weights (the CLI pays that on every run).

Must run with the project venv interpreter and the upstream ``visual`` package
on PYTHONPATH — see ``start.sh``.

Protocol: one JSON request per line, one JSON response per line.

    {"cmd": "ping"}
    {"cmd": "run", "task": "...", "app": null, "url": null,
     "max_steps": 30, "expected_result": null}
    {"cmd": "shutdown"}
"""

from __future__ import annotations

import contextlib
import glob
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback

SOCKET_PATH = os.path.expanduser("~/.mano/daemon.sock")
PID_PATH = os.path.expanduser("~/.mano/daemon.pid")
LOG_PATH = os.path.expanduser("~/.mano/daemon.log")
# Cross-process single-task lock, shared with the plugin's CLI path.
TASK_LOCK_PATH = os.path.expanduser("~/.mano/task.lock")
#: Project root (this file lives in <project>/daemon/).
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_TASK_LOCK = threading.Lock()
_current_model = None  # the TaskModel of the running task, for stop requests


def _acquire_task_lock():
    """Take the cross-process single-task lock (None when another task holds it)."""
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


def _release_task_lock(fd) -> None:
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


def _focus_helper_python() -> str:
    """Interpreter that can run the AppKit focus helper (project venv)."""
    configured = registered_python_path()
    if configured and os.path.isfile(configured):
        return configured
    default = os.path.join(PROJECT_ROOT, "venv", "bin", "python3")
    return default if os.path.isfile(default) else ""


def _focus_helper_script() -> str:
    return os.path.join(PROJECT_ROOT, "tools", "focus.py")


def _is_frontmost(app_name: str) -> bool:
    """True when the target app is the frontmost application.

    Uses the AppKit helper (no Apple-Events grant needed); System Events is only
    a fallback because its grant can be missing, which would make every
    app-scoped task look like "cannot bring the app forward".
    """
    python_path = _focus_helper_python()
    helper = _focus_helper_script()
    if python_path and os.path.isfile(helper):
        try:
            result = subprocess.run(
                [python_path, helper, "frontmost", app_name],
                capture_output=True, text=True, timeout=20)
            if result.returncode == 0:
                return bool(json.loads(result.stdout).get("matches"))
        except Exception:
            pass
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
    """Focus the target app right before the loop, verifying it actually landed.

    Popup windows steal focus right after activation; without the check the
    GUI model ends up driving whatever window happens to be on top.
    """
    for _attempt in range(2):
        _focus_app(app_name)
        time.sleep(2)
        if _is_frontmost(app_name):
            return True
        time.sleep(1)
    return False


def _focus_app(app_name: str) -> None:
    """Cheap focus call (no verification) — used before every screenshot/action."""
    python_path = _focus_helper_python()
    helper = _focus_helper_script()
    if python_path and os.path.isfile(helper):
        try:
            subprocess.run([python_path, helper, "activate", app_name],
                           capture_output=True, timeout=30)
            return
        except Exception:
            pass
    try:
        subprocess.run(
            ["osascript", "-e", f'tell application "{app_name}" to activate'],
            capture_output=True, timeout=10)
    except Exception:
        pass


def _install_focus_guard(app_name: str) -> None:
    """Re-activate the target app before every screenshot AND every action.

    On a shared desktop the human's own activity (or a popup) steals focus
    mid-task. Guarding only the screenshot makes the model *see* the right
    window but still click the wrong one, because the click happens after the
    screenshot — so the action level is guarded too.
    """
    try:
        import visual.agents.local as local_agent
        import visual.computer.computer_use_util as computer_util
        import visual.model.task_model as task_model
    except Exception:
        return

    def _wrap(original):
        def guarded(*args, **kwargs):
            _focus_app(app_name)
            return original(*args, **kwargs)
        guarded._focus_guard = True
        return guarded

    for module in (task_model, computer_util, local_agent):
        original = getattr(module, "screenshot_to_bytes", None)
        if original is None or getattr(original, "_focus_guard", False):
            continue
        setattr(module, "screenshot_to_bytes", _wrap(original))

    # Action level: every click / keystroke must land on the target app.
    try:
        from visual.computer.computer_action_executor import ComputerActionExecutor
    except Exception:
        return
    original_run = ComputerActionExecutor.run_one
    if getattr(original_run, "_focus_guard", False):
        return

    def guarded_run_one(self, action):
        _focus_app(app_name)
        return original_run(self, action)

    guarded_run_one._focus_guard = True
    ComputerActionExecutor.run_one = guarded_run_one


def log(message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", file=sys.stderr, flush=True)


def discover_upstream_src() -> str:
    """Locate the upstream ``visual`` package inside the Homebrew cellar."""
    candidates = sorted(glob.glob("/opt/homebrew/Cellar/mano-cua/*/libexec/venv/src"))
    if not candidates:
        raise RuntimeError("upstream mano-cua source not found under /opt/homebrew/Cellar")
    return candidates[-1]


def registered_model_path() -> str:
    """Model path as registered in ~/.mano/config.json."""
    try:
        with open(os.path.expanduser("~/.mano/config.json"), encoding="utf-8") as handle:
            return json.load(handle).get("default-model-path") or ""
    except Exception:
        return ""


def registered_python_path() -> str:
    """Interpreter registered in ~/.mano/config.json (the project venv)."""
    try:
        with open(os.path.expanduser("~/.mano/config.json"), encoding="utf-8") as handle:
            return json.load(handle).get("python-path") or ""
    except Exception:
        return ""


def registered_agent_space() -> str:
    """Action space registered in ~/.mano/config.json ('mano' by default)."""
    try:
        with open(os.path.expanduser("~/.mano/config.json"), encoding="utf-8") as handle:
            return (json.load(handle).get("agent-space") or "mano").strip().lower()
    except Exception:
        return "mano"


class Worker:
    """Holds one SpaceAgent (model resident) and executes tasks with it."""

    def __init__(self, model_path: str, agent_space: str = "mano"):
        self.model_path = model_path
        self.agent_space = agent_space
        self.agent = None
        self.model_loaded = False
        self._load()

    def _load(self) -> None:
        # SpaceAgent delegates to upstream LocalAgent for the 'mano' space, so the
        # default path behaves exactly as before.
        if PROJECT_ROOT not in sys.path:
            sys.path.insert(0, PROJECT_ROOT)
        from agentbridge.agent import SpaceAgent

        self.agent = SpaceAgent(model_path=self.model_path, space=self.agent_space)
        # Touch the lazy loader so the weights are resident before the first task.
        self.agent._ensure_model_loaded()
        self.model_loaded = True
        log(f"model resident: {self.model_path}")

    def run_task(self, request: dict) -> dict:
        global _current_model
        task = request.get("task") or ""
        app = request.get("app")
        url = request.get("url")
        max_steps = int(request.get("max_steps") or 30)
        expected = request.get("expected_result")

        lock_fd = _acquire_task_lock()
        if lock_fd is None:
            return {"ok": False, "error": "busy",
                    "message": "another task is already running on this device"}

        try:
            if app:
                _activate_app(app)
                _install_focus_guard(app)
            if url:
                from visual import vla
                vla._open_url_in_browser(url)

            from visual.model.task_model import TaskModel

            # Fresh per-task state on the shared (resident) agent.
            self.agent.prompt_history = []
            self.agent.step_count = 0

            buffer = io.StringIO()
            started = time.time()
            with _TASK_LOCK:
                model = TaskModel()
                _current_model = model
                try:
                    with contextlib.redirect_stdout(buffer):
                        model.init_task(task, self.agent, expected_result=expected, max_steps=max_steps)
                        model.run_automation_task()
                    status = model.state.status
                    steps = model.state.progress.step_idx
                finally:
                    _current_model = None

            return {
                "ok": True,
                "status": status,
                "steps": steps,
                "duration_seconds": round(time.time() - started, 1),
                "output": buffer.getvalue(),
            }
        finally:
            _release_task_lock(lock_fd)

    def stop(self) -> dict:
        """Ask the running task to stop (falls back to the CLI's stop flag)."""
        stopped = False
        model = _current_model
        if model is not None:
            try:
                model.stop_task()
                stopped = True
            except Exception:
                stopped = False
        try:
            flag = os.path.expanduser("~/.mano/stop.flag")
            os.makedirs(os.path.dirname(flag), exist_ok=True)
            open(flag, "w").close()
        except OSError:
            pass
        return {"ok": True, "stopped": stopped}


def handle(worker: Worker, request: dict) -> dict:
    cmd = str(request.get("cmd") or "").lower()
    if cmd == "ping":
        return {"ok": True, "model_loaded": worker.model_loaded,
                "model_path": worker.model_path, "busy": _TASK_LOCK.locked()}
    if cmd == "run":
        return worker.run_task(request)
    if cmd == "stop":
        return worker.stop()
    if cmd == "shutdown":
        threading.Thread(target=_shutdown, daemon=True).start()
        return {"ok": True, "stopping": True}
    return {"ok": False, "error": f"unknown cmd: {cmd!r}"}


def _shutdown() -> None:
    time.sleep(0.3)
    try:
        os.unlink(SOCKET_PATH)
    except OSError:
        pass
    os._exit(0)


def serve() -> int:
    model_path = registered_model_path()
    if not model_path or not os.path.isdir(model_path):
        log("no model registered — run: mano-cua config --set default-model-path <path>")
        return 2

    src = discover_upstream_src()
    if src not in sys.path:
        sys.path.insert(0, src)
    log(f"upstream source: {src}")

    agent_space = registered_agent_space()
    log(f"action space: {agent_space}")

    worker = Worker(model_path, agent_space=agent_space)

    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(SOCKET_PATH)
    os.chmod(SOCKET_PATH, 0o600)
    server.listen(8)
    with open(PID_PATH, "w", encoding="utf-8") as pid_file:
        pid_file.write(str(os.getpid()))
    log(f"listening on {SOCKET_PATH}")

    def serve_connection(connection) -> None:
        """Handle one client connection in its own thread.

        Thread-per-connection matters: a second task request must be answered
        immediately ("busy") instead of queueing behind the running task.
        """
        with connection:
            try:
                connection.settimeout(30)
                data = b""
                while not data.endswith(b"\n"):
                    chunk = connection.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                request = json.loads(data.decode("utf-8") or "{}")
                response = handle(worker, request)
            except Exception:
                log("request failed:\n" + traceback.format_exc())
                response = {"ok": False, "error": "internal error"}
            try:
                # Blocking write with a generous timeout: the payload can be
                # large (full task transcript) and the client may be slow.
                connection.settimeout(300)
                connection.sendall(
                    (json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))
            except (BrokenPipeError, ConnectionResetError, socket.timeout, OSError) as exc:
                # A disconnected client must never take the daemon down.
                log(f"response not delivered ({type(exc).__name__}: {exc}) — continuing")

    try:
        while True:
            connection, _ = server.accept()
            threading.Thread(target=serve_connection, args=(connection,), daemon=True).start()
    except KeyboardInterrupt:
        log("interrupted")
    finally:
        try:
            os.unlink(SOCKET_PATH)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(serve())
