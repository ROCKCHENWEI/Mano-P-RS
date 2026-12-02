"""mano_p tool — task-level desktop GUI automation via the local Mano-P VLA.

Routes ``args["action"]`` (run | stop | status | list_templates) to the
``mano-cua`` CLI.

Local-only by default: every ``run`` command line includes ``--local``, so
screenshots never leave the device. A caller may opt into the upstream cloud
backend by passing ``cloud=True``, but that is refused unless
``mano.allow_cloud: true`` is set in ``~/.hermes/config.yaml`` — the guard
exists because cloud mode ships every screenshot to mano.mininglamp.com.

Supporting modules: ``runtime`` (config/subprocess/focus/evidence),
``guardrails`` (credential refusal), ``archive`` (run log/screenshot/metadata),
``verify`` (local OCR outcome check).
"""

from __future__ import annotations

import json
import re
import os
import platform
import shutil
import threading
import time

try:  # package import (Hermes loader) — falls back to a plain import elsewhere
    from . import archive, guardrails, runtime, templates, verify
except ImportError:  # pragma: no cover
    import archive
    import guardrails
    import runtime
    import templates
    import verify

# House-style result helpers; fall back to plain JSON so the plugin still
# loads in contexts where hermes-agent internals are not importable.
try:
    from tools.registry import tool_error, tool_result
except Exception:  # pragma: no cover
    def tool_error(message) -> str:
        return json.dumps({"error": str(message)[:2048]}, ensure_ascii=False)

    def tool_result(payload) -> str:
        return json.dumps(payload, ensure_ascii=False)

DEFAULT_MAX_STEPS = 30
DEFAULT_TIMEOUT_SECONDS = 600
MAX_STEPS_CEILING = 100

# Where this deployment keeps its venv + model (moved 2026-10-19). status
# reports drift when the CLI config points elsewhere — e.g. after running
# ``mano-cua install-sdk``, which recreates ~/.mano/venv and rewrites python-path.
EXPECTED_VENV_PREFIX = os.path.expanduser("~/Documents/Coding/mano-P/venv")
EXPECTED_MODEL_PREFIX = os.path.expanduser("~/Documents/Coding/mano-P/Model")

_RUN_LOCK = threading.Lock()


# -- availability -----------------------------------------------------------

def check_mano_p_requirements() -> bool:
    """Gate: tool is exposed only on macOS with the mano-cua binary on PATH."""
    return platform.system() == "Darwin" and shutil.which(runtime.MANO_CUA) is not None


# -- actions -------------------------------------------------------------------

def _step_count(out: str) -> int:
    """Highest step index seen in the CLI output (0 when absent)."""
    indices = [int(value) for value in re.findall(r"\[step (\d+)\]", out or "")]
    return max(indices) if indices else 0


