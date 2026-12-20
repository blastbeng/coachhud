"""Configuration: defaults, merge, validation, migration, atomic save, hot reload."""

from __future__ import annotations

import copy
import os
import re
import sys
from pathlib import Path

import pytest

from coachhud.config import Config, ConfigError, load
from coachhud.config.migrate import MigrationError, migrate
from coachhud.config.paths import config_dir, data_dir, default_config_path
from coachhud.config.schema import SCHEMA_VERSION, SECTIONS, SYNTHETIC_TARGETS, all_paths

#: The whole factory tree, byte for byte. A default is a product decision, so changing one
#: means changing this file in the same commit: the diff is the review, and no default can
#: drift in as an unrelated edit.
FROZEN_DEFAULTS = Path(__file__).parent / "fixtures" / "config-defaults.toml"


def _resolved_snapshot() -> str:
    """Return the frozen snapshot with the one platform-dependent default of this machine.

    ``probe.synthetic_targets`` is the declared synthetic window of the platform the app runs
    on (`notepad` on Windows, `xterm` on Linux), so the same snapshot has to be read on both
    runners. Everything else stays byte for byte, and the value it may take is asserted by
    name in ``test_the_declared_synthetic_targets_are_the_named_two``.
    """
    text = FROZEN_DEFAULTS.read_text(encoding="utf-8")
    declared = ", ".join(f'"{name}"' for name in SYNTHETIC_TARGETS)
    return re.sub(
        r"^synthetic_targets = \[.*\]$",
        f"synthetic_targets = [{declared}]",
        text,
        count=1,
        flags=re.MULTILINE,
    )


def test_defaults_are_frozen() -> None:
    expected = _resolved_snapshot()
    assert Config.defaults().to_toml() == expected, (
        "the factory defaults changed: edit tests/fixtures/config-defaults.toml in the same "
        "commit and say why in the message"
    )


def test_the_declared_synthetic_targets_are_the_named_two() -> None:
    """The clause names one synthetic window per platform, and the filter understands both.

    A real game is never required to validate capture, so the harness is allowed to create
    exactly one ordinary window and the probe must offer it by name: ``notepad`` on Windows,
    ``xterm`` on Linux. The other platform's entry is still a legal value, so a config written
    on Windows keeps working when the same profile is read on Linux.
    """
    from coachhud.capture.probe import synthetic_reason
    from coachhud.capture.targets import Target

    declared = Config.defaults().get("probe.synthetic_targets")
    if sys.platform == "win32":
        assert declared == ["notepad"]
    else:
        assert declared == ["xterm"]
    assert set(SYNTHETIC_TARGETS) <= {"notepad", "xterm"}

    xterm = Target(
        handle="x11:9",
        title="capture probe xterm",
        process="xterm",
        window_class="XTerm",
        width=400,
        height=300,
    )
    notepad = Target(
        handle="hwnd:11",
        title="Untitled - Notepad",
        process="notepad.exe",
        window_class="Notepad",
        width=400,
        height=300,
    )
    assert synthetic_reason(xterm, ("xterm",)) != ""
    assert synthetic_reason(notepad, ("notepad",)) != ""
    # Matching is on the process, never on the title: a short entry must not offer the desktop.
    assert synthetic_reason(xterm, ("CoachHUD probe",)) == ""
    assert synthetic_reason(notepad, ("notepad", "xterm")) != ""

    # It is a real key, not the name of something that lives elsewhere: --set writes it and
    # the value survives validation, which is what the loader does for ``--set k=v``.
    config = Config.defaults()
    config.set("probe.synthetic_targets", ["xterm", "notepad"])
    config.require_valid()
    assert config.get("probe.synthetic_targets") == ["xterm", "notepad"]


