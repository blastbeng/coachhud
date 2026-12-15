"""Tool availability: one resolver for the ask, the top bar and ``--doctor``.

A tool can be *asked for* and still be unable to answer: search with no configured
provider, memory whose data folder is not writable, MCP with no server. Three surfaces used
to decide that separately — the pipeline in its answer notes, the top bar in its badges and
``--doctor`` in its report — so a user could read ``Search · on`` while the answer said
``needs setup``. The decision lives here instead, and every surface asks it.

Nothing in this module talks to the network, starts a server or creates a file: it reads
the configuration and, when one is handed in, the service that is already built. The top
bar can therefore resolve on every repaint with no ask in flight.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from coachhud.config import Config
from coachhud.config.paths import memory_db_path
from coachhud.mcpclient import MCPConfigError, ServerSpec, load_specs, mcp_enabled
from coachhud.memory import MemoryError, memory_enabled, probe_readable
from coachhud.search import KEYLESS_PROVIDERS, SearchService, search_enabled
from coachhud.security.redaction import redact

SEARCH = "search"
MEMORY = "memory"
MCP = "mcp"
#: The tool families resolved for a request, in the order the interface shows them.
TOOLS: tuple[str, ...] = (SEARCH, MEMORY, MCP)

#: The tool answers when asked.
ON = "on"
#: The tool is switched on but has nothing to answer with; the ask still completes.
NEEDS_SETUP = "needs_setup"
#: The tool is switched off, for this request or in the configuration.
OFF = "off"


@dataclass(frozen=True)
class ToolState:
    """What one tool can do right now, and why when it cannot."""

    name: str
    state: str
    #: The missing piece, in the words ``--doctor`` uses; empty when the tool is usable.
    reason: str = ""

    @property
    def usable(self) -> bool:
        """True when the tool can answer: ``on``."""
        return self.state == ON

    @property
    def needs_setup(self) -> bool:
        """True when the tool is on but unusable: the state the user must see."""
        return self.state == NEEDS_SETUP

    def describe(self) -> str:
        """Return ``name: state`` plus the reason, one line, for logs and tests."""
        if not self.reason:
            return f"{self.name}: {self.state}"
        return f"{self.name}: {self.state} ({self.reason})"


def search_state(config: Config, *, service: SearchService | None = None) -> ToolState:
    """Return what the search chain can do, without sending a query."""
    if not search_enabled(config):
        # Off is a state, not a fault: the reason names the switch that turned it off, so
        # a badge whose toggle is on can still explain itself in the tooltip.
        profile = config.profiles().get(config.active_profile, {})
        mode = str(profile.get("search", "inherit") or "inherit")
        reason = f"the profile sets search = {mode}" if mode == "off" else "search.enabled = false"
        return ToolState(SEARCH, OFF, reason)
    service = service if service is not None else SearchService(config)
    if not service.slots:
        return ToolState(SEARCH, NEEDS_SETUP, "search.chain is empty, so no provider is tried")
    usable = [slot for slot in service.slots if slot.usable]
    if not usable:
        blocked = "; ".join(slot.describe() for slot in service.slots if not slot.usable)
        return ToolState(SEARCH, NEEDS_SETUP, blocked or "no provider is usable")
    if all(slot.name in KEYLESS_PROVIDERS for slot in usable):
        # The public engines answer a bot challenge to anything that is not a browser. Sending
        # the query anyway burns the request budget and fills the answer with two failure
        # notes; saying "needs setup" is the honest state, and the ask completes without it.
        return ToolState(
            SEARCH,
            NEEDS_SETUP,
            "only keyless engines are configured, and they answer a bot challenge instead of "
            "results: set search.searxng_url or a keyed provider",
        )
    return ToolState(SEARCH, ON)


def memory_state(config: Config) -> ToolState:
    """Return what the local memory can do, opening nothing and writing nothing."""
    if not memory_enabled(config):
        return ToolState(MEMORY, OFF, "memory.enabled = false")
    if str(config.get("memory.backend", "sqlite") or "sqlite") == "chroma":
        url = str(config.get("memory.chroma_url", "") or "").strip()
        env_name = str(config.get("memory.chroma_url_env", "COACH_CHROMA_URL") or "")
        if not url and not (env_name and os.environ.get(env_name, "").strip()):
            return ToolState(
                MEMORY, NEEDS_SETUP, "memory.chroma_url is empty, so nothing is shared"
            )
        return ToolState(MEMORY, ON)
    configured = str(config.get("memory.db_path", "") or "").strip()
    try:
        database = Path(configured).expanduser() if configured else memory_db_path()
    except (OSError, RuntimeError) as exc:  # no resolvable data directory at all
        return ToolState(MEMORY, NEEDS_SETUP, f"the data folder is unknown: {exc}")
    folder = database.parent
    # A folder that does not exist yet is made on the first write, so it is not a gap; one
    # that exists and cannot be written is, and the ask would fail on its first memory save.
    if folder.exists() and not os.access(folder, os.W_OK):
        return ToolState(
            MEMORY, NEEDS_SETUP, f"the data folder is not writable: {redact(str(folder))}"
        )
    # The file may exist and still be unusable — corrupted, from a newer schema, or handed
    # over with permissions that deny reading. Probing opens it read-only and is cheap.
    try:
        probe_readable(database)
    except MemoryError as exc:
        return ToolState(MEMORY, NEEDS_SETUP, redact(str(exc)))
    return ToolState(MEMORY, ON)


def mcp_state(config: Config, *, specs: list[ServerSpec] | None = None) -> ToolState:
    """Return what MCP can offer, without starting any server."""
    if not mcp_enabled(config):
        reason = (
            "app.safe_mode forces MCP off" if config.get("app.safe_mode") else "mcp.enabled = false"
        )
        return ToolState(MCP, OFF, reason)
    try:
        specs = specs if specs is not None else load_specs(config)
    except MCPConfigError as exc:
        return ToolState(MCP, NEEDS_SETUP, f"the server table is invalid: {exc}")
    if not specs:
        return ToolState(MCP, NEEDS_SETUP, "no [[mcp.servers]] table is configured")
    if not any(spec.enabled for spec in specs):
        return ToolState(MCP, NEEDS_SETUP, f"{len(specs)} server(s) configured, none enabled")
    return ToolState(MCP, ON)


def resolve_tools(
    config: Config,
    *,
    search: SearchService | None = None,
    specs: list[ServerSpec] | None = None,
) -> dict[str, ToolState]:
    """Return ``name -> ToolState`` for every built-in tool family.

    Safe mode is decided here, once, for all three: the window resolves availability
    from the configuration it holds while an ask resolves it from the effective one, so a
    per-family check left search and memory saying ``needs setup`` in the one mode whose
    whole promise is that they are off.
    """
    if bool(config.get("app.safe_mode", False)):
        return {name: ToolState(name, OFF, "app.safe_mode forces it off") for name in TOOLS}
    return {
        SEARCH: search_state(config, service=search),
        MEMORY: memory_state(config),
        MCP: mcp_state(config, specs=specs),
    }


__all__ = [
    "MCP",
    "MEMORY",
    "NEEDS_SETUP",
    "OFF",
    "ON",
    "SEARCH",
    "TOOLS",
    "ToolState",
    "mcp_state",
    "memory_state",
    "resolve_tools",
    "search_state",
]
