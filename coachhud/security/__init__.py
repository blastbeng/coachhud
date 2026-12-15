"""Security primitives shared by the pipeline, delivery and the options UI.

Two rules live here, both mechanical:

* :func:`coachhud.security.untrusted.fence` is how foreign text enters a prompt —
  inside a delimited block the default system prompt forbids the model to obey;
* :func:`coachhud.security.redaction.redact` runs before anything is written to a
  log or to the memory;
* :func:`coachhud.security.policy.denied_reason` is the fair-play denylist an MCP
  tool has to pass before it is offered to the model;
* :mod:`coachhud.security.spawn` is the only module allowed to start a child process,
  and the allowlist it holds is the whole list of helpers the app may run.

Nothing here can synthesise input or touch a game process.
"""

from __future__ import annotations

from coachhud.security.policy import (
    DENIED_EXACT,
    DENIED_TOOL_PATTERNS,
    denied_reason,
    denied_tools,
    normalise,
)
from coachhud.security.redaction import REDACTED, redact, redact_value
from coachhud.security.untrusted import CLOSE, DEFAULT_CAP, OPEN, clean, clean_source, fence, join

__all__ = [
    "CLOSE",
    "DEFAULT_CAP",
    "DENIED_EXACT",
    "DENIED_TOOL_PATTERNS",
    "OPEN",
    "REDACTED",
    "clean",
    "clean_source",
    "denied_reason",
    "denied_tools",
    "fence",
    "join",
    "normalise",
    "redact",
    "redact_value",
]
