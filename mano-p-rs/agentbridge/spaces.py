"""Registry of supported action spaces."""

from __future__ import annotations

MANO_SPACE = "mano"
VENUS_SPACE = "venus"

SPACES = {
    MANO_SPACE: {
        "label": "Mano-CUA",
        "description": "Mano-CUA native format: <think>/<action_desp>/<action>, "
                       "coordinates inside <|box_start|>(x,y)<|box_end|>.",
        "parser": "mano",
        "prompt": None,          # None -> upstream template, behaviour unchanged
        "requires": "Mano-CUA weights (any qwen3_vl checkpoint)",
    },
    VENUS_SPACE: {
        "label": "UI-Venus 1.5",
        "description": "UI-Venus format: <think>/<action>/<conclusion>, "
                       "Python-style calls such as Click(box=(x, y)).",
        "parser": "venus",
        "prompt": "venus",      # -> prompt_builders.VENUS_INSTRUCTION_TEMPLATE
        "requires": "mlx-community/UI-Venus-1.5-8B-4bit (qwen3_vl, GUI-specialised)",
    },
}


def list_spaces() -> list:
    return [{"id": name, **{k: v for k, v in spec.items() if k != "prompt"}}
            for name, spec in SPACES.items()]


def get_space(name: str) -> dict:
    key = (name or MANO_SPACE).strip().lower()
    if key not in SPACES:
        raise KeyError(f"unknown action space: {name!r} (known: {sorted(SPACES)})")
    return SPACES[key]
