"""The tool-availability resolver: one answer for the ask, the badge and ``--doctor``.

A tool that ships on is not a tool that works. These tests pin the three states — ``on``,
``needs_setup``, ``off`` — against the configuration alone, with no network, no server and
no file created, because that is what the top bar resolves on every repaint.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from coachhud.config import Config
from coachhud.pipeline.availability import (
    MCP,
    MEMORY,
    NEEDS_SETUP,
    OFF,
    ON,
    SEARCH,
    TOOLS,
    ToolState,
    mcp_state,
    memory_state,
    resolve_tools,
    search_state,
)


def test_every_tool_family_is_resolved() -> None:
    states = resolve_tools(Config.defaults())
    assert set(states) == set(TOOLS) == {SEARCH, MEMORY, MCP}


def test_a_keyless_engine_alone_needs_setup(monkeypatch) -> None:
    # The public engines answer a bot challenge to anything that is not a browser, so a chain
    # made only of them is not a backend: it reports the state and the ask runs without it.
    monkeypatch.delenv("COACH_SEARXNG_URL", raising=False)
    config = Config.defaults()
    config.set("search.chain", ["duckduckgo"])
    state = search_state(config)
    assert state.state == NEEDS_SETUP
    assert not state.usable and state.needs_setup
    assert "keyless" in state.reason
    assert "search.searxng_url" in state.reason


def test_one_real_backend_brings_the_chain_back_on(monkeypatch) -> None:
    monkeypatch.delenv("COACH_SEARXNG_URL", raising=False)
    config = Config.defaults()
    config.set("search.chain", ["searxng", "duckduckgo"])
    config.set("search.searxng_url", "http://searxng.test/")
    state = search_state(config)
    assert state.state == ON
    assert state.usable and not state.needs_setup
    assert state.reason == ""


def test_search_enabled_without_a_provider_needs_setup(monkeypatch) -> None:
    monkeypatch.delenv("COACH_SEARXNG_URL", raising=False)
    config = Config.defaults()
    config.set("search.chain", ["searxng"])
    state = search_state(config)
    assert state.state == NEEDS_SETUP
    # The reason names the missing piece, so the badge tooltip can say what to configure.
    assert "searxng" in state.reason
    assert "SearXNG URL" in state.reason


def test_an_empty_search_chain_needs_setup() -> None:
    config = Config.defaults()
    config.set("search.chain", [])
    state = search_state(config)
    assert state.state == NEEDS_SETUP
    assert "search.chain is empty" in state.reason


def test_a_disabled_search_is_off_and_names_the_switch() -> None:
    config = Config.defaults()
    config.set("search.enabled", False)
    state = search_state(config)
    assert state.state == OFF
    # Off is not a gap, but the badge tooltip still says which switch turned it off.
    assert state.reason == "search.enabled = false"


def test_search_off_in_the_profile_wins_over_the_global_default() -> None:
    config = Config.defaults()
    config.set("search.chain", ["duckduckgo"])
    config.set("profiles.default.search", "off")
    state = search_state(config)
    assert state.state == OFF
    assert "the profile sets search = off" in state.reason


def test_memory_needs_no_file_to_be_reported_on(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("COACHHUD_HOME", str(tmp_path / "data"))
    config = Config.defaults()
    config.set("memory.db_path", str(tmp_path / "data" / "memory.db"))
    state = memory_state(config)
    assert state.state == ON
    # Resolving availability must not create the database it asks about.
    assert not (tmp_path / "data" / "memory.db").exists()


def test_memory_in_an_unwritable_folder_needs_setup(tmp_path) -> None:
    folder = tmp_path / "readonly"
    folder.mkdir()
    folder.chmod(0o500)
    try:
        if os.access(folder, os.W_OK):  # pragma: no cover - a root runner can write anywhere
            pytest.skip("this user can write into a read-only folder")
        config = Config.defaults()
        config.set("memory.db_path", str(folder / "memory.db"))
        state = memory_state(config)
        assert state.state == NEEDS_SETUP
        assert "not writable" in state.reason
    finally:
        folder.chmod(0o700)


def test_a_corrupt_memory_database_needs_setup(tmp_path) -> None:
    database = tmp_path / "memory.db"
    database.write_bytes(b"\x00 garbage bytes, not a database")
    config = Config.defaults()
    config.set("memory.db_path", str(database))
    state = memory_state(config)
    assert state.state == NEEDS_SETUP
    assert "memory.db" in state.reason
    assert "cannot read" in state.reason


def test_chroma_without_a_url_needs_setup(monkeypatch) -> None:
    monkeypatch.delenv("COACH_CHROMA_URL", raising=False)
    config = Config.defaults()
    config.set("memory.backend", "chroma")
    state = memory_state(config)
    assert state.state == NEEDS_SETUP
    assert "chroma_url" in state.reason


def test_memory_disabled_is_off() -> None:
    config = Config.defaults()
    config.set("memory.enabled", False)
    state = memory_state(config)
    assert state.state == OFF
    assert state.reason == "memory.enabled = false"


def test_mcp_ships_off() -> None:
    # MCP runs third-party code: off is the shipped state, not a gap to report.
    state = mcp_state(Config.defaults())
    assert state.state == OFF
    assert state.reason == "mcp.enabled = false"


def test_mcp_enabled_without_servers_needs_setup() -> None:
    config = Config.defaults()
    config.set("mcp.enabled", True)
    state = mcp_state(config)
    assert state.state == NEEDS_SETUP
    assert "mcp.servers" in state.reason


def test_mcp_servers_added_but_all_disabled_needs_setup() -> None:
    config = Config.defaults()
    config.set("mcp.enabled", True)
    config.data["mcp"]["servers"] = [
        {"id": "fake", "enabled": False, "transport": "stdio", "command": "python"}
    ]
    state = mcp_state(config)
    assert state.state == NEEDS_SETUP
    assert "none enabled" in state.reason


def test_mcp_with_an_enabled_server_is_on() -> None:
    config = Config.defaults()
    config.set("mcp.enabled", True)
    config.data["mcp"]["servers"] = [
        {"id": "fake", "enabled": True, "transport": "stdio", "command": "python"}
    ]
    state = mcp_state(config)
    assert state.state == ON
    assert state.reason == ""


def test_a_state_describes_itself_for_logs() -> None:
    assert ToolState(SEARCH, ON).describe() == "search: on"
    assert ToolState(SEARCH, NEEDS_SETUP, "no provider").describe() == (
        "search: needs_setup (no provider)"
    )


def test_safe_mode_switches_mcp_off() -> None:
    config = Config.defaults()
    config.set("mcp.enabled", True)
    config.data["mcp"]["servers"] = [
        {"id": "fake", "enabled": True, "transport": "stdio", "command": "python"}
    ]
    config.set("app.safe_mode", True)
    state = mcp_state(config)
    assert state.state == OFF
    assert "safe_mode" in state.reason


def test_resolving_writes_nothing_into_the_data_directory(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("COACHHUD_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("COACHHUD_CONFIG_HOME", str(tmp_path / "config"))
    resolve_tools(Config.defaults())
    assert not Path(tmp_path / "data").exists() or list(Path(tmp_path / "data").iterdir()) == []