def _run_task(args: dict) -> str:
    if platform.system() != "Darwin":
        return tool_error("mano_p local mode requires macOS Apple Silicon (this host is not Darwin).")

    task = str(args.get("task") or "").strip()
    template_id = str(args.get("template") or "").strip()
    app = str(args.get("app") or "").strip() or None
    url = str(args.get("url") or "").strip() or None
    if app and url:
        return tool_error("Provide only one of 'app' or 'url' — mano-cua accepts a single launch target.")
    if template_id:
        if task:
            return tool_error("Provide either 'task' or 'template', not both.")
        try:
            task, derived_expected, extras = templates.expand_full(
                template_id, args.get("values") or {})
        except KeyError as exc:
            return tool_error(f"template error: {exc}")
        if not str(args.get("expected_result") or "").strip() and derived_expected:
            args = {**args, "expected_result": derived_expected}
        if extras.get("expected_all") and not args.get("expected_all"):
            args = {**args, "expected_all": extras["expected_all"]}
        if extras.get("expected_count") and not args.get("expected_count"):
            args = {**args, "expected_count": extras["expected_count"]}
        # A template knows which app it belongs to — use it unless the caller
        # picked one explicitly.
        if not app and not url:
            template_app = str(templates.get_template(template_id).get("app") or "").strip()
            if template_app:
                app = template_app
    if not task:
        # No task and no template: the app alone is enough to point at the
        # phrasing that already works on this machine.
        hints = templates.suggest(app or url or "")
        if hints:
            options = ", ".join("%s (%s)" % (item["id"], item["title"]) for item in hints[:6])
            return tool_error(
                "task is required for action='run'. Matching templates for %r: %s — "
                "pass template='<id>' with values={...}, or write the full step-by-step task."
                % (app or url, options))
        return tool_error(
            "task is required for action='run': a complete, step-by-step natural-language subtask.")

    expected = str(args.get("expected_result") or "").strip() or None
    expected_all = [str(item).strip() for item in (args.get("expected_all") or []) if str(item).strip()]
    expected_count = args.get("expected_count") if isinstance(args.get("expected_count"), dict) else None
    if app and url:
        return tool_error("Provide only one of 'app' or 'url' — mano-cua accepts a single launch target.")

    # Cloud tier: opt-in only. The upstream cloud backend receives every
    # screenshot, so the whole system is local-only unless the operator
    # explicitly allows it in ~/.hermes/config.yaml (mano.allow_cloud).
    cloud = bool(args.get("cloud"))
    if cloud and not runtime._cfg_bool("allow_cloud", False):
        return tool_error(
            "Cloud mode is disabled by default: it uploads every screenshot to "
            "mano.mininglamp.com. To enable it, set 'allow_cloud: true' under the "
            "'mano:' section of ~/.hermes/config.yaml, then retry.")

    try:
        max_steps = int(args.get("max_steps") or
                        runtime._cfg_int("default_max_steps", DEFAULT_MAX_STEPS, 1, MAX_STEPS_CEILING))
    except (TypeError, ValueError):
        max_steps = DEFAULT_MAX_STEPS
    max_steps = max(1, min(MAX_STEPS_CEILING, max_steps))
    timeout = runtime._cfg_int("timeout_seconds", DEFAULT_TIMEOUT_SECONDS, 30, 3600)

    refusal = guardrails._guard_task(task, app)
    if refusal:
        return tool_error(refusal)

    if not _RUN_LOCK.acquire(blocking=False):
        return tool_error("A mano_p task is already running on this device. "
                          "Call action='stop' first, then retry.")

    stale_flag_cleared = runtime._clear_stale_stop_flag()
    focused = runtime._activate_app(app) if app else None
    if app and focused is False:
        # Release before returning: the lock's finally-block only covers the
        # code below, so an early refusal would otherwise leak it and wedge
        # every later task in this process.
        _RUN_LOCK.release()
        return tool_error(
            f"Could not bring '{app}' to the foreground — another window (popup, VM, "
            "remote-desktop client) is stealing focus. Close or dismiss it, then retry. "
            "Refusing to start, because the model would drive the wrong window.")
    obstruction = {"refuse": None, "warn": None}
    if app:
        obstruction = runtime._check_obstruction(app)
        if obstruction["refuse"]:
            _RUN_LOCK.release()
            return tool_error(obstruction["refuse"])

    started = time.time()
    try:
        code, out, timed_out, backend = runtime._execute_task(
            task, app, url, max_steps, timeout, expected, cloud=cloud)
        tail, truncated = runtime._tail(out)
        base = {"stale_stop_flag_cleared": stale_flag_cleared, "app_focus_activated": focused,
                "steps": _step_count(out),
                "backend": backend}
        if cloud:
            base["data_egress_warning"] = (
                "Cloud mode was used: every screenshot of this run was sent to "
                "mano.mininglamp.com.")
        if obstruction.get("warn"):
            base["obstruction_warning"] = obstruction["warn"]
        meta = {
            "task": task, "app": app, "url": url, "max_steps": max_steps,
            "expected_result": expected,
            "cloud": cloud,
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "duration_seconds": round(time.time() - started, 1),
        }
        if timed_out:
            runtime._send_stop()
            meta.update({"status": "TIMEOUT", "exit_code": None})
            archived = archive._archive_run(task, out, None, meta)
            return tool_result({
                **base, **archived, "success": False, "action": "run", "timed_out": True,
                "timeout_seconds": timeout, "stopped": True,
                "message": f"Task exceeded {timeout}s and was stopped automatically.",
                "output": tail, "output_truncated": truncated,
            })
        if code == 3:
            # Busy: the resident daemon or another process holds the task lock.
            return tool_error(out or "another task is already running on this device — "
                                      "wait for it to finish or call action='stop' first.")
        if code != 0:
            diagnosis = runtime._diagnose(out)
            evidence = runtime._capture_evidence(task)
            meta.update({"status": "FAILED", "exit_code": code, "diagnosis": diagnosis})
            archived = archive._archive_run(task, out, evidence, meta)
            return tool_result({
                **base, **archived, "success": False, "action": "run", "exit_code": code,
                "diagnosis": diagnosis,
                "evidence_screenshot": archived.get("screenshot") or evidence,
                "output": tail, "output_truncated": truncated,
            })
        evidence = runtime._capture_evidence(task)
        validation = None
        if expected_all and evidence:
            validation = verify._verify_all(evidence, expected_all)
        elif expected_count and evidence:
            count = expected_count if isinstance(expected_count, dict) else {}
            validation = verify._verify_count(
                evidence, str(count.get("phrase") or ""), int(count.get("min") or 1))
        elif expected and evidence:
            validation = verify._verify_against_expectation(evidence, expected)
        # A completed run that fails local verification is NOT a success.
        success = validation is None or validation.get("verdict") != "fail"
        meta.update({
            "status": "COMPLETED" if success else "COMPLETED_UNVERIFIED",
            "exit_code": code, "validation": validation,
        })
        if success:
            templates.record_verified(app, task, expected)
        archived = archive._archive_run(task, out, evidence, meta)
        return tool_result({
            **base, **archived, "success": success, "action": "run", "exit_code": code,
            "expected_result": expected,
            "expected_all": expected_all or None,
            "validation": validation,
            "evidence_screenshot": archived.get("screenshot") or evidence,
            "output": tail, "output_truncated": truncated,
        })
    finally:
        _RUN_LOCK.release()