def test_defaults_that_the_contract_names_are_the_declared_ones() -> None:
    """A frozen snapshot alone would bless a wrong value: the named defaults are asserted."""
    config = Config.defaults()
    # Continuous coaching is the product: armed on every profile, both engines.
    assert config.get("coach.enabled") is True
    assert config.get("coach.tick_interval_s") == 4
    assert config.get("coach.debounce_ticks") == 2
    assert config.get("coach.advice_min_gap_s") == 45
    assert config.get("coach.frames_per_minute") == 6
    # Built-in tools ship enabled and local-first.
    assert config.get("search.enabled") is True
    assert config.get("memory.enabled") is True
    assert config.get("memory.autocapture") is True
    assert config.get("memory.backend") == "sqlite"
    # MCP runs third-party code: off until the user configures it.
    assert config.get("mcp.enabled") is False
    # Learning is on, but a session leaves no trace unless asked.
    assert config.get("coach.learning.enabled") is True
    assert config.get("coach.session_persist") is False
    # Brevity belongs to the channel: a toast that vanishes on its own carries one or two
    # lines, so the factory default can never inherit the panel's six-line budget.
    assert 1 <= config.get("delivery.toast_max_lines") <= 2
    assert config.get("delivery.panel_max_lines") > config.get("delivery.toast_max_lines")
    # The dark Visual Studio palette is the only factory theme.
    assert config.get("app.theme") == "coachhud-dark"


def test_defaults_are_complete_and_valid() -> None:
    config = Config.defaults()
    config.require_valid()
    assert config.get("schema_version") == SCHEMA_VERSION
    assert config.get("provider.id") == "echo"
    assert config.get("app.language") == "en"


def test_every_schema_section_is_in_the_defaults() -> None:
    config = Config.defaults()
    for section in SECTIONS:
        assert section.name in config.data
        for field in section.fields:
            assert field.name in config.data[section.name], f"{section.name}.{field.name}"


def test_dump_load_dump_is_stable(tmp_path) -> None:
    config = Config.defaults()
    path = config.save(tmp_path / "config.toml")
    assert config.to_toml() == load(path).to_toml()


def test_partial_file_is_merged_with_defaults(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('schema_version = 1\n[app]\nlanguage = "it"\n', encoding="utf-8")
    config = load(path)
    assert config.get("app.language") == "it"
    assert config.get("search.max_results") == 5


def test_unknown_keys_are_rejected(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("schema_version = 1\n[provider]\nmagic = true\n", encoding="utf-8")
    with pytest.raises(ConfigError) as error:
        load(path)
    assert "provider.magic" in str(error.value)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("app.language", "de"),
        ("provider.max_tokens", 0),
        ("provider.temperature", 3.0),
        ("delivery.channels", []),
        ("delivery.channels", ["bogus"]),
        ("delivery.coach_muted", ["bogus"]),
        ("capture.target_title_regex", "(["),
        ("memory.top_k", 0),
        ("capture.backend", "magic"),
    ],
)
def test_invalid_values_are_reported(path: str, value: object) -> None:
    config = Config.defaults()
    config.data[path.split(".")[0]][path.split(".")[1]] = value
    assert config.validate(), f"{path}={value!r} was accepted"


def test_set_coerces_types_and_creates_profiles() -> None:
    config = Config.defaults()
    config.set("provider.max_tokens", "900")
    config.set("app.safe_mode", "true")
    config.set("delivery.channels", "panel, toast")
    config.set("profiles.ranked.context", "online")
    config.require_valid()
    assert config.get("provider.max_tokens") == 900
    assert config.get("app.safe_mode") is True
    assert config.get("delivery.channels") == ["panel", "toast"]
    assert config.get("profiles.ranked.context") == "online"


@pytest.mark.parametrize(
    "path", ["nope.value", "provider.nope", "profiles.work.nope", "profiles.work", "schema_version"]
)
def test_set_rejects_unknown_paths(path: str) -> None:
    with pytest.raises(ConfigError):
        Config.defaults().set(path, "x")


@pytest.mark.parametrize(
    ("path", "real"),
    [
        ("ui.locale", "app.language"),
        ("ui.theme", "app.theme"),
        ("answer_language", "app.answer_language"),
        ("tts.engine", "delivery.tts_enabled"),
        ("tts.voices.ru-RU", "delivery.tts_voices.ru-RU"),
        ("memory.recall", "memory.enabled"),
    ],
)
def test_a_key_the_notes_call_by_another_name_names_the_real_one(path: str, real: str) -> None:
    """``--set`` never ends on "unknown section" when the setting exists under another name.

    The schema keeps one name per setting, so the wrong name is refused — but the message says
    where the setting really lives, which is the difference between a dead end and a fix.
    """
    with pytest.raises(ConfigError) as error:
        Config.defaults().set(path, "x")
    assert real in str(error.value)


