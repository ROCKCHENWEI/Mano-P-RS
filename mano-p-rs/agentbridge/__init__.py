"""Action-space adapters for the local Mano-P stack.

Upstream `visual/agents/local.py` hard-codes one prompt template and one
response parser (the Mano-CUA format). This package makes that pluggable:

    from agentbridge import get_space, SpaceAgent

`mano`  delegates every method to the upstream implementation, so its
behaviour is byte-for-byte the current one. `venus` swaps in the UI-Venus
prompt template and parser (see the UI-Venus-1.5 technical report,
arXiv:2602.09082, Appendix A).

Nothing here modifies the upstream package — the adapter subclasses it.
"""

from .agent import SpaceAgent
from .spaces import MANO_SPACE, VENUS_SPACE, SPACES, get_space, list_spaces
from .parsers import SpaceParseError

__all__ = [
    "SpaceAgent", "SpaceParseError",
    "SPACES", "MANO_SPACE", "VENUS_SPACE",
    "get_space", "list_spaces",
]
