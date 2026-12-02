#!/usr/bin/env python3
"""Mano-P local model upgrade pipeline — entry point.

The implementation lives in the ``model_upgrade`` package next to this file:

* ``model_upgrade/hub.py``   — Hugging Face Hub access (mirror, degradation).
* ``model_upgrade/local.py`` — model dirs, ~/.mano/config.json, download.
* ``model_upgrade/cli.py``   — argument parsing and the user-facing commands.

Usage (unchanged):

    python3 upgrade_model.py --list
    python3 upgrade_model.py --to Mininglamp-2718/Mano-CUA-2.0-4B-MLX-8bit
    python3 upgrade_model.py --to Mininglamp-2718/Mano-CUA-2.0-4B-MLX-8bit --apply

Exit codes: 0 = success, 1 = runtime failure, 2 = usage error.
"""

from __future__ import annotations

import os
import sys

# Make the package importable no matter where the script is invoked from.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from model_upgrade.cli import main  # noqa: E402  (after the sys.path fix)

if __name__ == "__main__":
    # `script_path` lets the CLI re-exec this same entry script inside the
    # project venv, where huggingface_hub lives.
    sys.exit(main(script_path=os.path.abspath(__file__)))