def test_a_map_entry_is_set_by_its_own_key() -> None:
    """A map is written one entry at a time, which is how the docs and the hints spell it.

    ``delivery.tts_voices`` holds free-form locale keys, so ``delivery.tts_voices.ru-RU`` is a
    setting of it and not a section: without that, the migration hint sent the reader from
    ``tts.voices.ru-RU`` to a path ``--set`` refused, a dead end with a map in the middle.
    """
    config = Config.defaults()
    config.set("delivery.tts_voices.ru-RU", "irina")
    config.set("delivery.tts_voices.ru", "Milena")
    config.require_valid()
    assert config.get("delivery.tts_voices") == {"ru-RU": "irina", "ru": "Milena"}

    # The whole-table form still replaces the map, so both spellings keep one meaning.
    config.set("delivery.tts_voices", "it=Alice")
    assert config.get("delivery.tts_voices") == {"it": "Alice"}


def test_two_fresh_configs_do_not_share_their_maps() -> None:
    """``Config.defaults()`` hands out its own maps, never the schema's single object.

    A shared ``{}`` meant that writing ``delivery.tts_voices`` in one configuration rewrote
    the factory default, and every other configuration in the process read the new value.
    """
    first, second = Config.defaults(), Config.defaults()
    first.set("delivery.tts_voices.ru-RU", "irina")

    assert second.get("delivery.tts_voices") == {}
    assert first.section("delivery")["tts_voices"] is not second.section("delivery")["tts_voices"]


def test_the_path_a_migration_hint_names_is_one_set_accepts() -> None:
    """A hint is a fix: the path it prints has to be a path ``--set`` takes."""
    with pytest.raises(ConfigError) as error:
        Config.defaults().set("tts.voices.ru-RU", "irina")
    advised = str(error.value).rpartition("is now ")[2].strip()
    assert advised == "delivery.tts_voices.ru-RU", str(error.value)

    config = Config.defaults()
    config.set(advised, "irina")
    assert config.get("delivery.tts_voices") == {"ru-RU": "irina"}


def test_a_mistyped_key_names_the_nearest_one() -> None:
    """A typo is answered with the key the user meant, in the section they were already in."""
    with pytest.raises(ConfigError) as error:
        Config.defaults().set("coach.tick_intervall_s", "4")
    assert "coach.tick_interval_s" in str(error.value)
    with pytest.raises(ConfigError) as error:
        Config.defaults().set("provder.max_tokens", "10")
    assert "did you mean provider?" in str(error.value)


def test_an_old_section_in_a_file_says_where_its_keys_went() -> None:
    """A file written from the old notes is refused, and the message lists the new homes."""
    problems = Config.from_dict({"ui": {"locale": "it"}}).validate()
    assert any("app.language" in problem for problem in problems)
    assert any("app.theme" in problem for problem in problems)


def test_activate_profile_requires_an_existing_profile() -> None:
    config = Config.defaults()
    config.activate_profile("default")
    with pytest.raises(ConfigError):
        config.activate_profile("nope")


def test_active_profile_must_exist() -> None:
    config = Config.defaults()
    config.data["active_profile"] = "ghost"
    assert any("active_profile" in problem for problem in config.validate())


def test_migration_of_versionless_file() -> None:
    assert migrate({}).get("schema_version") == SCHEMA_VERSION


def test_a_configuration_with_no_expiry_gains_thirty_days_without_deleting() -> None:
    """The old default was "keep forever"; switching it must not drop a user's summaries.

    Every file written by 1.13 carries ``ttl_days = 0``, so the migration moves those to
    30 days *and* marks the limit unconfirmed: the store counts what is older than a month
    and reports it, and deletes only once the user accepts, in the settings or with
    ``--set memory.ttl_confirmed=true``.
    """
    migrated = migrate({"schema_version": 1, "memory": {"ttl_days": 0}})
    assert migrated["schema_version"] == SCHEMA_VERSION
    assert migrated["memory"]["ttl_days"] == 30
    assert migrated["memory"]["ttl_confirmed"] is False


