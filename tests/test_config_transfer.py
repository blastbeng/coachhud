"""Exporting, importing and resetting the configuration, without a window.

The three functions here are the engine behind the Advanced page, so they are tested
on their own: what the file on disk contains, what an invalid file is refused with,
which keys a change summary names, and what a reset does and does not throw away. No
test writes into the user's real folder: ``tests/conftest.py`` points the data and
config directories at a temporary tree for the whole session.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from coachhud.config import Config, ConfigError, load, transfer
from coachhud.config.model import defaults


def make_config(path: Path | None = None) -> Config:
    config = Config(defaults(), path, None)
    config.require_valid()
    return config


# ------------------------------------------------------------------ export
def test_export_writes_a_file_the_loader_accepts(tmp_path: Path) -> None:
    config = make_config()
    config.set("provider.max_tokens", 900)
    target = tmp_path / "exported.toml"

    written = transfer.export_to(config, target)

    assert written == target
    assert target.is_file()
    text = target.read_text(encoding="utf-8")
    assert "max_tokens = 900" in text
    assert tomllib.loads(text)["provider"]["max_tokens"] == 900


def test_export_does_not_move_the_file_the_app_saves_to(tmp_path: Path) -> None:
    own = tmp_path / "config.toml"
    config = make_config(own)

    transfer.export_to(config, tmp_path / "somewhere-else.toml")

    assert config.source_path == own


def test_export_refuses_a_configuration_the_app_cannot_load(tmp_path: Path) -> None:
    config = make_config()
    del config.data["profiles"]["default"]["context"]

    with pytest.raises(ConfigError):
        transfer.export_to(config, tmp_path / "broken.toml")

    assert not (tmp_path / "broken.toml").exists()


def test_export_replaces_an_earlier_file_in_one_step(tmp_path: Path) -> None:
    target = tmp_path / "exported.toml"
    target.write_text("not a configuration at all\n", encoding="utf-8")

    transfer.export_to(make_config(), target)

    assert tomllib.loads(target.read_text(encoding="utf-8"))["schema_version"] >= 1


# ------------------------------------------------------------------ import
def test_import_merges_a_partial_file_with_the_shipped_defaults(tmp_path: Path) -> None:
    source = tmp_path / "partial.toml"
    source.write_text("[provider]\nmax_tokens = 321\n", encoding="utf-8")

    imported = transfer.import_from(source)

    assert imported.get("provider.max_tokens") == 321
    # Everything the file does not mention still comes from the defaults.
    assert imported.get("search.enabled") is True
    assert imported.get("memory.enabled") is True
    assert imported.get("mcp.enabled") is False


def test_import_rejects_a_typo_instead_of_ignoring_it(tmp_path: Path) -> None:
    source = tmp_path / "typo.toml"
    source.write_text("[provider]\nmax_token = 321\n", encoding="utf-8")

    with pytest.raises(ConfigError) as caught:
        transfer.import_from(source)

    assert any("max_token" in problem for problem in caught.value.problems)


def test_import_reports_broken_toml_as_a_configuration_error(tmp_path: Path) -> None:
    source = tmp_path / "broken.toml"
    source.write_text("[provider\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        transfer.import_from(source)


def test_import_of_a_missing_file_names_the_path(tmp_path: Path) -> None:
    missing = tmp_path / "nothing-here.toml"

    with pytest.raises(ConfigError) as caught:
        transfer.import_from(missing)

    assert str(missing) in str(caught.value)


def test_a_full_round_trip_is_stable(tmp_path: Path) -> None:
    config = make_config()
    config.set("provider.id", "openai")
    config.set("delivery.channels", ["panel", "toast"])
    exported = transfer.export_to(config, tmp_path / "round.toml")

    imported = transfer.import_from(exported)

    assert imported.to_toml() == config.to_toml()
    assert transfer.change_summary(config, imported) == ()


def test_import_keeps_the_profile_the_running_app_is_on(tmp_path: Path) -> None:
    config = make_config()
    coop = dict(config.data["profiles"]["default"])
    coop["game"] = "Coop"
    config.data["profiles"]["coop"] = coop
    source = transfer.export_to(config, tmp_path / "two-profiles.toml")

    imported = transfer.import_from(source, profile="coop")

    assert imported.active_profile == "coop"


def test_import_asks_for_a_profile_the_file_does_not_define(tmp_path: Path) -> None:
    source = transfer.export_to(make_config(), tmp_path / "one-profile.toml")

    with pytest.raises(ConfigError):
        transfer.import_from(source, profile="coop")


# ------------------------------------------------------------------ summary
def test_change_summary_names_the_keys_that_differ() -> None:
    before = make_config()
    after = make_config()
    after.set("provider.max_tokens", 900)
    after.set("app.safe_mode", True)

    assert transfer.change_summary(before, after) == (
        "app.safe_mode",
        "provider.max_tokens",
    )


def test_change_summary_is_empty_without_a_difference() -> None:
    assert transfer.change_summary(make_config(), make_config()) == ()


def test_change_summary_sees_a_removed_key() -> None:
    before = make_config()
    after = Config(defaults(), None, None)
    del after.data["provider"]["model"]

    assert transfer.change_summary(before, after) == ("provider.model",)


def test_a_long_summary_stops_listing_and_says_so() -> None:
    assert transfer.summarise(tuple(f"k{index}" for index in range(20))) == (
        "k0, k1, k2, k3, k4, k5, k6, k7, …"
    )
    assert transfer.summarise(()) == ""


# ------------------------------------------------------------------ reset
def test_reset_returns_the_shipped_defaults() -> None:
    config = make_config()
    config.set("provider.id", "openai")
    config.set("capture.max_width", 1920)

    fresh = transfer.reset_from(config)

    assert fresh.get("provider.id") == defaults()["provider"]["id"]
    assert fresh.get("capture.max_width") == defaults()["capture"]["max_width"]


def test_reset_keeps_the_consents_and_nothing_else() -> None:
    config = make_config()
    config.set("app.onboarded", True)
    config.set("app.fair_play_ack", True)
    config.set("app.theme", "high-contrast")

    fresh = transfer.reset_from(config)

    assert fresh.get("app.onboarded") is True
    assert fresh.get("app.fair_play_ack") is True
    assert fresh.get("app.theme") == defaults()["app"]["theme"]


def test_reset_keeps_writing_to_the_same_file(tmp_path: Path) -> None:
    own = tmp_path / "config.toml"
    fresh = transfer.reset_from(make_config(own))

    assert fresh.source_path == own


def test_reset_of_the_declared_path_wins(tmp_path: Path) -> None:
    own = tmp_path / "config.toml"
    other = tmp_path / "other.toml"
    fresh = transfer.reset_from(make_config(own), path=other)

    assert fresh.source_path == other


def test_a_reset_configuration_saves_and_reloads(tmp_path: Path) -> None:
    config = make_config(tmp_path / "config.toml")
    config.set("provider.id", "openai")
    fresh = transfer.reset_from(config, path=tmp_path / "config.toml")
    fresh.save()

    reloaded = load(tmp_path / "config.toml")

    assert reloaded.get("provider.id") == defaults()["provider"]["id"]