def _stop_task() -> str:
    ok, response = runtime._daemon_request({"cmd": "stop"}, timeout=runtime.SHORT_TIMEOUT_SECONDS)
    if ok and response.get("ok"):
        return tool_result({
            "success": True, "action": "stop", "backend": "daemon",
            "stopped": bool(response.get("stopped")),
            "output": "", "output_truncated": False,
        })
    code, out, timed_out, fallback = runtime._send_stop()
    tail, truncated = runtime._tail(out)
    return tool_result({
        "success": (not timed_out) and code == 0, "action": "stop", "backend": "cli",
        "exit_code": code, "timed_out": timed_out,
        "fallback_flag_written": fallback,
        "output": tail, "output_truncated": truncated,
    })


def _status() -> str:
    if not check_mano_p_requirements():
        return tool_result({
            "success": False, "action": "status", "available": False,
            "message": "mano-cua binary not found on PATH (or host is not macOS). "
                       "Install with: brew tap Mininglamp-AI/tap && brew install mano-cua",
        })
    cli_cfg = runtime._mano_cli_config()
    drift = {}
    python_path = str(cli_cfg.get("python-path") or "")
    model_path = str(cli_cfg.get("default-model-path") or "")
    if python_path and not python_path.startswith(EXPECTED_VENV_PREFIX):
        drift["python_path"] = {
            "registered": python_path, "expected_prefix": EXPECTED_VENV_PREFIX,
            "hint": "mano-cua install-sdk may have recreated ~/.mano/venv — re-point with: "
                    f"mano-cua config --set python-path {EXPECTED_VENV_PREFIX}/bin/python3",
        }
    if model_path and not model_path.startswith(EXPECTED_MODEL_PREFIX):
        drift["model_path"] = {
            "registered": model_path, "expected_prefix": EXPECTED_MODEL_PREFIX,
            "hint": f"mano-cua config --set default-model-path <dir under {EXPECTED_MODEL_PREFIX}>",
        }
    code, out, timed_out = runtime._run_cli(["check"], runtime.SHORT_TIMEOUT_SECONDS)
    tail, truncated = runtime._tail(out)
    daemon_ok, daemon_info = runtime._daemon_request({"cmd": "ping"}, timeout=5)
    cloud_allowed = runtime._cfg_bool("allow_cloud", False)
    return tool_result({
        "success": (not timed_out) and code == 0, "action": "status",
        "exit_code": code, "timed_out": timed_out,
        "path_drift": drift or None,
        "cloud_allowed": cloud_allowed,
        "data_egress": "allowed by operator (screenshots may leave the device)"
                       if cloud_allowed else
                       "disabled — local-only, screenshots never leave the device",
        "logs": archive.log_status(prune=True),
        "daemon": {
            "available": bool(daemon_ok and daemon_info.get("ok")),
            "model_loaded": daemon_info.get("model_loaded"),
            "busy": daemon_info.get("busy"),
            "hint": "start it with: ~/Documents/Coding/mano-P/daemon/daemonctl.sh start",
        } if daemon_ok else {"available": False,
                             "hint": "start it with: ~/Documents/Coding/mano-P/daemon/daemonctl.sh start"},
        "output": tail, "output_truncated": truncated,
    })