def test_a_configuration_that_already_had_a_limit_needs_no_confirmation() -> None:
    migrated = migrate({"schema_version": 1, "memory": {"ttl_days": 7}})
    assert migrated["memory"]["ttl_days"] == 7
    assert migrated["memory"]["ttl_confirmed"] is True


def test_the_retired_theme_id_is_migrated_everywhere_it_can_appear() -> None:
    """``visual-studio-dark`` is no longer a theme file: the value is rewritten on load.

    All three surfaces that name a theme are covered, because a file that kept the old id
    in one of them would open on a fallback warning while the others looked migrated.
    """
    migrated = migrate(
        {
            "schema_version": 3,
            "app": {"theme": "visual-studio-dark"},
            "delivery": {"panel_theme": "visual-studio-dark", "toast_theme": "high-contrast"},
        }
    )
    assert migrated["schema_version"] == SCHEMA_VERSION
    assert migrated["app"]["theme"] == "coachhud-dark"
    assert migrated["delivery"]["panel_theme"] == "coachhud-dark"
    assert migrated["delivery"]["toast_theme"] == "high-contrast"


def test_the_recalled_profile_collection_is_migrated_to_the_game_one() -> None:
    """The blueprint allows one naming: ``global``, ``game:<profile-id>`` and ``session``.

    Until 1.26 the recalled collections named the active profile's notes ``profile``, the
    legacy ``profile:<name>`` key. The alias is still accepted when a file or a script uses
    it, and it is never written again: the stored value is rewritten here, weights included.
    """
    migrated = migrate(
        {
            "schema_version": 4,
            "memory": {"collections": ["global", "profile"], "weights": ["profile=0.8"]},
        }
    )
    assert migrated["schema_version"] == SCHEMA_VERSION
    assert migrated["memory"]["collections"] == ["global", "game"]
    assert migrated["memory"]["weights"] == ["game=0.8"]


def test_a_configuration_with_the_old_coaching_defaults_is_armed_on_upgrade() -> None:
    """Continuous coaching is the product, so a factory file may not arrive switched off.

    The four keys shipped with the opposite defaults — coach off, one look every thirty
    seconds, twenty advisories and then a stop, a provider error ending the loop — so a
    file written by those releases asks nothing at all or dies quietly mid-session. The
    migration rewrites the values that are still those factory defaults.
    """
    migrated = migrate(
        {
            "schema_version": 5,
            "triggers": {
                "continuous_enabled": False,
                "continuous_interval_s": 30,
                "continuous_max_asks": 20,
                "continuous_stop_on_error": True,
            },
        }
    )
    assert migrated["schema_version"] == SCHEMA_VERSION
    assert migrated["coach"]["enabled"] is True
    assert migrated["coach"]["tick_interval_s"] == 4
    assert migrated["coach"]["max_asks"] == 0
    assert migrated["coach"]["stop_on_error"] is False
    assert Config(migrated).get("coach.enabled") is True


def test_a_coaching_cadence_the_player_chose_survives_the_upgrade() -> None:
    """Only the old factory values move: a chosen cadence and cap are the player's.

    A pause is a different thing again — it lives in ``coach.paused_profiles`` — so a
    profile the player paused starts paused whatever the arming flag says.
    """
    migrated = migrate(
        {
            "schema_version": 5,
            "triggers": {
                "continuous_enabled": True,
                "continuous_interval_s": 12,
                "continuous_max_asks": 5,
                "continuous_stop_on_error": True,
                "paused_profiles": ["ranked"],
            },
        }
    )
    assert migrated["coach"]["tick_interval_s"] == 12
    assert migrated["coach"]["max_asks"] == 5
    assert migrated["coach"]["paused_profiles"] == ["ranked"]
    assert Config(migrated).get("coach.tick_interval_s") == 12


