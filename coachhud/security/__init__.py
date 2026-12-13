"""Security primitives shared by the pipeline, delivery and the options UI.

Two rules live here, both mechanical:

* :func:`coachhud.security.untrusted.fence` is how foreign text enters a prompt —
  inside a delimited block the default system prompt forbids the model to obey;
* :func:`coachhud.security.redaction.redact` runs before anything is written to a
  log or to the memory.

The fair-play policy constants and the tool-name denylist join this package with
the MCP milestone; nothing here can synthesise input or touch a game process.
"""

from __future__ import annotations

from coachhud.security.redaction import REDACTED, redact, redact_value
from coachhud.security.untrusted import CLOSE, DEFAULT_CAP, OPEN, clean, clean_source, fence, join

__all__ = [
    "CLOSE",
    "DEFAULT_CAP",
    "OPEN",
    "REDACTED",
    "clean",
    "clean_source",
    "fence",
    "join",
    "redact",
    "redact_value",
]