def _list_templates() -> str:
    """Expose the verified task-template library to the agent."""
    items = []
    for template in templates.list_templates():
        items.append({
            "id": template.get("id"),
            "app": template.get("app"),
            "title": template.get("title"),
            "placeholders": templates.placeholders(template),
            "pitfalls": template.get("pitfalls") or [],
            "verified_at": template.get("verified_at"),
        })
    return tool_result({"success": True, "action": "list_templates", "templates": items})


def handle_mano_p(args: dict, **kw) -> str:
    action = str(args.get("action") or "").strip().lower()
    if action == "run":
        return _run_task(args)
    if action == "stop":
        return _stop_task()
    if action == "status":
        return _status()
    if action == "list_templates":
        return _list_templates()
    return tool_error(
        f"Unknown mano_p action: {action!r} (use run, stop, status, or list_templates)")


# -- schema (sent to the model — property order matters) ------------------------

MANO_P_SCHEMA = {
    "name": "mano_p",
    "description": (
        "Task-level desktop GUI automation via the on-device Mano-P VLA model "
        "(local-only, zero network egress unless the operator explicitly enables cloud "
        "mode). Give it ONE complete self-contained subtask in "
        "natural language; it autonomously runs a screenshot->reason->act loop until the subtask "
        "is done or the step budget runs out. "
        "WHEN TO USE: the user wants a whole desktop task carried out — 'send a message in WeChat', "
        "'search this site and open the first result', 'create a note', 'fill this form', 'rename "
        "these files', 'automate this repetitive click flow' — especially for apps with no API or CLI "
        "(WeChat/WeCom/Feishu, WPS/Office, Finder, Notes) or when the user insists on local/private "
        "execution. Unlike computer_use (where you decide each click/keystroke yourself), mano_p "
        "delegates the whole subtask to a local vision model — prefer it for multi-step flows, and "
        "computer_use for single precise steps you must control. "
        "Task phrasing matters — write explicit sequential steps, e.g. "
        "'click the search box in the middle, type python tutorial, click the search button, "
        "then click the first result title'. Write keyboard shortcuts as 'cmd f' / 'cmd c' — the "
        "model emits key names literally, and 'ctrl f' does not work on macOS. Never include "
        "passwords or secrets in the task text (the tool refuses credential tasks). Pass 'app' "
        "(macOS app name; WPS is 'wpsoffice') OR 'url' to focus the target first — improves "
        "accuracy (the app is AppleScript-activated and the URL is opened in the browser that is "
        "already in front, so the model drives the window you see). Primary display only; user "
        "mouse/keyboard input during a task interrupts it. One task at a time per device: "
        "action='stop' cancels, action='status' checks local-model readiness (and reports path "
        "drift plus whether the resident daemon is up). WPS/Office basics are verified working "
        "(create a doc, enter text, create a sheet, cmd+f); split those subtasks smaller and raise "
        "max_steps (verified working: create a WPS doc via --app 'wpsoffice' and type text — the "
        "WPS app name is 'wpsoffice', not 'WPS Office'). On success the result carries an "
        "'evidence_screenshot' path (final screen "
        "state); on failure a 'diagnosis' with the last step/action the model attempted. "
        "Pass 'expected_result' to have the final screen checked against an outcome — the run "
        "is reported as failed when the local verifier says it does not match."),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string", "enum": ["run", "stop", "status", "list_templates"],
                "description": "run: execute a GUI subtask to completion; "
                               "stop: cancel the running task; status: check mano-cua/model readiness; "
                               "list_templates: show the verified task templates.",
            },
            "template": {
                "type": "string",
                "description": "Optional template id from list_templates (e.g. 'notes.new_note', "
                               "'wechat.send'). Mutually exclusive with 'task'. Prefer a template when "
                               "one fits: its phrasing is the version that actually works here.",
            },
            "values": {
                "type": "object",
                "description": "Placeholder values for the template, e.g. {'TEXT': 'hello'} or "
                               "{'TARGET': '文件传输助手', 'TEXT': 'hi'}. Required placeholders are "
                               "reported by list_templates.",
            },
            "task": {
                "type": "string",
                "description": "Required for run. Complete subtask with explicit sequential steps "
                               "(the local model follows literal step lists far better than vague goals).",
            },
            "app": {
                "type": "string",
                "description": "macOS app name to open first, e.g. Notes, Safari, WeChat, "
                               "'Microsoft Word'. Mutually exclusive with url.",
            },
            "url": {
                "type": "string",
                "description": "URL to open in the default browser before starting. "
                               "Mutually exclusive with app.",
            },
            "max_steps": {
                "type": "integer",
                "description": "Step budget for run (default 30, ceiling 100). Raise for "
                               "long flows; keep small for cheap retries.",
            },
            "expected_result": {
                "type": "string",
                "description": "Optional outcome to verify against the final screen, e.g. "
                               "'a note titled 'Weekly Plan' exists in Notes'. The plugin OCRs the "
                               "final screenshot and marks the run failed when the expected text is "
                               "not on screen (verdict: pass/fail/uncertain — judge "
                               "evidence_screenshot yourself when uncertain).",
            },
            "expected_all": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional list of values that must ALL be visible on the final "
                               "screen (use for multi-item tasks such as filling a column of 15 "
                               "entries). Verdict is fail unless every value is found — this is "
                               "what catches a partially completed fill.",
            },
            "expected_count": {
                "type": "object",
                "properties": {
                    "phrase": {"type": "string"},
                    "min": {"type": "integer"},
                },
                "description": "Optional: the phrase must appear at least 'min' times on the "
                               "final screen. Use it to catch partial fills that a single-phrase "
                               "check would pass.",
            },
            "cloud": {
                "type": "boolean",
                "description": "Default false. Set true to use the upstream CLOUD backend "
                               "instead of the local model — every screenshot is then uploaded "
                               "to mano.mininglamp.com. Refused unless the operator enabled "
                               "'allow_cloud: true' under the 'mano:' section of "
                               "~/.hermes/config.yaml. Leave it false for anything private.",
            },
        },
        "required": ["action"],
    },
}