def test_an_upgraded_configuration_round_trips_and_validates(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        "schema_version = 5\n\n[triggers]\ncontinuous_enabled = false\n"
        "continuous_interval_s = 30\ncontinuous_max_asks = 20\n"
        "continuous_stop_on_error = true\n",
        encoding="utf-8",
    )
    upgraded = load(path)
    upgraded.require_valid()
    assert upgraded.get("coach.enabled") is True
    again = load(upgraded.save(tmp_path / "rewritten.toml"))
    assert again.to_dict() == upgraded.to_dict()


def test_version_7_moves_the_coaching_keys_and_nests_what_was_learned() -> None:
    """A v6 file keeps every value it carried: only the table names and four keys change.

    The section was ``[triggers]``, named after the scheduler, and the learned facts sat in
    a flat ``[learning]`` table. Version 7 renamed the section, dropped the ``continuous_``
    prefix the section already carried, and nested the fact store — so a player's cadence,
    their cap, their pause and a hotkey they bound have to survive the rewrite untouched.
    """
    migrated = migrate(
        {
            "schema_version": 6,
            "triggers": {
                "continuous_enabled": False,
                "continuous_interval_s": 12,
                "continuous_max_asks": 5,
                "continuous_stop_on_error": True,
                "paused_profiles": ["ranked"],
                "ask_hotkey": "ctrl+alt+k",
            },
            "learning": {
                "enabled": False,
                "game_fact_cap": 40,
                "session_ttl_days": 7,
                "session_persist": True,
            },
        }
    )

    assert "triggers" not in migrated
    assert "learning" not in migrated
    coach = migrated["coach"]
    assert coach["enabled"] is False
    assert coach["tick_interval_s"] == 12
    assert coach["max_asks"] == 5
    assert coach["stop_on_error"] is True
    assert coach["paused_profiles"] == ["ranked"]
    assert coach["ask_hotkey"] == "ctrl+alt+k"
    # The switch on the sitting belongs to the sitting, not to the fact store.
    assert coach["session_persist"] is True
    assert coach["learning"] == {"enabled": False, "game_fact_cap": 40, "session_ttl_days": 7}
    # The migrated tree is addressable by the new paths, which is what every reader uses.
    assert Config(migrated).get("coach.session_persist") is True
    assert Config(migrated).get("coach.learning.game_fact_cap") == 40


def test_a_current_version_file_is_never_rewritten_again() -> None:
    """Migration is a rewrite of old shapes, not a normalisation of the current one."""
    data = {
        "schema_version": SCHEMA_VERSION,
        "coach": {"enabled": False, "session_persist": True, "learning": {"enabled": True}},
    }
    before = copy.deepcopy(data)
    assert migrate(data) == before


def test_a_configuration_with_the_removed_client_area_setting_still_loads(tmp_path) -> None:
    """The client-area-only toggle was stored and read by nothing, and v8 drops it.

    Client area capture is the documented behaviour of every backend, so the setting
    could never be honoured; a file written by 1.45 still carries the key and the
    loader refuses unknown settings, which is what the migration keeps usable.
    """
    assert "capture.client_area_only" not in all_paths()
    path = tmp_path / "config.toml"
    path.write_text(
        "schema_version = 7\n\n[capture]\nclient_area_only = false\nmax_width = 1280\n",
        encoding="utf-8",
    )
    loaded = load(path)
    loaded.require_valid()
    assert loaded.get("capture.max_width") == 1280
    assert "client_area_only" not in loaded.data["capture"]


def test_an_upgraded_version_6_file_on_disk_keeps_the_sitting_switch(tmp_path) -> None:
    """The one nesting decision a reader cannot guess is asserted through a real load."""
    path = tmp_path / "config.toml"
    path.write_text(
        "schema_version = 6\n\n"
        "[triggers]\ncontinuous_interval_s = 8\n\n"
        "[learning]\nsession_persist = true\n",
        encoding="utf-8",
    )
    loaded = load(path)
    loaded.require_valid()
    assert loaded.get("coach.tick_interval_s") == 8
    assert loaded.get("coach.session_persist") is True
    assert loaded.get("coach.learning.enabled") is True


def test_the_factory_configuration_recalls_the_game_not_the_profile() -> None:
    assert Config.defaults().get("memory.collections") == ["global", "game"]


