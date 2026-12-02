"""Mano-P desktop GUI automation plugin (user plugin, standalone).

Registers one tool ``mano_p`` into the ``mano_p`` toolset. The tool wraps the
``mano-cua`` CLI at *task* granularity: each ``run`` hands a natural-language
subtask to the on-device Mano-P VLA model (screenshot -> reason -> act loop,
launched with ``--local``), which executes it to completion autonomously.

``--local`` is hardcoded — there is no code path in this plugin that can
launch a cloud-mode (non-local) mano-cua run, so screenshots never leave
the device.
"""

from __future__ import annotations

from . import tools as _t


def register(ctx) -> None:
    """Register the mano_p tool. Called once by the plugin loader."""
    ctx.register_tool(
        name="mano_p",
        toolset="mano_p",
        schema=_t.MANO_P_SCHEMA,
        handler=_t.handle_mano_p,
        check_fn=_t.check_mano_p_requirements,
        emoji="🖐️",
    )
