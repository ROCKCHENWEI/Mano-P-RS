"""Action-space aware agent.

`SpaceAgent` subclasses the upstream `LocalAgent` and overrides only the two
methods that depend on the model's output format:

  * `_build_prompt`   — the instruction template
  * `_parse_response` — the response parser

The `mano` space delegates both to upstream, so its behaviour is unchanged.
The `venus` space substitutes the UI-Venus template and parser.

Nothing in the upstream package is modified.
"""

from __future__ import annotations

import glob
import os
import sys

from .parsers import SpaceParseError, parse_venus
from .prompt_builders import build_venus_prompt
from .spaces import MANO_SPACE, VENUS_SPACE, get_space


def ensure_upstream_importable() -> str:
    """Put the upstream `visual` package on sys.path (it lives in the cellar)."""
    candidates = sorted(glob.glob("/opt/homebrew/Cellar/mano-cua/*/libexec/venv/src"))
    if not candidates:
        raise RuntimeError(
            "upstream mano-cua source not found under /opt/homebrew/Cellar")
    path = candidates[-1]
    if path not in sys.path:
        sys.path.insert(0, path)
    return path


ensure_upstream_importable()

from visual.agents.local import LocalAgent  # noqa: E402  (needs the path above)


class SpaceAgent(LocalAgent):
    """LocalAgent with a pluggable action space (prompt + parser)."""

    def __init__(self, model_path: str, space: str = MANO_SPACE):
        super().__init__(model_path)
        self.space_name = (space or MANO_SPACE).strip().lower()
        self.space = get_space(self.space_name)

    def _build_prompt(self, task: str, current_screenshot_b64):
        if self.space["parser"] == "mano":
            return super()._build_prompt(task, current_screenshot_b64)
        return build_venus_prompt(self, task, current_screenshot_b64)

    def _parse_response(self, text: str) -> dict:
        if self.space["parser"] == "mano":
            return super()._parse_response(text)
        try:
            return parse_venus(text)
        except SpaceParseError as exc:
            # Report the mismatch instead of falling back to a default
            # coordinate, which would silently click the wrong place.
            return {
                "think": "",
                "action_desp": f"parse failed: {exc}",
                "actions": [{"action": "stop", "reason": str(exc)}],
            }
