"""Response parsers for the supported action spaces.

The `venus` parser maps UI-Venus output onto the *same* intermediate action
dicts that upstream `LocalAgent._parse_action` produces, so the upstream
`_convert_action` — and therefore the whole executor — stays untouched.

Design rule: an action we cannot interpret raises `SpaceParseError` instead of
falling back to a default coordinate. Upstream's `_parse_box` returns [0, 0]
when a box does not match, which silently clicks the top-left corner; that
failure mode is exactly what this layer exists to prevent.
"""

from __future__ import annotations

import json
import re


class SpaceParseError(ValueError):
    """Raised when a model response cannot be mapped onto a known action."""


def _extract_tag(text: str, tag: str) -> str:
    match = re.search(rf"<{tag}>(.*?)</{tag}>", text or "", re.DOTALL)
    if match:
        return match.group(1).strip()
    if tag == "think":
        match = re.search(r"^(.*?)</think>", text or "", re.DOTALL)
        if match:
            return match.group(1).strip()
    return ""


def _iter_calls(text: str):
    """Yield (name, args_string) for each balanced-paren call in *text*."""
    for match in re.finditer(r"(\w+)\s*\(", text or ""):
        name = match.group(1)
        index = match.end()
        depth = 1
        while index < len(text) and depth:
            char = text[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            index += 1
        if depth == 0:
            yield name, text[match.end():index - 1]


def _parse_args(args_str: str) -> dict:
    """Parse `key=value` pairs; values may be quoted strings or (x, y) / ['a','b']."""
    result = {}
    index = 0
    text = args_str or ""
    while index < len(text):
        match = re.match(r"\s*(\w+)\s*=\s*", text[index:])
        if not match:
            break
        key = match.group(1)
        index += match.end()
        if index < len(text) and text[index] in "'\"":
            quote = text[index]
            end = text.find(quote, index + 1)
            if end < 0:
                raise SpaceParseError(f"unterminated string for argument {key!r}")
            result[key] = text[index + 1:end]
            index = end + 1
        elif index < len(text) and text[index] in "([{":
            closing = {"(": ")", "[": "]", "{": "}"}[text[index]]
            depth = 1
            cursor = index + 1
            while cursor < len(text) and depth:
                if text[cursor] in "([{":
                    depth += 1
                elif text[cursor] in ")]}":
                    depth -= 1
                cursor += 1
            if depth:
                raise SpaceParseError(f"unterminated value for argument {key!r}")
            result[key] = text[index:cursor]
            index = cursor
        else:
            plain = re.match(r"[^\s,]+", text[index:])
            result[key] = plain.group(0) if plain else ""
            index += len(plain.group(0)) if plain else 0
        while index < len(text) and text[index] in ", \n\t":
            index += 1
    return result


def _coerce_point(raw) -> list:
    """'(123, 456)' / '[123, 456]' -> [123, 456] (integers, 0-1000 space).

    Negative coordinates are the model's "element absent / task infeasible"
    sentinel (UI-Venus grounds to [-1, -1]). Executing that would land on
    (0, 0) after upstream's normalisation — the exact silent-failure this
    layer exists to prevent — so it is rejected instead.
    """
    if isinstance(raw, (list, tuple)):
        point = [int(part) for part in raw]
    else:
        numbers = re.findall(r"-?\d+", str(raw))
        if len(numbers) < 2:
            raise SpaceParseError(f"expected a (x, y) point, got {raw!r}")
        point = [int(numbers[0]), int(numbers[1])]
    if point[0] < 0 or point[1] < 0:
        raise SpaceParseError(
            f"model reported the target as absent (sentinel point {tuple(point)}); "
            "refusing to execute a fallback coordinate")
    return point


def _coerce_list(raw) -> list:
    """'['cmd', 'n']' -> ['cmd', 'n']."""
    if isinstance(raw, (list, tuple)):
        return [str(part) for part in raw]
    items = re.findall(r"['\"]([^'\"]*)['\"]", str(raw))
    if items:
        return items
    plain = [part.strip() for part in str(raw).strip("[]() ").split(",") if part.strip()]
    return plain or [str(raw)]


#: UI-Venus verb -> upstream intermediate action dict.
_VERB_MAP = {
    "Click": {"action": "click"},
    "DoubleClick": {"action": "doubleclick"},
    "Hover": {"action": "hover"},
    "Type": {"action": "type"},
    "Hotkey": {"action": "hotkey"},
    "Scroll": {"action": "scroll"},
    "Drag": {"action": "drag"},
    "Launch": {"action": "open_app"},
    "Wait": {"action": "wait"},
    "Finished": {"action": "finish"},
    "CallUser": {"action": "call_user"},
    "PressEnter": {"action": "hotkey"},
    "PressBack": {"action": "hotkey"},
}

#: Verbs with no faithful desktop equivalent — refused rather than approximated.
_UNSUPPORTED_VERBS = {
    "LongPress": "long press has no desktop equivalent",
    "PressHome": "the home key has no macOS desktop equivalent",
    "PressRecent": "the recent-apps key has no macOS desktop equivalent",
}


def _venus_action(name: str, args_str: str) -> dict:
    if name in _UNSUPPORTED_VERBS:
        raise SpaceParseError(f"action {name} is not supported here ({_UNSUPPORTED_VERBS[name]})")
    spec = _VERB_MAP.get(name)
    if spec is None:
        raise SpaceParseError(f"unrecognised action {name!r}")

    action = dict(spec)
    args = _parse_args(args_str)

    if action["action"] in ("click", "doubleclick", "hover"):
        box = args.get("box")
        if box is None:
            raise SpaceParseError(f"{name} is missing the box coordinate")
        action["coords"] = _coerce_point(box)
    elif action["action"] == "type":
        action["text"] = args.get("content", "")
    elif action["action"] == "hotkey":
        if name == "PressEnter":
            action["key"] = "return"
        elif name == "PressBack":
            action["key"] = "cmd+["
        else:
            keys = _coerce_list(args.get("keys", ""))
            if not keys:
                raise SpaceParseError("Hotkey is missing keys")
            action["key"] = "+".join(keys)
    elif action["action"] == "scroll":
        action["direction"] = str(args.get("direction", "down")).strip() or "down"
        amount = re.findall(r"\d+", str(args.get("amount", "")))
        action["amount"] = int(amount[0]) if amount else 5
        if args.get("start"):
            action["coords"] = _coerce_point(args["start"])
    elif action["action"] == "drag":
        if not args.get("start") or not args.get("end"):
            raise SpaceParseError("Drag needs both start and end")
        action["start"] = _coerce_point(args["start"])
        action["end"] = _coerce_point(args["end"])
    elif action["action"] == "open_app":
        action["app_name"] = args.get("app", "")
    elif action["action"] == "wait":
        duration = re.findall(r"\d+(?:\.\d+)?", str(args.get("duration", "")))
        action["duration"] = float(duration[0]) if duration else 5.0
    elif action["action"] == "finish":
        action.setdefault("reason", args.get("content", ""))
    return action


def parse_venus(text: str) -> dict:
    """Parse a UI-Venus response into upstream-shaped action dicts."""
    body = text or ""
    action_raw = _extract_tag(body, "action")
    if not action_raw:
        action_raw = _tool_call_payload(body)

    actions = []
    for name, args_str in _iter_calls(action_raw):
        actions.append(_venus_action(name, args_str))

    if not actions:
        raise SpaceParseError(
            "no usable action in the response (empty <action> tag or unknown format)")

    return {
        "think": _extract_tag(body, "think"),
        "action_desp": _extract_tag(body, "conclusion"),
        "actions": actions,
    }


def _tool_call_payload(text: str) -> str:
    """Fallback: the chat template's tool-call form ({"name":..,"arguments":..})."""
    body = text or ""
    name_match = re.search(r'"name"\s*:\s*"(\w+)"', body)
    if not name_match:
        return ""
    start = body.rfind("{", 0, name_match.start())
    if start < 0:
        return ""
    depth = 0
    end = start
    for index in range(start, len(body)):
        char = body[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                end = index + 1
                break
    try:
        payload = json.loads(body[start:end])
    except Exception:
        return ""
    name = payload.get("name", "")
    arguments = payload.get("arguments") or {}
    parts = []
    for key, value in arguments.items():
        if isinstance(value, (list, tuple)):
            if len(value) == 2 and all(isinstance(v, (int, float)) for v in value):
                parts.append(f"{key}=({value[0]}, {value[1]})")
            else:
                parts.append(f"{key}=[{', '.join(str(v) for v in value)}]")
        else:
            parts.append(f"{key}='{value}'")
    return f"{name}({', '.join(parts)})"
