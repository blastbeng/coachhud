"""Profiles are a layer over the shared configuration, and the rules around them hold."""

from __future__ import annotations

import pytest

from coachhud.config.model import Config, load
from coachhud.profiles import (
    ROOT_PROFILE,
    ProfileError,
    check_name,
    create,
    ensure_root,
    find,
    remove,
    rename,
    set_context,
    set_game,
    summaries,
    switch,
)


def config() -> Config:
    return Config.defaults()


def test_the_factory_configuration_has_the_fallback_profile_alone() -> None:
    rows = summaries(config())

    assert [row.name for row in rows] == [ROOT_PROFILE]
    assert rows[0].active
    assert rows[0].context == "singleplayer"
    assert rows[0].label == ROOT_PROFILE  # no game name yet, so the key is what a user reads


def test_creating_a_profile_stores_it_with_the_context_the_player_chose() -> None:
    article = config()

    created = create(article, "arpg", game="Sample ARPG", context="online")

    assert created.name == "arpg"
    assert created.game == "Sample ARPG"
    assert created.online
    assert not created.active
    assert article.get("profiles.arpg.game") == "Sample ARPG"
    assert article.active_profile == ROOT_PROFILE


def test_a_name_that_is_not_a_key_is_refused_with_the_rule_in_the_message() -> None:
    with pytest.raises(ProfileError) as error:
        create(config(), "Sample ARPG")

    assert "lowercase letters, digits" in str(error.value)


@pytest.mark.parametrize("name", ["", "   "])
def test_an_empty_name_is_refused(name: str) -> None:
    with pytest.raises(ProfileError):
        check_name(name)


def test_two_profiles_cannot_share_a_name() -> None:
    article = config()
    create(article, "arpg")

    with pytest.raises(ProfileError) as error:
        create(article, "arpg")

    assert "already exists" in str(error.value)


def test_a_context_that_is_not_singleplayer_or_online_is_refused() -> None:
    with pytest.raises(ProfileError) as error:
        create(config(), "arpg", context="competitive")

    assert "singleplayer or online" in str(error.value)


def test_switching_makes_a_profile_active_and_leaves_the_others_alone() -> None:
    article = config()
    create(article, "arpg")

    switched = switch(article, "arpg")

    assert switched.active
    assert article.active_profile == "arpg"
    assert [row.name for row in summaries(article) if row.active] == ["arpg"]


def test_switching_to_a_profile_that_does_not_exist_lists_the_real_ones() -> None:
    article = config()
    create(article, "arpg")

    with pytest.raises(ProfileError) as error:
        switch(article, "shooter")

    assert "available: default, arpg" in str(error.value)


def test_renaming_moves_every_field_and_keeps_the_profile_active() -> None:
    article = config()
    create(article, "arpg", game="Sample ARPG", context="online")
    switch(article, "arpg")

    moved = rename(article, "arpg", "sample-arpg")

    assert moved.name == "sample-arpg"
    assert moved.game == "Sample ARPG"
    assert moved.online
    assert moved.active
    assert article.active_profile == "sample-arpg"
    assert "arpg" not in article.profiles()


def test_renaming_onto_a_taken_name_is_refused_instead_of_merging_two_games() -> None:
    article = config()
    create(article, "arpg")
    create(article, "mmo")

    with pytest.raises(ProfileError) as error:
        rename(article, "arpg", "mmo")

    assert "already exists" in str(error.value)


def test_the_fallback_profile_cannot_be_renamed_or_removed() -> None:
    article = config()

    with pytest.raises(ProfileError):
        rename(article, ROOT_PROFILE, "mine")
    with pytest.raises(ProfileError):
        remove(article, ROOT_PROFILE)
    assert ROOT_PROFILE in article.profiles()


def test_the_active_profile_cannot_be_removed_under_the_users_feet() -> None:
    article = config()
    create(article, "arpg")
    switch(article, "arpg")

    with pytest.raises(ProfileError) as error:
        remove(article, "arpg")

    assert "switch to another one before removing it" in str(error.value)
    assert "arpg" in article.profiles()


def test_removing_an_inactive_profile_really_removes_it() -> None:
    article = config()
    create(article, "arpg")

    remove(article, "arpg")

    assert [row.name for row in summaries(article)] == [ROOT_PROFILE]


def test_the_context_is_written_through_the_schema_and_can_be_flipped_back() -> None:
    article = config()
    create(article, "arpg")

    assert set_context(article, "arpg", "online").online
    assert article.get("profiles.arpg.context") == "online"
    assert not set_context(article, "arpg", "singleplayer").online


def test_the_game_name_is_trimmed_before_it_is_stored() -> None:
    article = config()
    create(article, "arpg")

    renamed = set_game(article, "arpg", "  Sample ARPG  ")

    assert renamed.game == "Sample ARPG"


def test_a_configuration_without_the_fallback_gets_one_back() -> None:
    article = Config.defaults()
    article.data["profiles"] = {}

    ensure_root(article)

    assert ROOT_PROFILE in article.profiles()
    assert find(article, ROOT_PROFILE).game == ""


def test_a_profile_round_trips_through_the_file_and_stays_active(tmp_path) -> None:
    path = tmp_path / "config.toml"
    article = config()
    create(article, "arpg", game="Sample ARPG", context="online")
    switch(article, "arpg")

    article.save(path)
    loaded = load(path)

    assert loaded.active_profile == "arpg"
    assert find(loaded, "arpg").online
    assert find(loaded, "arpg").game == "Sample ARPG"
