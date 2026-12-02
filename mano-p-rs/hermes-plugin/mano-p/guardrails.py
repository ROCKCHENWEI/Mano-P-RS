"""Safety guardrails for the mano_p tool.

Credentials must never be typed by an automated agent: they would end up on
screen, in screenshots and in the archived task log. A credential task can be
phrased many ways ("密码是 x", "输入密码 x", "点击密码输入框并填入 x"), so
several independent signals are checked instead of one narrow pattern.
"""

from __future__ import annotations

import re

try:  # package import (Hermes loader) — falls back to a plain import elsewhere
    from .runtime import _cfg_bool, _cfg_list
except ImportError:  # pragma: no cover
    from runtime import _cfg_bool, _cfg_list

DEFAULT_DENIED_APPS = ("1Password", "钥匙串", "Keychain Access", "Bitwarden")

_SECRET_TOKEN = re.compile(
    r"(?:sk|pk)[-_][A-Za-z0-9_-]{6,}"
    r"|(?:ghp|gho|ghs|github_pat|xox[baprs]|AKIA)[-_][A-Za-z0-9_-]{16,}")
_CRED_ASSIGN = re.compile(
    r"(?:密码|口令|密钥|验证码|指纹|pin|passcode)\s*(?:是|为|:|：|=)\s*\S+", re.IGNORECASE)
_CRED_VALUE = re.compile(
    r"(?:密码|口令|密钥|验证码|pin|passcode)\s+([^\s,，。;；、]{3,})", re.IGNORECASE)
_CRED_FIELD = re.compile(
    r"(?:密码|口令|密钥|验证码)\s*(?:输入框|输入栏|框|栏|字段|field)", re.IGNORECASE)
# A typing verb, but not when it is part of the field name ("密码输入框").
_TYPING_ACTION = re.compile(r"(?:输入|填写|填入|键入)(?![框栏])|(?i:\btype|\benter)\b",
                            re.IGNORECASE)
_EN_CRED_ASSIGN = re.compile(
    r"(?i)\b(?:password|passwd|passcode|api[_ -]?key|secret[_ -]?key|access[_ -]?token)\b\s*[:=]\s*\S+")
# Bare English form: "password hunter2", "passcode 1234", "pin 4821", "api key
# sk-abc123" — the value follows the keyword without an assignment operator.
_EN_CRED_BARE = re.compile(
    r"(?i)\b(?:password|passwd|passcode|pin|otp|security code|"
    r"api[_ -]?key|secret[_ -]?key|access[_ -]?token|auth[_ -]?token|"
    r"credential|secret|token)\s+"
    r"([A-Za-z0-9@#$%^&*!_\-]{3,})")
# Words that follow a credential keyword without being a secret value.
_FIELD_WORDS = {
    "输入框", "输入栏", "框", "栏", "按钮", "字段", "标签", "位置", "图标", "输入", "提示",
    # English UI references, not values
    "field", "box", "manager", "settings", "reset", "hint", "label", "input", "forgot",
    "your", "my", "the", "and", "please", "here", "blank", "empty", "is", "are", "to",
    "for", "with", "new", "type", "enter", "key", "dot", "characters", "digits", "shown",
    "masked", "hidden", "again", "once", "twice", "required", "optional", "placeholder",
    "prompt", "example", "not", "no", "will", "be", "in", "of", "on", "at", "or", "if",
    "abc", "xxx", "dot", "bullet", "asterisk", "s", "s.",
}


def _looks_secret(value: str) -> bool:
    """Heuristic: does this token look like a secret rather than a UI word?

    English task text mentions credentials constantly ("the password field",
    "reset your password"), so a bare keyword+word pair is only treated as a
    credential when the word has the shape of one: digits+letters, a numeric
    code of 4+, long tokens, or CJK text.
    """
    text = (value or "").strip()
    if not text or text.lower() in _FIELD_WORDS:
        return False
    if any("一" <= ch <= "鿿" for ch in text):
        return len(text) >= 3
    has_digit = any(ch.isdigit() for ch in text)
    has_alpha = any(ch.isalpha() for ch in text)
    if has_digit and has_alpha:
        return True
    if text.isdigit():
        return len(text) >= 4
    return len(text) >= 8


# A bare credential word only counts as a credential when the task also implies
# typing it or logging in — otherwise "password requirements are shown on the
# page" would be a false positive.
_CRED_ACTION_CONTEXT = re.compile(
    r"(?i)\b(?:type|enter|input|fill|write|put|key|login|log\s*in|sign\s*in|signin|"
    r"authenticate|unlock|register|submit|credentials)\b|输入|键入|填写|登录|解锁")


def _credential_signal(task: str) -> "str | None":
    """Return a label when the task looks like it types a credential, else None."""
    if _SECRET_TOKEN.search(task):
        return "API key/令牌"
    if _CRED_ASSIGN.search(task) or _EN_CRED_ASSIGN.search(task):
        return "凭据赋值"
    match = _CRED_VALUE.search(task)
    if match and match.group(1) not in _FIELD_WORDS and _CRED_ACTION_CONTEXT.search(task):
        return "凭据内容"
    bare = _EN_CRED_BARE.search(task)
    if bare and _looks_secret(bare.group(1)) and _CRED_ACTION_CONTEXT.search(task):
        return "凭据内容"
    if _CRED_FIELD.search(task) and _TYPING_ACTION.search(task):
        return "向凭据字段输入"
    return None


def _guard_task(task: str, app: "str | None") -> "str | None":
    """Return a refusal message when the task looks unsafe, else None."""
    if app:
        denied = _cfg_list("denied_apps", DEFAULT_DENIED_APPS)
        if any(item.lower() == app.lower() for item in denied):
            return (f"Refusing to drive '{app}': it is on the mano.denied_apps list "
                    "(credential managers). Remove it from that list in config.yaml to allow.")
    if _cfg_bool("allow_secret_tasks", False):
        return None
    signal = _credential_signal(task)
    if signal:
        return (f"Refusing to run: the task text looks like it contains {signal}. "
                "An automated agent must not type credentials — they would be captured in "
                "screenshots and the task log. Do it yourself, or set "
                "mano.allow_secret_tasks=true in config.yaml if you really mean it.")
    return None
