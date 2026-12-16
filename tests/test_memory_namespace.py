"""The namespace of a game's memory: the profile id, and the old keys that become it.

Until 1.26 the game collection was keyed by the game's *name* (``game:<game-name>``),
and before that by ``profile:<name>``. The blueprint names one key, ``game:<profile-id>``,
for two reasons that are asserted here: two profiles of one title never share a
correction, and a rename never orphans what the player taught.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from coachhud.config import Config
from coachhud.memory import FactStore, MemoryStore


def make_config(tmp_path: Path, *, game: str = "Path of Exile 2") -> Config:
    config = Config.defaults()
    config.set("memory.db_path", str(tmp_path / "memory.db"))
    config.set("coach.learning.db_path", str(tmp_path / "learning.db"))
    config.set("profiles.default.game", game)
    config.require_valid()
    return config


# ----------------------------------------------------------------- the legacy keys
def test_the_legacy_profile_collection_is_adopted_once_and_never_written_again(
    tmp_path: Path, caplog
) -> None:
    """A note stored as ``profile:<name>`` by 1.25 moves to ``game:<id>`` on first use."""
    config = make_config(tmp_path)
    writer = MemoryStore(config, session_id="s1")
    # The old key, written literally: the alias now resolves to the game collection, so a
    # caller that still names it gets the concrete collection it used to be stored in.
    writer.remember("the alpha opener beats the beta wall", collection="profile:default")
    writer.close()

    with caplog.at_level(logging.INFO, logger="coachhud.memory.store"):
        reader = MemoryStore(config, session_id="s2")
    texts = [entry.text for entry in reader.entries("game:default")]
    assert texts == ["the alpha opener beats the beta wall"]
    assert reader.entries("profile:default") == []
    assert any("profile:default moved to game:default" in line for line in caplog.messages)
    reader.close()


def test_the_old_game_name_collection_is_adopted(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    writer = MemoryStore(config, session_id="s1")
    writer.remember(
        "the four creatures around me are my minions", collection="game:path-of-exile-2"
    )
    writer.close()

    reader = MemoryStore(config, session_id="s2")
    assert [entry.text for entry in reader.entries("game:default")] == [
        "the four creatures around me are my minions"
    ]
    assert reader.entries("game:path-of-exile-2") == []
    reader.close()


def test_the_adoption_keeps_one_copy_when_the_text_is_already_there(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    writer = MemoryStore(config, session_id="s1")
    writer.remember("the alpha opener beats the beta wall")
    writer.remember("the alpha opener beats the beta wall", collection="profile:default")
    writer.close()

    reader = MemoryStore(config, session_id="s2")
    assert len(reader.entries("game:default")) == 1
    reader.close()


def test_a_durable_fact_keyed_by_the_game_name_moves_to_the_profile_key(tmp_path: Path) -> None:
    """The fact store did the same thing, so the same one-time move applies to it."""
    config = make_config(tmp_path)
    store = FactStore(config, clock=lambda: 1_700_000_000.0)
    store.correct_ownership("minions", "mine")
    store.close()
    # Rewrite the row the way 1.25 stored it: scope game, keyed by the game's name.
    connection = sqlite3.connect(tmp_path / "learning.db")
    connection.execute("UPDATE facts SET scope_key = 'path-of-exile-2' WHERE scope = 'game'")
    connection.commit()
    connection.close()

    reopened = FactStore(config, clock=lambda: 1_700_000_000.0)
    fact = reopened.lookup("entity.ownership:minions")
    assert fact is not None
    assert fact.scope_key == "default"
    assert reopened.game_key() == "default"
    reopened.close()
    rows = (
        sqlite3.connect(tmp_path / "learning.db")
        .execute("SELECT scope_key FROM facts WHERE scope = 'game'")
        .fetchall()
    )
    assert [row[0] for row in rows] == ["default"]


def test_every_scope_key_is_the_profile_id_and_session_keys_follow_it(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    store = FactStore(config, clock=lambda: 1_700_000_000.0, session_id="s1")
    assert store.game_key() == "default"
    assert store.session_key() == "default:s1"
    store.close()


# ------------------------------------------------------------------------ a rename
def test_renaming_a_profile_moves_its_memory_and_its_facts(tmp_path: Path) -> None:
    """A rename moves the configuration key, so the knowledge has to move with it."""
    config = make_config(tmp_path)
    store = MemoryStore(config, session_id="s1")
    store.remember_teaching("those four minions are mine")
    facts = FactStore(config, clock=lambda: 1_700_000_000.0)
    facts.correct_ownership("minions", "mine")

    assert store.move_game("default", "poe2-melee") == 1
    assert facts.move_game("default", "poe2-melee") == 1
    assert store.entries("game:default") == []
    assert [entry.text for entry in store.entries("game:poe2-melee")] == [
        "The player told you, about Path of Exile 2: those four minions are mine"
    ]

    config.set("profiles.poe2-melee.game", "Path of Exile 2")
    config.data["profiles"]["poe2-melee"].update(dict(config.data["profiles"]["default"]))
    del config.data["profiles"]["default"]
    config.activate_profile("poe2-melee")
    config.require_valid()
    moved = FactStore(config, clock=lambda: 1_700_000_000.0)
    assert moved.lookup("entity.ownership:minions") is not None
    assert moved.game_key() == "poe2-melee"
    moved.close()
    store.close()
    facts.close()
