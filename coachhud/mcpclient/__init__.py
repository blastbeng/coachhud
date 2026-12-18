"""Client-side MCP support: stdio and streamable HTTP, policy, guards, logging.

The app ships no MCP server and cannot vouch for one: every server is third-party
code running with the user's privileges. So the package is deliberately defensive.

* A server is added disabled and started only on demand, never at import time.
* A tool starts at ``ask``; mutating tools are never run without an approval, and
  the fair-play denylist (input synthesis, process and memory access, screen
  control) refuses some tools whatever the configuration says.
* Tool output is untrusted data: the pipeline fences it before the model reads it,
  it is truncated with a visible notice, and it is never rendered as clickable
  content.
* Every call leaves one redacted JSONL line with the argument keys and a digest,
  never the values.

The official SDK lives behind :mod:`session`; everything the rest of the app touches
is synchronous and testable offline against ``tests/fixtures/fake_mcp_server.py``.
"""

from __future__ import annotations

from coachhud.mcpclient.calllog import MCPCallLog, argument_digest, default_call_log_path
from coachhud.mcpclient.guards import CallBudget, truncate
from coachhud.mcpclient.manager import (
    Approver,
    CallOutcome,
    MCPApprovalRequired,
    MCPBudgetExhausted,
    MCPCancelled,
    MCPDenied,
    MCPManager,
    ToolBinding,
    load_specs,
    mcp_enabled,
    tool_key,
)
from coachhud.mcpclient.session import (
    DiscoveredTool,
    MCPError,
    MCPTimeout,
    MCPUnavailable,
    ServerSession,
    ToolOutput,
)
from coachhud.mcpclient.spec import (
    MCPConfigError,
    ServerSpec,
    ToolRule,
    load_servers,
    parse_servers,
    validate_servers,
)

__all__ = [
    "Approver",
    "CallBudget",
    "CallOutcome",
    "DiscoveredTool",
    "MCPApprovalRequired",
    "MCPBudgetExhausted",
    "MCPCallLog",
    "MCPCancelled",
    "MCPConfigError",
    "MCPDenied",
    "MCPError",
    "MCPManager",
    "MCPTimeout",
    "MCPUnavailable",
    "ServerSession",
    "ServerSpec",
    "ToolBinding",
    "ToolOutput",
    "ToolRule",
    "argument_digest",
    "default_call_log_path",
    "load_servers",
    "load_specs",
    "mcp_enabled",
    "parse_servers",
    "tool_key",
    "truncate",
    "validate_servers",
]
