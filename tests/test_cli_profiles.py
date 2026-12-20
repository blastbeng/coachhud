"""``coachhud --profiles``: the supported route to a rename that carries the knowledge.

The game namespace is the profile id, so a rename is a new namespace. Editing
``[profiles.*]`` by hand, or ``--set``, renames the key and leaves the memory and the
learned facts under an id nothing reads again — the failure the ``game:<id>`` namespace
was meant to remove. The command is tested here for the observable effect: the file on
disk, and the knowledge read back from the new id.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from coachhud.cli import EXIT_GATE_FAILED, EXIT_OK, EXIT_USAGE, main
from coachhud.config import Config, load
from coachhud.memory import FactStore, MemoryStore

GAME = "Path of Exile 2"
PROFILE = "poe2"
RENAMED = "poe2-season2"


def make_config(tmp_path: Path) -> Path:
    """Write a configuration with two profiles, the second one active, and its own DBs."""
    path = tmp_path / "config.toml"
    config = Config.defaults()
    config.set("memory.db_path", str(tmp_path / "memory.db"))
    config.set("coach.learning.db_path", str(tmp_path / "learning.db"))
    config.set("profiles.default.game", "Default game")
    config.set("profiles.poe2.game", GAME)
    config.set("profiles.poe2.context", "singleplayer")
    config.activate_profile(PROFILE)
    config.save(path)
    return path


def store_knowledge(path: Path) -> None:
    """Give the active profile one memory entry and one corrected fact."""
    config = load(path)
    memory = MemoryStore(config, session_id="s1")
    memory.remember_teaching("those four minions are mine")
    memory.close()
    facts = FactStore(config, clock=lambda: 1_700_000_000.0)
    facts.correct_ownership("minions", "mine")
    facts.close()


def test_profiles_lists_every_profile_and_the_namespace_it_owns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = make_config(tmp_path)
    assert main(["--config", str(path), "--profiles"]) == EXIT_OK
    output = capsys.readouterr().out
    assert f"game:{PROFILE}" in output
    assert "game:default" in output
    assert "(active)" in output
    assert GAME in output
    assert "2 profile(s)" in output


def test_the_list_shows_the_per_profile_answer_language_and_overrides(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The CLI shows the same per-profile fields the Profiles screen edits."""
    path = make_config(tmp_path)
    config = load(path)
    config.set("profiles.poe2.answer_language", "it")
    config.set("profiles.poe2.coach.tick_interval_s", 2)
    config.set("profiles.poe2.tts.rate", 1.25)
    config.save(path)

    assert main(["--config", str(path), "--profiles", "list"]) == EXIT_OK
    output = capsys.readouterr().out
    row = next(line for line in output.splitlines() if "game:poe2" in line)
    assert "answers:it" in row
    assert "coach:tick_interval_s" in row
    assert "tts:rate" in row
    plain = next(line for line in output.splitlines() if "game:default" in line)
    assert "answers:" not in plain
    assert "coach:" not in plain
    assert "tts:" not in plain

    from coachhud import profiles as profile_rules

    described = profile_rules.find(load(path), PROFILE).describe()
    assert "answers in it" in described
    assert "coach overrides: tick_interval_s" in described
    assert "voice overrides: rate" in described


def test_a_rename_carries_the_memory_and_the_learned_facts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The whole point of the command: the knowledge is read under the new id."""
    path = make_config(tmp_path)
    store_knowledge(path)

    assert main(["--config", str(path), "--profiles", "rename", PROFILE, RENAMED]) == EXIT_OK
    output = capsys.readouterr().out
    assert f"renamed {PROFILE!r} to {RENAMED!r}" in output
    assert "2 entry/entries of knowledge now live under game:poe2-season2" in output

    written = path.read_text(encoding="utf-8")
    assert f"[profiles.{RENAMED}]" in written
    assert f"[profiles.{PROFILE}]" not in written

    reloaded = load(path)
    assert reloaded.active_profile == RENAMED
    memory = MemoryStore(reloaded, session_id="s2")
    assert memory.entries(f"game:{PROFILE}") == []
    assert [entry.text for entry in memory.entries(f"game:{RENAMED}")]
    memory.close()
    facts = FactStore(reloaded, clock=lambda: 1_700_000_000.0)
    assert facts.game_key() == RENAMED
    assert facts.lookup("entity.ownership:minions") is not None
    facts.close()


def test_a_rename_with_nothing_stored_says_so_instead_of_failing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = make_config(tmp_path)
    assert main(["--config", str(path), "--profiles", "rename", PROFILE, RENAMED]) == EXIT_OK
    assert "nothing was stored" in capsys.readouterr().out


def test_the_fallback_profile_cannot_be_renamed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = make_config(tmp_path)
    before = path.read_text(encoding="utf-8")
    assert main(["--config", str(path), "--profiles", "rename", "default", "other"]) == (
        EXIT_GATE_FAILED
    )
    assert "fallback" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == before


def test_a_rename_onto_a_taken_name_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = make_config(tmp_path)
    before = path.read_text(encoding="utf-8")
    assert main(["--config", str(path), "--profiles", "rename", PROFILE, "default"]) == (
        EXIT_GATE_FAILED
    )
    assert "already exists" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == before


@pytest.mark.parametrize(
    "words",
    [
        ["bogus"],
        ["rename"],
        ["rename", "poe2"],
        ["rename", "poe2", "poe2-season2", "extra"],
        ["list", "extra"],
    ],
)
def test_a_malformed_profiles_action_is_a_usage_error(
    tmp_path: Path, words: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    path = make_config(tmp_path)
    before = path.read_text(encoding="utf-8")
    assert main(["--config", str(path), "--profiles", *words]) == EXIT_USAGE
    assert capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == before


def test_the_window_and_the_command_share_one_move(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rename has one route: the window calls the same function the command calls."""
    from coachhud.memory import knowledge
    from coachhud.ui.main_window import MainWindow

    seen: list[tuple[str, str]] = []

    def fake_move(config, old, new, *, store_factory=None):
        seen.append((old, new))
        return 7

    monkeypatch.setattr(knowledge, "move_game", fake_move)
    assert MainWindow.move_profile_knowledge(_Window(), "poe2", "poe2-season2") == 7
    assert seen == [("poe2", "poe2-season2")]


class _Window:
    """The two attributes ``move_profile_knowledge`` reads, and nothing else."""

    config = Config.defaults()
    _memory_store_factory = None
