"""Identity matching: process, title pattern, class, and the cached handle."""

from __future__ import annotations

import pytest

from coachhud.capture import (
    Identity,
    IdentityError,
    TargetNotAttached,
    attach,
    clear_target,
    resolve_target,
)
from coachhud.capture.identity import Identity as IdentityClass
from coachhud.capture.targets import Target
from coachhud.config import Config

GAME = Target(
    handle="hwnd:4242",
    title="Crimson Vale — Main Menu",
    process="CrimsonVale.exe",
    window_class="CrimsonWindow",
    width=1920,
    height=1080,
)
OTHER = Target(
    handle="hwnd:99",
    title="Browser",
    process="firefox.exe",
    window_class="MozillaWindowClass",
    width=1280,
    height=900,
)


def test_process_matching_ignores_case_and_the_exe_suffix() -> None:
    assert Identity(process="crimsonvale").matches(GAME)
    assert not Identity(process="crimsonvale").matches(OTHER)


def test_title_pattern_is_a_case_insensitive_search() -> None:
    assert Identity(title_regex="crimson vale").matches(GAME)
    assert Identity(title_regex="^Crimson").matches(GAME)
    assert not Identity(title_regex="browser").matches(GAME)


def test_class_matching_is_exact_and_case_insensitive() -> None:
    assert Identity(window_class="crimsonwindow").matches(GAME)
    assert not Identity(window_class="Crimson").matches(GAME)


def test_every_constraint_must_match() -> None:
    identity = Identity(process="crimsonvale", window_class="MozillaWindowClass")
    assert not identity.matches(GAME)


def test_an_invalid_pattern_is_reported_immediately() -> None:
    with pytest.raises(IdentityError) as error:
        Identity(title_regex="[unclosed")
    assert "invalid title pattern" in str(error.value)


def test_empty_identity_matches_nothing_in_particular() -> None:
    assert Identity().empty is True
    assert Identity(process="x").empty is False


def test_cached_handle_wins_when_it_still_exists() -> None:
    identity = Identity(process="firefox", handle="hwnd:4242")
    assert resolve_target([GAME, OTHER], identity) is GAME


def test_stale_handle_falls_back_to_the_stored_constraints() -> None:
    identity = Identity(process="crimsonvale", handle="hwnd:1")
    assert resolve_target([GAME, OTHER], identity) is GAME


def test_handle_only_identity_does_not_match_by_accident() -> None:
    assert resolve_target([GAME, OTHER], Identity(handle="hwnd:1")) is None


def test_identity_is_read_from_the_configuration() -> None:
    config = Config.defaults()
    config.set("capture.target_process", "game.exe")
    config.set("capture.target_title_regex", "arena")
    config.set("capture.target_class", "GameClass")
    config.set("capture.target_hwnd", 4242)
    identity = Identity.from_config(config)
    assert identity == IdentityClass(
        process="game.exe",
        title_regex="arena",
        window_class="GameClass",
        handle="hwnd:4242",
    )
    assert "handle hwnd:4242 (cache)" in identity.describe()


def test_attach_explains_an_empty_identity() -> None:
    with pytest.raises(TargetNotAttached) as error:
        attach(Config.defaults(), [GAME])
    assert "--list-windows" in str(error.value)


def test_attach_explains_a_window_that_is_gone() -> None:
    config = Config.defaults()
    config.set("capture.target_process", "missing.exe")
    with pytest.raises(TargetNotAttached) as error:
        attach(config, [GAME, OTHER])
    assert "missing.exe" in str(error.value)
    assert "--list-windows" in str(error.value)


def test_attach_returns_the_matching_window() -> None:
    config = Config.defaults()
    config.set("capture.target_process", "crimsonvale")
    assert attach(config, [GAME, OTHER]) is GAME


def test_identity_from_target_keeps_process_class_and_handle() -> None:
    identity = Identity.from_target(GAME)
    assert identity.process == "CrimsonVale.exe"
    assert identity.window_class == "CrimsonWindow"
    assert identity.handle == "hwnd:4242"
    assert identity.title_regex == ""


def test_clear_target_forgets_every_stored_field() -> None:
    config = Config.defaults()
    config.set("capture.target_process", "game.exe")
    config.set("capture.target_class", "GameClass")
    config.set("capture.target_title_regex", "arena")
    config.set("capture.target_hwnd", 4242)
    config.set("capture.target_handle", "hwnd:4242")
    clear_target(config)
    assert Identity.from_config(config).empty is True
    assert config.get("capture.target_process") == ""
    assert config.get("capture.target_class") == ""
    assert config.get("capture.target_title_regex") == ""
    assert config.get("capture.target_hwnd") == 0
    assert config.get("capture.target_handle") == ""