def test_the_factory_configuration_applies_its_ttl_immediately() -> None:
    config = Config.defaults()
    assert config.get("memory.ttl_days") == 30
    assert config.get("memory.ttl_confirmed") is True


def test_a_configuration_with_the_removed_click_through_setting_still_loads(tmp_path) -> None:
    """``delivery.panel_click_through`` is gone, and an old file must not fail to load.

    The overlay is click-through by design, so the setting was stored and read by
    nothing; v3 drops it. A file written by 1.15 still carries the key, and the loader
    refuses unknown settings, so the migration is what keeps that file usable.
    """
    assert "delivery.panel_click_through" not in all_paths()
    path = tmp_path / "config.toml"
    path.write_text(
        'schema_version = 2\n\n[delivery]\nchannels = ["panel"]\npanel_click_through = false\n',
        encoding="utf-8",
    )
    loaded = load(path)
    loaded.require_valid()
    assert loaded.get("delivery.channels") == ["panel"]
    assert "panel_click_through" not in loaded.data["delivery"]


def test_newer_schema_is_refused() -> None:
    with pytest.raises(MigrationError):
        migrate({"schema_version": SCHEMA_VERSION + 1})


def test_non_integer_schema_version_is_refused() -> None:
    with pytest.raises(MigrationError):
        migrate({"schema_version": "one"})


def test_save_is_atomic_and_leaves_no_temp_files(tmp_path) -> None:
    path = Config.defaults().save(tmp_path / "config.toml")
    assert path.exists()
    assert sorted(item.name for item in tmp_path.iterdir()) == ["config.toml"]
    assert path.read_text(encoding="utf-8").startswith(f"schema_version = {SCHEMA_VERSION}")


def test_reload_if_changed_picks_up_edits(tmp_path) -> None:
    path = Config.defaults().save(tmp_path / "config.toml")
    config = load(path)
    assert config.reload_if_changed() is False

    path.write_text(path.read_text(encoding="utf-8").replace('language = "en"', 'language = "it"'))
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1_000_000_000))
    assert config.reload_if_changed() is True
    assert config.get("app.language") == "it"


def test_defaults_are_used_when_the_file_is_missing(tmp_path) -> None:
    config = load(tmp_path / "missing.toml")
    config.require_valid()
    assert config.source_path == tmp_path / "missing.toml"


def test_require_exists_rejects_a_missing_file(tmp_path) -> None:
    with pytest.raises(ConfigError):
        load(tmp_path / "missing.toml", require_exists=True)


def test_safe_mode_disables_optional_subsystems() -> None:
    config = Config.defaults()
    config.data["app"]["safe_mode"] = True
    for section in ("search", "memory", "mcp"):
        config.data[section]["enabled"] = True
    effective = config.effective()
    assert not any(effective.get(f"{section}.enabled") for section in ("search", "memory", "mcp"))
    # The coaching loop is an optional subsystem too: safe mode stops it.
    assert effective.get("coach.enabled") is False
    # The original object is untouched: effective() returns a copy.
    assert config.get("search.enabled") is True


def test_an_online_profile_keeps_the_coach_the_player_switched_on() -> None:
    """The online context warns; it no longer overrides the player's own setting."""
    config = Config.defaults()
    config.data["profiles"]["default"]["context"] = "online"
    assert config.effective().get("coach.enabled") is True


def test_config_error_lists_every_problem() -> None:
    config = Config.defaults()
    config.data["app"]["language"] = "de"
    config.data["provider"]["max_tokens"] = -1
    with pytest.raises(ConfigError) as error:
        config.require_valid()
    assert len(error.value.problems) >= 2
    assert "app.language" in str(error.value)


def test_paths_honour_the_environment(monkeypatch, tmp_path) -> None:
    # The two explicit overrides win over every platform variable, so they are cleared
    # here: this test is about the XDG/Windows path the app uses day to day.
    monkeypatch.delenv("COACHHUD_CONFIG_HOME", raising=False)
    monkeypatch.delenv("COACHHUD_HOME", raising=False)
    if sys.platform == "win32":
        monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    else:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("COACHHUD_CONFIG", str(tmp_path / "explicit.toml"))
    assert config_dir() == tmp_path / "cfg" / "coachhud"
    assert data_dir() == tmp_path / "data" / "coachhud"
    assert default_config_path() == tmp_path / "explicit.toml"


