"""Configuration: defaults, merge, validation, migration, atomic save, hot reload."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from coachhud.config import Config, ConfigError, load
from coachhud.config.migrate import MigrationError, migrate
from coachhud.config.paths import config_dir, data_dir, default_config_path
from coachhud.config.schema import SCHEMA_VERSION, SECTIONS, all_paths

#: The whole factory tree, byte for byte. A default is a product decision, so changing one
#: means changing this file in the same commit: the diff is the review, and no default can
#: drift in as a side effect of an unrelated edit.
FROZEN_DEFAULTS = Path(__file__).parent / "fixtures" / "config-defaults.toml"


def test_defaults_are_frozen() -> None:
    expected = FROZEN_DEFAULTS.read_text(encoding="utf-8")
    assert Config.defaults().to_toml() == expected, (
        "the factory defaults changed: edit tests/fixtures/config-defaults.toml in the same "
        "commit and say why in the message"
    )


def test_defaults_that_the_contract_names_are_the_declared_ones() -> None:
    """A frozen snapshot alone would bless a wrong value: the named defaults are asserted."""
    config = Config.defaults()
    # Continuous coaching is the product: armed on every profile, both engines.
    assert config.get("triggers.continuous_enabled") is True
    assert config.get("triggers.continuous_interval_s") == 4
    assert config.get("triggers.advice_min_gap_s") == 45
    assert config.get("triggers.frames_per_minute") == 6
    # Built-in tools ship enabled and local-first.
    assert config.get("search.enabled") is True
    assert config.get("memory.enabled") is True
    assert config.get("memory.autocapture") is True
    assert config.get("memory.backend") == "sqlite"
    # MCP runs third-party code: off until the user configures it.
    assert config.get("mcp.enabled") is False
    # Learning is on, but a session leaves no trace unless asked.
    assert config.get("learning.enabled") is True
    assert config.get("learning.session_persist") is False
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
    assert migrated["triggers"]["continuous_enabled"] is True
    assert migrated["triggers"]["continuous_interval_s"] == 4
    assert migrated["triggers"]["continuous_max_asks"] == 0
    assert migrated["triggers"]["continuous_stop_on_error"] is False
    assert Config(migrated).get("triggers.continuous_enabled") is True


def test_a_coaching_cadence_the_player_chose_survives_the_upgrade() -> None:
    """Only the old factory values move: a chosen cadence and cap are the player's.

    A pause is a different thing again — it lives in ``triggers.paused_profiles`` — so a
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
    assert migrated["triggers"]["continuous_interval_s"] == 12
    assert migrated["triggers"]["continuous_max_asks"] == 5
    assert migrated["triggers"]["paused_profiles"] == ["ranked"]
    assert Config(migrated).get("triggers.continuous_interval_s") == 12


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
    assert upgraded.get("triggers.continuous_enabled") is True
    again = load(upgraded.save(tmp_path / "rewritten.toml"))
    assert again.to_dict() == upgraded.to_dict()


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
    assert effective.get("triggers.continuous_enabled") is False
    # The original object is untouched: effective() returns a copy.
    assert config.get("search.enabled") is True


def test_an_online_profile_keeps_the_coach_the_player_switched_on() -> None:
    """The online context warns; it no longer overrides the player's own setting."""
    config = Config.defaults()
    config.data["profiles"]["default"]["context"] = "online"
    assert config.effective().get("triggers.continuous_enabled") is True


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
