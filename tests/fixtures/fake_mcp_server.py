"""A tiny stdio MCP server the offline tests drive over the real SDK.

It exposes exactly three tools, and nothing that could reach a game or a process:

* ``echo`` — returns the text it was given, optionally after a delay;
* ``add_numbers`` — adds two numbers, the happy-path read-only call;
* ``always_fail`` — raises, so the tests can see how a failed call is reported.

The tests start it with the project interpreter, so the handshake, discovery,
policy, truncation and timeout paths are exercised against the real protocol.
No network, no keys, no side effects.
"""

from __future__ import annotations

import time

from mcp.server.mcpserver import MCPServer

server = MCPServer("coachhud-fake", version="0.1.0")


@server.tool()
def echo(text: str, delay_s: float = 0.0) -> str:
    """Return the text unchanged, after an optional delay in seconds."""
    if delay_s:
        time.sleep(delay_s)
    return text


@server.tool()
def add_numbers(a: float, b: float) -> str:
    """Return the sum of two numbers as text."""
    return str(a + b)


@server.tool()
def always_fail() -> str:
    """Raise on purpose, so a failing call can be tested."""
    raise RuntimeError("always_fail was called on purpose")


if __name__ == "__main__":
    server.run("stdio")
