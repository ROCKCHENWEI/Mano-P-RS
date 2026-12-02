#!/usr/bin/env python3
"""Mano-P MCP server — expose the local Mano-P GUI automation stack over MCP stdio.

Pure standard library: JSON-RPC 2.0 messages are newline-delimited JSON on
stdin/stdout. stdout carries protocol frames ONLY — fd 1 is re-pointed at
/dev/null after being duplicated, and ``sys.stdout`` is re-bound to stderr, so
no stray print or subprocess byte can corrupt the stream.

No business logic is reimplemented here: the Hermes plugin module ``tools``
(mano-p plugin dir) is imported and its ``handle_mano_p`` entry point is reused
for every tool call, so MCP clients and the Hermes plugin share one CLI, one
local model and one per-device task lock.
"""

from __future__ import annotations

import json
import os
import re
import sys
import traceback

PLUGIN_DIR_DEFAULT = os.path.expanduser("~/.hermes/plugins/mano-p")

SERVER_NAME = "mano-p"
SERVER_VERSION = "0.1.0"

# Newest first; a client asking for an unknown version gets the most
# widely compatible one instead.
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
FALLBACK_PROTOCOL_VERSION = "2024-11-05"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

MAX_STEPS_CEILING = 100


class RpcError(Exception):
    """Protocol-level failure that maps onto a JSON-RPC error object."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# -- tool definitions ---------------------------------------------------------

TOOLS = [
    {
        "name": "mano_run",
        "description": (
            "Task-level desktop GUI automation via the on-device Mano-P VLA model. "
            "Local-only: the model runs on this machine and screenshots never leave it "
            "(no network egress) unless the operator explicitly enables cloud mode. "
            "Prefer a verified template from mano_list_templates over hand-written "
            "wording — pass 'template' plus 'values' instead of 'task'. "
            "Give it ONE complete, self-contained subtask in "
            "natural language; it autonomously runs a screenshot->reason->act loop until "
            "the subtask is done or the step budget runs out. Best for apps with no API "
            "or CLI (WeChat, WPS/Office, Finder, Notes) and for multi-step flows where "
            "you do not want to drive each click yourself. The task description must be "
            "explicitly step-by-step ('click the search box in the middle, type python "
            "tutorial, click the search button, then click the first result title') — "
            "vague goals are followed poorly. NEVER put a password, key or token in the "
            "task text: credential tasks are refused before execution. Pass 'app' "
            "(macOS app name) OR 'url' to focus the target first — they are mutually "
            "exclusive. One task at a time per device: call mano_stop before starting a "
            "new one if a task may still be running. User mouse/keyboard input during a "
            "task interrupts it; primary display only. On success the result carries an "
            "'evidence_screenshot' path (final screen state); on failure a 'diagnosis' "
            "with the last step/action attempted. Pass 'expected_result' to have the "
            "final screen OCR-checked against an outcome — the run is reported as "
            "failed when the local verifier says it does not match."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": (
                        "Required. One complete subtask written as explicit sequential "
                        "steps. Never include passwords, keys or API tokens."
                    ),
                },
                "app": {
                    "type": "string",
                    "description": (
                        "macOS app name to open and focus first, e.g. Notes, Safari, "
                        "WeChat, 'wpsoffice' (WPS), 'Microsoft Word'. Mutually exclusive "
                        "with url."
                    ),
                },
                "url": {
                    "type": "string",
                    "description": (
                        "URL to open in the default browser before starting. Mutually "
                        "exclusive with app."
                    ),
                },
                "max_steps": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_STEPS_CEILING,
                    "description": (
                        "Step budget for the run (default 30, ceiling 100). Raise it for "
                        "long flows, keep it small for cheap retries."
                    ),
                },
                "expected_result": {
                    "type": "string",
                    "description": (
                        "Optional outcome to check the final screen against, e.g. "
                        "'a note titled Weekly Plan exists in Notes'. The local OCR "
                        "verifier returns pass/fail/uncertain; judge the "
                        "evidence_screenshot yourself when uncertain."
                    ),
                },
                "expected_all": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Optional list of values that must ALL be visible on the final "
                        "screen (multi-item fills, e.g. 15 column entries). Verdict is "
                        "fail unless every value is found."
                    ),
                },
                "expected_count": {
                    "type": "object",
                    "properties": {
                        "phrase": {"type": "string"},
                        "min": {"type": "integer"},
                    },
                    "description": (
                        "Optional: the phrase must appear at least 'min' times on the "
                        "final screen — catches partial fills a single-phrase check "
                        "would pass."
                    ),
                },
                "template": {
                    "type": "string",
                    "description": (
                        "Template id from mano_list_templates (e.g. 'notes.new_note', "
                        "'wechat.send'). Mutually exclusive with 'task'. Prefer a "
                        "template: its wording is the version verified to work here."
                    ),
                },
                "values": {
                    "type": "object",
                    "description": (
                        "Placeholder values for the template, e.g. {'TEXT': 'hello'} "
                        "or {'TARGET': '文件传输助手', 'TEXT': 'hi'}."
                    ),
                },
                "cloud": {
                    "type": "boolean",
                    "description": (
                        "Default false. true runs the upstream CLOUD backend — every "
                        "screenshot is uploaded to mano.mininglamp.com. Refused "
                        "unless the operator set 'allow_cloud: true' under the 'mano:' "
                        "section of ~/.hermes/config.yaml."
                    ),
                },
            },
            "required": ["task"],
        },
    },
    {
        "name": "mano_list_templates",
        "description": (
            "List the verified task templates: id, app, title, required placeholders "
            "and the pitfalls each one is known to hit. Use one as 'template' in "
            "mano_run together with 'values' — the template wording is what "
            "actually works with the local model."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "mano_stop",
        "description": (
            "Cancel the GUI task currently running on this device. Best-effort: asks the "
            "mano-cua CLI to stop and falls back to its stop-flag mechanism when the CLI "
            "call fails or hangs. Call this before starting a new task if one may still "
            "be running — only one task can hold the device at a time."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "mano_status",
        "description": (
            "Report whether the local Mano-P stack is ready to run tasks: the mano-cua "
            "binary is present and the on-device SDK/model load correctly. Read-only — "
            "it never touches the GUI. Also reports path drift when the CLI points at a "
            "different venv/model than this deployment expects."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
]


# -- stream plumbing ----------------------------------------------------------

def reserve_stdout():
    """Duplicate fd 1 for protocol frames, then make fd 1 harmless.

    Everything written to stdout afterwards lands in /dev/null, and Python-level
    ``print`` goes to stderr, so the JSON-RPC stream stays parseable.
    """
    protocol_out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    null_fd = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null_fd, 1)
    os.close(null_fd)
    sys.stdout = sys.stderr
    return protocol_out


def log(message: str) -> None:
    """Diagnostics always go to stderr."""
    print(f"[mano-mcp] {message}", file=sys.stderr, flush=True)


def write_message(protocol_out, message: dict) -> None:
    protocol_out.write(json.dumps(message, ensure_ascii=False) + "\n")
    protocol_out.flush()


# -- plugin loading -----------------------------------------------------------

def load_plugin():
    """Import the Hermes plugin's ``tools`` module from the plugin directory.

    The plugin directory on sys.path makes the plugin's own relative-import
    fallbacks (``from .runtime import X`` -> ``from runtime import X``) resolve.
    """
    plugin_dir = os.path.expanduser(
        os.environ.get("MANO_PLUGIN_DIR", PLUGIN_DIR_DEFAULT)
    )
    if not os.path.isdir(plugin_dir):
        raise RuntimeError(f"mano-p plugin directory not found: {plugin_dir}")

    sys.path.insert(0, plugin_dir)
    for stale in ("tools", "runtime", "archive", "guardrails", "verify"):
        sys.modules.pop(stale, None)

    import tools  # noqa: E402  (plugin dir must be on sys.path first)

    module_file = os.path.realpath(getattr(tools, "__file__", "") or "")
    expected_prefix = os.path.realpath(plugin_dir) + os.sep
    if not module_file.startswith(expected_prefix):
        raise RuntimeError(f"imported a foreign 'tools' module: {module_file}")
    return tools


def credential_refusal(task: str, app: "str | None"):
    """Return a refusal message when the task looks like it types a credential.

    Delegates to the plugin's own guardrails module so both front-ends share one
    rule set and one ``mano.allow_secret_tasks`` / ``mano.denied_apps`` config.
    Returns None when the task is acceptable.
    """
    try:
        import guardrails
    except Exception as exc:  # pragma: no cover - guardrails is part of the plugin
        log(f"guardrails unavailable: {type(exc).__name__}: {exc}")
        return None
    try:
        refusal = guardrails._guard_task(task, app)
    except Exception as exc:
        log(f"guardrail check failed: {type(exc).__name__}: {exc}")
        return None
    if refusal:
        return refusal
    return _supplemental_credential_refusal(task)


# The plugin's guardrails match a credential value only when it is introduced by
# "=" / ":" / "是" (e.g. "password: hunter2"), so a bare English phrasing like
# "login with password hunter2" slips through. This closes that gap for MCP
# clients, using the same "keyword + whitespace + value" shape the plugin
# already applies to Chinese text, and honouring the same allow-secret opt-out.
_SUPPLEMENTAL_CRED_VALUE = re.compile(
    r"(?i)\b(?:password|passwd|passphrase|pwd|pin)\b\s*"
    r"(?:is|are|was|为|是|:|：|=)?\s*([^\s,，。;；、\"']{3,})")
_SUPPLEMENTAL_FIELD_WORDS = {
    "field", "box", "input", "button", "label", "icon", "placeholder", "manager",
    "hint", "the", "a", "an", "my", "your", "correct", "real", "actual", "new",
    "strength", "policy", "settings", "options", "here", "now", "again", "first",
    "then", "too", "with", "and", "or", "not", "has", "have", "was", "were",
}


def _supplemental_credential_refusal(task: str):
    """Refuse English-style credential values the plugin's regexes do not match."""
    try:
        import runtime
        if runtime._cfg_bool("allow_secret_tasks", False):
            return None
    except Exception:
        pass

    match = _SUPPLEMENTAL_CRED_VALUE.search(task or "")
    if not match:
        return None
    value = match.group(1)
    if value.lower().strip(".,;:") in _SUPPLEMENTAL_FIELD_WORDS:
        return None
    return (
        "Refusing to run: the task text looks like it contains a credential value "
        f"('{value[:32]}'). An automated agent must not type credentials — they "
        "would be captured in screenshots and the task log. Do it yourself, or set "
        "mano.allow_secret_tasks=true in config.yaml if you really mean it."
    )


