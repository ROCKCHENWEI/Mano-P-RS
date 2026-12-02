"""Mano-P local model upgrade pipeline (package).

Layout
------
* ``hub``   — Hugging Face Hub access (metadata, mirror endpoint, degradation).
* ``local`` — local filesystem state (model dirs, ~/.mano/config.json, download).
* ``cli``   — argument parsing and the user-facing commands.

This module holds only the shared deployment paths and small helpers, so the
submodules can import them without a circular dependency.
"""

from __future__ import annotations

import os

# --- Deployment paths ------------------------------------------------------

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_DIR = os.path.join(PROJECT_DIR, "Model")
VENV_DIR = os.path.join(PROJECT_DIR, "venv")
VENV_PYTHON = os.path.join(VENV_DIR, "bin", "python3")
HF_CLI = os.path.join(VENV_DIR, "bin", "hf")
MANO_CONFIG = os.path.join(os.path.expanduser("~"), ".mano", "config.json")

# The user-facing entry script name (this package is called from it).
ENTRY_SCRIPT = "upgrade_model.py"

__all__ = [
    "PROJECT_DIR",
    "MODEL_DIR",
    "VENV_DIR",
    "VENV_PYTHON",
    "HF_CLI",
    "MANO_CONFIG",
    "ENTRY_SCRIPT",
    "human_bytes",
]


def human_bytes(num: int) -> str:
    """Format a byte count for humans."""
    if num <= 0:
        return "unknown"
    value = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"