def test_the_explicit_overrides_point_at_the_folders_themselves(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("COACHHUD_CONFIG_HOME", str(tmp_path / "somewhere" / "config"))
    monkeypatch.setenv("COACHHUD_HOME", str(tmp_path / "somewhere" / "data"))
    assert config_dir() == tmp_path / "somewhere" / "config"
    assert data_dir() == tmp_path / "somewhere" / "data"


def test_all_paths_covers_every_section() -> None:
    paths = all_paths()
    assert "provider.max_tokens" in paths
    assert "profiles.<name>" in paths


def test_a_profile_overrides_the_coaching_cadence_without_touching_the_global_value(
    tmp_path,
) -> None:
    """A puzzle and a shooter share one coach config but coach at their own pace."""
    config = Config.defaults()
    config.set("profiles.arpg.game", "Sample ARPG")
    config.set("profiles.arpg.coach.tick_interval_s", "2")
    config.set("profiles.arpg.coach.advice_per_minute", "8")
    config.require_valid()
    assert config.get("coach.tick_interval_s") == 4
    assert config.coach_value("tick_interval_s") == 4
    config.activate_profile("arpg")
    assert config.coach_value("tick_interval_s") == 2
    assert config.coach_value("advice_per_minute") == 8
    # An unset key on the profile keeps inheriting the global value.
    assert config.coach_value("advice_per_hour") == 60
    config.activate_profile("default")
    assert config.coach_value("tick_interval_s") == 4

    path = tmp_path / "config.toml"
    config.save(path)
    text = path.read_text()
    assert "[profiles.arpg.coach]" in text
    assert "[profiles.default.coach]" not in text
    loaded = load(path)
    loaded.require_valid()
    loaded.activate_profile("arpg")
    assert loaded.coach_value("tick_interval_s") == 2
    assert loaded.profile_coach("arpg") == {"tick_interval_s": 2, "advice_per_minute": 8}
    assert loaded.to_toml().count("[profiles.arpg.coach]") == 1


def test_clearing_a_profile_override_inherits_the_global_value_again() -> None:
    config = Config.defaults()
    config.set_profile_coach("tick_interval_s", 2)
    assert config.coach_value("tick_interval_s") == 2
    config.clear_profile_coach("tick_interval_s")
    assert config.profile_coach() == {}
    assert "coach" not in config.profile()
    assert config.coach_value("tick_interval_s") == 4


def test_a_profile_override_is_validated_like_the_global_key() -> None:
    config = Config.defaults()
    config.set("profiles.default.coach.tick_interval_s", 0)
    problems = config.validate()
    assert any(
        problem.startswith("profiles.default.coach.tick_interval_s:")
        and "below the minimum" in problem
        for problem in problems
    )


def test_an_unknown_profile_override_is_rejected_with_the_known_keys() -> None:
    config = Config.defaults()
    config.data["profiles"]["default"]["coach"] = {"tick_seconds": 2}
    problems = config.validate()
    assert any("profiles.default.coach.tick_seconds: unknown setting" in p for p in problems)
    with pytest.raises(ConfigError) as error:
        config.set("profiles.default.coach.tick_seconds", 2)
    assert "unknown profile setting tick_seconds" in str(error.value)


def test_a_profile_table_is_not_editable_as_one_value() -> None:
    config = Config.defaults()
    with pytest.raises(ConfigError) as error:
        config.set("profiles.default.coach", {})
    assert "edited key by key" in str(error.value)


def test_an_old_config_without_a_profile_coach_table_still_loads(tmp_path) -> None:
    """Older files omit the sparse table; the loader fills it without complaining."""
    path = tmp_path / "config.toml"
    path.write_text(
        f"schema_version = {SCHEMA_VERSION}\n"
        'active_profile = "default"\n'
        "[profiles.default]\n"
        'game = ""\n'
        'context = "singleplayer"\n'
        'prompt_override = ""\n'
        'prompt_override_version = ""\n'
        'prompt_override_default_sha = ""\n'
        'search = "inherit"\n'
    )
    config = load(path)
    assert config.profile_coach() == {}
    config.require_valid()
    assert config.coach_value("tick_interval_s") == 4


def test_a_profile_voice_and_rate_override_only_that_profile(tmp_path) -> None:
    """TTS is the low-vision path: the voice a player needs follows the game profile."""
    config = Config.defaults()
    config.set("profiles.arpg.game", "Sample ARPG")
    config.set("profiles.arpg.tts.voice", "nova")
    config.set("profiles.arpg.tts.rate", "1.5")
    config.require_valid()
    assert config.tts_value("voice") == "alloy"
    assert config.tts_value("rate") == 1.0
    config.activate_profile("arpg")
    assert config.tts_value("voice") == "nova"
    assert config.tts_value("rate") == 1.5
    # An unset key on the profile keeps inheriting the global delivery value.
    config.set("delivery.tts_volume", 0.5)
    assert config.tts_value("volume") == 0.5
    config.activate_profile("default")
    assert config.tts_value("voice") == "alloy"

    path = tmp_path / "config.toml"
    config.save(path)
    text = path.read_text()
    assert "[profiles.arpg.tts]" in text
    assert "[profiles.default.tts]" not in text
    loaded = load(path)
    loaded.require_valid()
    assert loaded.profile_tts("arpg") == {"voice": "nova", "rate": 1.5}
    loaded.activate_profile("arpg")
    assert loaded.tts_value("rate") == 1.5


def test_clearing_a_profile_voice_override_inherits_the_global_value_again() -> None:
    config = Config.defaults()
    config.set_profile_tts("voice", "nova")
    config.set_profile_tts("rate", 1.5)
    assert config.tts_value("voice") == "nova"
    config.clear_profile_tts("voice")
    config.clear_profile_tts("rate")
    assert config.profile_tts() == {}
    assert "tts" not in config.profile()
    assert config.tts_value("voice") == "alloy"
    assert config.tts_value("rate") == 1.0


def test_a_profile_voice_override_is_validated_and_unknown_keys_are_rejected() -> None:
    config = Config.defaults()
    config.set("profiles.default.tts.rate", 3.0)
    problems = config.validate()
    assert any(
        problem.startswith("profiles.default.tts.rate:") and "above the maximum" in problem
        for problem in problems
    )
    config.data["profiles"]["default"]["tts"]["pitch"] = 2
    assert any("profiles.default.tts.pitch: unknown setting" in p for p in config.validate())
    with pytest.raises(ConfigError) as error:
        config.set_profile_tts("pitch", 2)
    assert "unknown setting" in str(error.value)
    with pytest.raises(ConfigError):
        config.set("profiles.default.tts.pitch", 2)


def test_a_profile_answer_language_overrides_the_global_one(tmp_path) -> None:
    """The answer language follows the game profile as well as the shared configuration."""
    config = Config.defaults()
    config.set("app.language", "en")
    config.set("app.answer_language", "de-DE")
    assert config.answer_language_code() == "de-DE"

    config.set("profiles.arpg.answer_language", "it")
    assert config.answer_language_code() == "de-DE"  # the inactive profile is not the one in use
    config.activate_profile("arpg")
    assert config.answer_language_code() == "it"
    config.require_valid()

    path = tmp_path / "config.toml"
    config.save(path)
    loaded = load(path)
    loaded.require_valid()
    loaded.activate_profile("arpg")
    assert loaded.answer_language_code() == "it"

    config.set("profiles.arpg.answer_language", "")
    assert config.answer_language_code() == "de-DE"


def test_an_empty_answer_language_follows_the_interface_language() -> None:
    config = Config.defaults()
    config.set("app.language", "it")

    assert config.answer_language_code() == "it"
    assert config.answer_language_code("default") == "it"


def test_a_profile_answer_language_is_validated_as_a_string() -> None:
    config = Config.defaults()
    config.data["profiles"]["default"]["answer_language"] = 7

    assert any(
        problem.startswith("profiles.default.answer_language:") and "expected a string" in problem
        for problem in config.validate()
    )