# -- JSON-RPC helpers ---------------------------------------------------------

def error_response(request_id, code: int, message: str, data=None) -> dict:
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def success_response(request_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def negotiate_protocol_version(requested) -> str:
    if requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return FALLBACK_PROTOCOL_VERSION


# -- method handlers ----------------------------------------------------------

def handle_initialize(params: dict) -> dict:
    return {
        "protocolVersion": negotiate_protocol_version(params.get("protocolVersion")),
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        "instructions": (
            "Mano-P drives this Mac's GUI with an on-device model (local-only). "
            "Give it one fully step-by-step subtask at a time; never include "
            "credentials."
        ),
    }


def handle_tools_call(plugin, params: dict) -> dict:
    name = params.get("name")
    arguments = params.get("arguments")
    if not isinstance(name, str) or not name:
        raise RpcError(INVALID_PARAMS, "tools/call requires a 'name' string")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise RpcError(INVALID_PARAMS, "'arguments' must be an object")

    if plugin is None:
        return tool_result(
            "mano-p plugin is not loaded — set MANO_PLUGIN_DIR to the plugin directory "
            "and restart the MCP server.",
            is_error=True,
        )

    try:
        payload = build_plugin_payload(name, arguments)
    except ValueError as exc:
        return tool_result(exc, is_error=True)

    if payload.get("action") == "run":
        # With a template the task text is expanded by the plugin, which then
        # runs its own guardrail on the expanded text — pre-checking here would
        # only see the empty template id.
        task_text = str(payload.get("task") or "")
        if task_text:
            refusal = credential_refusal(task_text, payload.get("app"))
            if refusal:
                return tool_result(refusal, is_error=True)

    try:
        raw = plugin.handle_mano_p(payload)
    except Exception as exc:  # plugin bug or environment failure — never crash the server
        log(f"tool {name} raised {type(exc).__name__}: {exc}")
        traceback.print_exc(file=sys.stderr)
        return tool_result(f"{type(exc).__name__}: {exc}", is_error=True)

    return tool_result(raw)


def build_plugin_payload(name: str, arguments: dict) -> dict:
    """Map MCP tool arguments onto the plugin's action/argument contract."""
    if name == "mano_run":
        task = arguments.get("task")
        template = arguments.get("template")
        task = task.strip() if isinstance(task, str) else ""
        template = template.strip() if isinstance(template, str) else ""
        if not task and not template:
            raise ValueError("mano_run requires a non-empty 'task' or a 'template' id")
        if task and template:
            raise ValueError("provide either 'task' or 'template', not both")
        app = arguments.get("app")
        url = arguments.get("url")
        if app and url:
            raise ValueError("provide only one of 'app' or 'url'")
        max_steps = arguments.get("max_steps")
        if max_steps is not None:
            try:
                max_steps = int(max_steps)
            except (TypeError, ValueError):
                raise ValueError("'max_steps' must be an integer") from None
            max_steps = max(1, min(MAX_STEPS_CEILING, max_steps))
        payload = {"action": "run"}
        if task:
            payload["task"] = task
        if template:
            payload["template"] = template
        values = arguments.get("values")
        if isinstance(values, dict) and values:
            payload["values"] = {str(key): str(value) for key, value in values.items()}
        if app:
            payload["app"] = str(app)
        if url:
            payload["url"] = str(url)
        if max_steps is not None:
            payload["max_steps"] = max_steps
        expected = arguments.get("expected_result")
        if expected:
            payload["expected_result"] = str(expected)
        expected_all = arguments.get("expected_all")
        if isinstance(expected_all, list) and expected_all:
            payload["expected_all"] = [str(item) for item in expected_all]
        expected_count = arguments.get("expected_count")
        if isinstance(expected_count, dict) and expected_count:
            payload["expected_count"] = {
                "phrase": str(expected_count.get("phrase") or ""),
                "min": int(expected_count.get("min") or 1),
            }
        if arguments.get("cloud"):
            payload["cloud"] = True
        return payload

    if name == "mano_stop":
        return {"action": "stop"}
    if name == "mano_status":
        return {"action": "status"}
    if name == "mano_list_templates":
        return {"action": "list_templates"}
    raise ValueError(f"unknown tool: {name}")


def tool_result(payload, is_error: bool = False) -> dict:
    """Wrap a plugin payload as an MCP tool result.

    The plugin returns a JSON string; it is kept verbatim as text so the client
    sees every field (output, validation, evidence_screenshot, log_file, ...).
    """
    if isinstance(payload, str):
        text = payload
    elif isinstance(payload, (dict, list)):
        text = json.dumps(payload, ensure_ascii=False, indent=2)
    else:
        text = str(payload)
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        parsed = None
    if not is_error and isinstance(parsed, dict):
        if parsed.get("error"):
            is_error = True
        elif parsed.get("success") is False:
            is_error = True
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def dispatch(plugin, method: str, params: dict):
    if method == "initialize":
        return handle_initialize(params)
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        return handle_tools_call(plugin, params)
    if method.startswith("notifications/"):
        return None
    raise RpcError(METHOD_NOT_FOUND, f"Method not found: {method}")


# -- request loop -------------------------------------------------------------

def handle_message(plugin, message):
    """Return a JSON-RPC response dict, or None when the message is a notification."""
    if not isinstance(message, dict):
        return error_response(None, INVALID_REQUEST, "Invalid Request: expected a JSON object")

    request_id = message.get("id")
    is_request = "id" in message and request_id is not None
    method = message.get("method")
    if not isinstance(method, str):
        if is_request:
            return error_response(request_id, INVALID_REQUEST, "Invalid Request: missing 'method'")
        return None

    params = message.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        if is_request:
            return error_response(request_id, INVALID_PARAMS, "Invalid params: 'params' must be an object")
        return None

    try:
        result = dispatch(plugin, method, params)
    except RpcError as exc:
        if is_request:
            return error_response(request_id, exc.code, exc.message)
        return None
    except Exception as exc:
        log(f"internal error in {method}: {type(exc).__name__}: {exc}")
        traceback.print_exc(file=sys.stderr)
        if is_request:
            return error_response(request_id, INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")
        return None

    if not is_request or result is None:
        return None
    return success_response(request_id, result)


def main() -> int:
    protocol_out = reserve_stdout()

    plugin = None
    try:
        plugin = load_plugin()
        log(f"loaded mano-p plugin from {os.environ.get('MANO_PLUGIN_DIR', PLUGIN_DIR_DEFAULT)}")
    except Exception as exc:
        log(f"plugin unavailable: {type(exc).__name__}: {exc}")
        traceback.print_exc(file=sys.stderr)

    while True:
        line = sys.stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError as exc:
            write_message(protocol_out, error_response(None, PARSE_ERROR, f"Parse error: {exc}"))
            continue
        response = handle_message(plugin, message)
        if response is not None:
            write_message(protocol_out, response)
    return 0


if __name__ == "__main__":
    sys.exit(main())
