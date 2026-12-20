"""What the coach learned: the facts, the prompt block and the correction rule.

These are the assertions the product stands on. A correction is not a note to be found
by similarity, it is a fact the prompt carries and the advice is checked against, and it
survives a session restart inside the same game while never leaking into another one.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from coachhud.capture import FakeGrabber
from coachhud.cli import EXIT_GATE_FAILED, EXIT_OK, EXIT_PENDING, main
from coachhud.config import Config, load
from coachhud.memory import (
    FactError,
    FactStore,
    correction_prompts_enabled,
    learning_enabled,
    ownership_of,
)
from coachhud.memory.facts import OWNERSHIP_KEY, SCOPE_GAME, SCOPE_SESSION
from coachhud.pipeline import MODE_COACH, Pipeline
from coachhud.pipeline.prompt import learning_rules_present
from coachhud.prompts import default_prompt_text
from coachhud.providers import Completion, Usage
from coachhud.triggers.controller import COACH_QUESTION

SECRET = "sk-" + "q" * 24
#: Built at runtime: a literal private address in the tree fails the public-content gate.
PRIVATE_IP = "192.168." + "1.20"


class ScriptedProvider:
    """A vision-capable provider that answers with a fixed text."""

    id = "scripted"
    model = "scripted-1"
    text_only = False

    def __init__(self, text: str = "Turn left at the arch, the marker is behind you.") -> None:
        self.text = text
        self.calls: list[dict[str, object]] = []

    def describe(self) -> dict[str, str]:
        return {"id": self.id, "model": self.model}

    def complete(self, messages, images=None, tools=None, params=None):
        self.calls.append(
            {"messages": [dict(message) for message in messages], "images": list(images or [])}
        )
        return Completion(text=self.text, usage=Usage(10, 5), latency_ms=1, model="scripted-1")


def make_config(tmp_path: Path, *, game: str = "Path of Exile 2") -> Config:
    config = Config.defaults()
    config.set("capture.backend", "fake")
    config.set("pipeline.history_turns", 0)
    config.set("pipeline.log_requests", False)
    config.set("coach.learning.db_path", str(tmp_path / "learning.db"))
    config.set("profiles.default.game", game)
    config.require_valid()
    return config


def make_pipeline(config: Config, provider: ScriptedProvider) -> Pipeline:
    return Pipeline(config, provider=provider, grabber=FakeGrabber(320, 180))


def coach_tick(pipeline: Pipeline, provider: ScriptedProvider):
    """Run one coaching tick the way the loop does: the same pipeline, mode coach."""
    return pipeline.ask(
        COACH_QUESTION,
        deliver=False,
        mode=MODE_COACH,
        observation="frame: 1280x720, 12% changed; four small creatures around the player",
        recent="8s ago: 12% of the screen changed",
        advice_history="",
    )


def prompt_of(provider: ScriptedProvider, outcome) -> str:
    """Return the system prompt the model really received."""
    if provider.calls:
        return str(provider.calls[-1]["messages"][0]["content"])  # type: ignore[index]
    return outcome.prompt


# -- the fact itself ---------------------------------------------------------


def test_the_default_prompt_states_the_learning_rules_and_carries_the_block() -> None:
    default = default_prompt_text()
    assert learning_rules_present(default)
    assert "{{learned}}" in default
    # The three rules the contract names, verbatim enough to be found by a test.
    assert "learned facts are authoritative" in default.lower()
    assert "`unknown` ownership is not `enemy`" in default
    assert "repeating a mistake" in default.lower()


def test_a_fact_carries_its_scope_its_source_and_its_age(tmp_path) -> None:
    store = FactStore(make_config(tmp_path))
    fact = store.correct_ownership("minions", "mine", evidence="the player said so")
    store.close()

    assert fact is not None
    assert fact.key == f"{OWNERSHIP_KEY}:minions"
    assert fact.scope == SCOPE_GAME
    assert fact.source == "user-corrected"
    line = fact.line(fact.updated_at)
    assert "game, user-corrected, just now" in line
    assert "= mine" in line
    assert "the player said so" in line


def test_ownership_labels_are_closed_and_unknown_is_a_value(tmp_path) -> None:
    assert ownership_of("MINE") == "mine"
    assert ownership_of("unknown") == "unknown"
    with pytest.raises(FactError):
        ownership_of("friendly-ish")
    store = FactStore(make_config(tmp_path))
    assert store.correct_ownership("altar", "unknown") is not None
    rendered = store.render()
    store.close()
    assert f"{OWNERSHIP_KEY}:altar = unknown" in rendered
    assert "enemy" not in rendered


# -- the correction reaches the prompt and the advice is checked against it ---


def test_a_correction_rides_in_the_prompt_of_a_coaching_tick(tmp_path) -> None:
    config = make_config(tmp_path)
    facts = FactStore(config)
    facts.correct_ownership("minions", "mine", evidence="those four minions are mine")
    provider = ScriptedProvider()
    pipeline = make_pipeline(config, provider)

    outcome = coach_tick(pipeline, provider)

    prompt = prompt_of(provider, outcome)
    assert f"{OWNERSHIP_KEY}:minions = mine" in prompt
    assert "user-corrected" in prompt
    assert any("learning: 1 learned fact(s) for Path of Exile 2" in note for note in outcome.notes)
    assert outcome.learned and "minions" in outcome.learned[0]
    facts.close()


def test_an_advice_that_contradicts_the_fact_is_suppressed(tmp_path) -> None:
    """The minion case: the coach must not call the player's own minions enemies.

    With correction prompts on (the default) the first contradiction drops the model's
    sentence and emits the app's own question once; a rephrased contradiction on the next
    tick stays quiet, is suppressed, and the rendered prompt says the fact was asked about.
    """
    config = make_config(tmp_path)
    facts = FactStore(config)
    facts.correct_ownership("minions", "mine")
    facts.close()
    provider = ScriptedProvider("Kill those minions: they are enemies, focus them first.")
    pipeline = make_pipeline(config, provider)

    first = coach_tick(pipeline, provider)

    assert first.silent is False
    assert first.suppressed is False
    assert "Kill those minions" not in first.text
    assert "minions = mine" in first.text
    assert "Learned panel" in first.text
    assert any("asked the player once" in note for note in first.notes)
    assert any(
        "contradicted a learned fact (entity.ownership:minions = mine)" in note
        for note in first.notes
    )
    marker = "(already asked the player about this contradiction; do not ask again)"
    assert marker not in prompt_of(provider, first)

    provider.text = "Take down those enemies, the minions are hostile."
    second = coach_tick(pipeline, provider)

    assert second.suppressed is True
    assert second.silent is False
    assert second.memory.state == "off"
    assert "minions = mine" not in second.text
    assert any(
        "suppressed — it contradicted a learned fact (entity.ownership:minions = mine)" in note
        for note in second.notes
    )
    assert marker in prompt_of(provider, second)
    asked_fact = pipeline.facts.lookup(f"{OWNERSHIP_KEY}:minions")
    assert asked_fact is not None
    assert pipeline.facts.contradiction_asked(asked_fact) is True


def test_advice_about_another_subject_is_not_suppressed(tmp_path) -> None:
    config = make_config(tmp_path)
    facts = FactStore(config)
    facts.correct_ownership("minions", "mine")
    provider = ScriptedProvider("Open the door on the left, then take the stairs down.")
    pipeline = make_pipeline(config, provider)
    outcome = coach_tick(pipeline, provider)
    assert outcome.suppressed is False
    assert not any("contradicted" in note for note in outcome.notes)
    facts.close()


def test_a_rejected_advice_is_suppressed_after_the_fingerprint_ttl(tmp_path) -> None:
    """The player said this advice is wrong: it is not repeated, however old the rejection."""
    config = make_config(tmp_path)
    facts = FactStore(config)
    advice = "Push the lane first, then recall to the fountain."
    facts.learn(facts.rejection_key(advice), advice[:120], scope=SCOPE_GAME, weight=1.5)
    facts.close()

    # A brand new session in the same game: the dedupe fingerprint is long gone.
    provider = ScriptedProvider(advice)
    pipeline = make_pipeline(config, provider)
    outcome = coach_tick(pipeline, provider)

    assert outcome.suppressed is True
    assert any("marked this advice wrong" in note for note in outcome.notes)
    assert any(outcome.notes)
    assert outcome.memory.state == "off"


def test_advice_that_was_not_rejected_is_still_delivered(tmp_path) -> None:
    config = make_config(tmp_path)
    facts = FactStore(config)
    facts.learn(
        facts.rejection_key("Push the lane first, then recall."),
        "Push the lane first, then recall.",
        scope=SCOPE_GAME,
    )
    facts.close()
    provider = ScriptedProvider("Hold the high ground and wait for the second wave.")
    pipeline = make_pipeline(config, provider)
    outcome = coach_tick(pipeline, provider)
    assert outcome.suppressed is False
    assert not any("marked this advice wrong" in note for note in outcome.notes)


def test_the_rejection_key_is_the_advisory_id_the_ui_prints(tmp_path) -> None:
    """One advisory, one name: the row's ``#<id>`` and the learned fact's key agree."""
    from coachhud.triggers.policy import fingerprint

    facts = FactStore(make_config(tmp_path))
    advice = "Kill the four minions around you, then take the left arch."
    assert facts.rejection_key(advice) == f"advice.rejected:{fingerprint(advice)}"
    facts.close()


def test_a_rejection_written_before_the_advisory_id_is_still_honoured(tmp_path) -> None:
    """The 1.24.x build keyed the fact by a content hash: the upgrade must not lose it."""
    config = make_config(tmp_path)
    advice = "Push the lane first, then recall to the fountain."
    writer = FactStore(config)
    writer.learn(writer.legacy_rejection_key(advice), advice[:120], scope=SCOPE_GAME)
    writer.close()

    provider = ScriptedProvider(advice)
    pipeline = make_pipeline(config, provider)
    outcome = coach_tick(pipeline, provider)
    assert outcome.suppressed is True
    assert any("marked this advice wrong" in note for note in outcome.notes)


def test_a_rejection_does_not_take_a_prompt_slot(tmp_path) -> None:
    """The block carries knowledge, not the list of sentences the player refused."""
    config = make_config(tmp_path)
    facts = FactStore(config)
    facts.correct_ownership("minions", "mine")
    for index in range(5):
        advice = f"Advice number {index}: push the lane."
        facts.learn(facts.rejection_key(advice), advice[:120], scope=SCOPE_GAME, weight=1.5)
    facts.close()

    reopened = FactStore(config)
    keys = [fact.key for fact in reopened.prompt_facts()]
    assert keys == [f"{OWNERSHIP_KEY}:minions"]
    assert reopened.rejected("Advice number 3: push the lane.") is not None
    reopened.close()


def test_learning_off_rejects_nothing(tmp_path) -> None:
    """A disabled learning store is not a silent mute: the advice is still delivered."""
    config = make_config(tmp_path)
    facts = FactStore(config)
    advice = "Push the lane first, then recall to the fountain."
    facts.learn(facts.rejection_key(advice), advice[:120], scope=SCOPE_GAME)
    facts.close()
    config.set("coach.learning.enabled", False)
    config.require_valid()
    provider = ScriptedProvider(advice)
    pipeline = make_pipeline(config, provider)
    outcome = coach_tick(pipeline, provider)
    assert outcome.suppressed is False


def test_the_correction_prompt_switch_defaults_on_and_asks_once(tmp_path) -> None:
    """A contradiction is stated once and asked about, as the default prompt says."""
    config = make_config(tmp_path)
    assert correction_prompts_enabled(config) is True
    facts = FactStore(config)
    facts.correct_ownership("minions", "mine")
    facts.close()
    provider = ScriptedProvider("Hold the gate while the wave passes.")
    pipeline = make_pipeline(config, provider)

    outcome = coach_tick(pipeline, provider)

    prompt = prompt_of(provider, outcome)
    assert "ask once" in prompt
    assert "Correction prompts are off" not in prompt


def test_the_correction_prompt_switch_off_keeps_the_fact_and_never_asks(tmp_path) -> None:
    """With coach.learning.correction_prompts off the fact still wins and no question rides."""
    config = make_config(tmp_path)
    facts = FactStore(config)
    facts.correct_ownership("minions", "mine")
    facts.close()
    config.set("coach.learning.correction_prompts", False)
    config.require_valid()
    assert correction_prompts_enabled(config) is False
    provider = ScriptedProvider("Kill those minions: they are enemies, focus them first.")
    pipeline = make_pipeline(config, provider)

    outcome = coach_tick(pipeline, provider)

    prompt = prompt_of(provider, outcome)
    assert "ask once" not in prompt
    assert "Correction prompts are off" in prompt
    assert f"{OWNERSHIP_KEY}:minions = mine" in prompt
    assert outcome.suppressed is True
    assert "Learned panel" not in outcome.text
    assert any(
        "contradicted a learned fact (entity.ownership:minions = mine)" in note
        for note in outcome.notes
    )
    stored = pipeline.facts.lookup(f"{OWNERSHIP_KEY}:minions")
    assert stored is not None
    assert pipeline.facts.contradiction_asked(stored) is False


def test_a_user_correction_updates_the_fact_and_clears_the_ask_once_marker(tmp_path) -> None:
    """A correction or confirmation settles the question and allows one fresh ask later."""
    config = make_config(tmp_path)
    facts = FactStore(config)
    fact = facts.correct_ownership("minions", "mine")
    assert fact is not None
    assert facts.mark_contradiction_asked(fact) is True
    assert facts.contradiction_asked(fact) is True
    assert "already asked the player about this contradiction" in facts.render()

    corrected = facts.correct_ownership("minions", "enemy", evidence="they turned hostile")
    assert corrected is not None
    assert corrected.value == "enemy"
    assert facts.contradiction_asked(corrected) is False
    assert facts.contradictions("Kill those minions") == []

    # Confirming the same value is also a settled answer, so the marker is cleared.
    mine = facts.correct_ownership("minions", "mine", evidence="yes, they are mine")
    assert mine is not None
    assert facts.mark_contradiction_asked(mine) is True
    confirmed = facts.correct_ownership("minions", "mine")
    assert confirmed is not None
    assert facts.contradiction_asked(confirmed) is False

    # Forgetting clears the marker with the fact; re-learning starts unasked.
    assert facts.mark_contradiction_asked(confirmed) is True
    assert facts.forget(confirmed.id) == 1
    relearned = facts.correct_ownership("minions", "mine")
    assert relearned is not None
    assert facts.contradiction_asked(relearned) is False
    facts.close()


def test_the_ask_once_marker_is_session_state_and_renders_the_prompt_marker(tmp_path) -> None:
    config = make_config(tmp_path)
    facts = FactStore(config)
    fact = facts.correct_ownership("minions", "mine")
    assert fact is not None
    assert "already asked" not in facts.render()
    facts.mark_contradiction_asked(fact)
    assert "already asked the player about this contradiction; do not ask again" in facts.render()
    facts.close()

    # A new sitting starts clean: the durable fact stays, the question has not been asked yet.
    reopened = FactStore(config)
    loaded = reopened.lookup(f"{OWNERSHIP_KEY}:minions")
    assert loaded is not None
    assert reopened.contradiction_asked(loaded) is False
    reopened.close()


def test_confirming_the_fact_asks_again_once_on_the_next_contradiction(tmp_path) -> None:
    config = make_config(tmp_path)
    facts = FactStore(config)
    facts.correct_ownership("minions", "mine")
    facts.close()
    provider = ScriptedProvider("Kill those minions: they are enemies, focus them first.")
    pipeline = make_pipeline(config, provider)

    first = coach_tick(pipeline, provider)
    assert first.suppressed is False
    assert "minions = mine" in first.text

    # The player confirms the fact; the marker clears and another contradiction asks once.
    stored = pipeline.facts.lookup(f"{OWNERSHIP_KEY}:minions")
    assert stored is not None
    pipeline.facts.correct_ownership(stored.subject, stored.value, scope=stored.scope)
    provider.text = "Those minions are hostile — kill them now."
    confirmed = coach_tick(pipeline, provider)
    assert confirmed.suppressed is False
    assert "minions = mine" in confirmed.text
    assert any("asked the player once" in note for note in confirmed.notes)


def test_the_once_question_follows_the_answer_language(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("app.answer_language", "it")
    config.require_valid()
    facts = FactStore(config)
    facts.correct_ownership("minions", "mine")
    facts.close()
    provider = ScriptedProvider("Kill those minions: they are enemies, focus them first.")
    pipeline = make_pipeline(config, provider)

    outcome = coach_tick(pipeline, provider)

    assert outcome.suppressed is False
    assert "Ho imparato minions = mine" in outcome.text
    assert "Learned panel" not in outcome.text


def test_the_once_question_follows_the_profile_answer_language(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("app.answer_language", "en")
    config.set("profiles.default.answer_language", "it")
    config.require_valid()
    facts = FactStore(config)
    facts.correct_ownership("minions", "mine")
    facts.close()
    provider = ScriptedProvider("Kill those minions: they are enemies, focus them first.")
    pipeline = make_pipeline(config, provider)

    outcome = coach_tick(pipeline, provider)

    assert "Ho imparato minions = mine" in outcome.text


def test_correction_prompts_follow_learning_being_off(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("coach.learning.enabled", False)
    config.require_valid()
    assert correction_prompts_enabled(config) is False


def test_a_multi_word_subject_is_matched_against_prose(tmp_path) -> None:
    """A key is a slug, the advice is prose: "the four minions" is still found.

    The correction the product is built on names what the player sees, and what they see is
    never one word. Comparing the stored key with the advice text literally made every
    multi-word subject unfindable, so the coach kept arguing with a correction it held.
    """
    config = make_config(tmp_path)
    facts = FactStore(config)
    facts.correct_ownership("the four minions", "mine")
    facts.correct_ownership("swarm of wisps", "neutral")
    assert [fact.key for fact in facts.contradictions("Kill the four minions first.")] == [
        f"{OWNERSHIP_KEY}:the-four-minions"
    ]
    assert [fact.key for fact in facts.contradictions("attack the SWARM OF WISPS")] == [
        f"{OWNERSHIP_KEY}:swarm-of-wisps"
    ]
    assert facts.contradictions("Kill the four spiders first.") == []
    facts.close()


def test_a_neutral_fact_is_not_enemy_and_an_unknown_one_never_triggers_it(tmp_path) -> None:
    config = make_config(tmp_path)
    facts = FactStore(config)
    facts.learn(f"{OWNERSHIP_KEY}:statues", "neutral")
    facts.learn(f"{OWNERSHIP_KEY}:altar", "unknown")
    assert [fact.key for fact in facts.contradictions("kill the altar, it is an enemy")] == []
    assert [fact.key for fact in facts.contradictions("kill the statues")] == [
        f"{OWNERSHIP_KEY}:statues"
    ]
    facts.close()


# -- continuity, scope and forgetting ----------------------------------------


def test_the_correction_survives_a_restart_inside_the_same_game(tmp_path) -> None:
    config = make_config(tmp_path)
    first = FactStore(config)
    first.correct_ownership("minions", "mine")
    first.close()

    second = FactStore(config)
    assert second.lookup(f"{OWNERSHIP_KEY}:minions") is not None
    provider = ScriptedProvider("Hold the line at the gate.")
    pipeline = make_pipeline(config, provider)
    outcome = coach_tick(pipeline, provider)
    assert f"{OWNERSHIP_KEY}:minions = mine" in prompt_of(provider, outcome)
    second.close()


def test_a_fact_never_leaks_into_another_game(tmp_path) -> None:
    """The namespace is the profile id, so another game is another profile — not a label."""
    config = make_config(tmp_path)
    config.set("profiles.other.game", "Another Game")
    first = FactStore(config)
    first.correct_ownership("minions", "mine")
    assert first.game_key() == "default"
    first.close()

    config.activate_profile("other")
    other = FactStore(config)
    assert other.game_key() == "other"
    assert other.facts() == []
    assert other.render() == ""
    other.close()


def test_forget_removes_the_fact_from_the_next_prompt(tmp_path) -> None:
    config = make_config(tmp_path)
    facts = FactStore(config)
    facts.correct_ownership("minions", "mine")
    assert facts.forget(scope=SCOPE_GAME) == 1
    assert facts.learn(f"{OWNERSHIP_KEY}:minions", "mine") is not None
    facts.forget()
    assert facts.facts() == []
    facts.close()

    provider = ScriptedProvider("Camp the corner.")
    pipeline = make_pipeline(config, provider)
    outcome = coach_tick(pipeline, provider)
    assert f"{OWNERSHIP_KEY}:minions" not in prompt_of(provider, outcome)
    assert not any(note.startswith("learning:") for note in outcome.notes)


def test_learning_off_contributes_nothing(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("coach.learning.enabled", False)
    config.require_valid()
    assert learning_enabled(config) is False
    store = FactStore(config)
    assert store.learn("entity.ownership:minions", "mine") is None
    assert store.render() == ""
    store.close()

    provider = ScriptedProvider()
    pipeline = make_pipeline(config, provider)
    outcome = coach_tick(pipeline, provider)
    assert "entity.ownership:minions" not in prompt_of(provider, outcome)
    assert outcome.learned == ()
    assert not any(note.startswith("learning:") for note in outcome.notes)


def test_session_facts_stay_in_memory_unless_the_player_asks_to_persist(tmp_path) -> None:
    config = make_config(tmp_path)
    store = FactStore(config)
    store.observe("entity.tracked:blob-1", "same object since t0", evidence="tracked 4 frames")
    assert store.facts(scope=SCOPE_SESSION)
    store.close()
    assert FactStore(config).facts(scope=SCOPE_SESSION) == []

    config.set("coach.session_persist", True)
    config.require_valid()
    keeping = FactStore(config)
    keeping.observe("entity.tracked:blob-2", "same object since t0")
    keeping.close()
    assert [fact.key for fact in FactStore(config).facts(scope=SCOPE_SESSION)] == [
        "entity.tracked:blob-2"
    ]


def test_promoting_a_session_fact_keeps_it_for_the_game_and_never_globally(tmp_path) -> None:
    config = make_config(tmp_path)
    store = FactStore(config)
    session = store.learn(
        f"{OWNERSHIP_KEY}:the-four-minions",
        "mine",
        scope=SCOPE_SESSION,
        source="user-corrected",
        evidence="corrected this sitting",
    )
    assert session is not None
    promoted = store.promote(session.id)
    assert promoted is not None
    assert promoted.scope == SCOPE_GAME
    assert promoted.value == "mine"
    assert promoted.source == "user-corrected"
    assert store.facts(scope=SCOPE_SESSION) == []
    assert store.promote(promoted.id) is None, "a game fact is never promoted further"
    store.close()

    reopened = FactStore(config)
    assert [fact.key for fact in reopened.facts(scope=SCOPE_GAME)] == [
        f"{OWNERSHIP_KEY}:the-four-minions"
    ]
    reopened.close()


def test_the_game_cap_drops_the_weakest_facts_first(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("coach.learning.game_fact_cap", 3)
    config.require_valid()
    store = FactStore(config)
    store.learn("note:keep-1", "first", scope=SCOPE_GAME, weight=3.0)
    store.learn("note:keep-2", "second", scope=SCOPE_GAME, weight=2.0)
    store.learn("note:keep-3", "third", scope=SCOPE_GAME, weight=2.5)
    store.learn("note:drop-1", "weak", scope=SCOPE_GAME, weight=0.5)
    store.learn("note:drop-2", "weaker", scope=SCOPE_GAME, weight=0.1)
    keys = {fact.key for fact in store.facts(scope=SCOPE_GAME)}
    store.close()
    assert keys == {"note:keep-1", "note:keep-2", "note:keep-3"}


def test_the_prompt_block_is_bounded_and_strongest_first(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("coach.learning.prompt_facts", 2)
    config.require_valid()
    store = FactStore(config)
    store.learn("note:weak", "weak", scope=SCOPE_GAME, weight=0.2)
    store.learn("note:strong", "strong", scope=SCOPE_GAME, weight=5.0)
    store.learn("note:middle", "middle", scope=SCOPE_GAME, weight=1.0)
    rendered = store.render()
    store.close()
    assert rendered.splitlines()[0].startswith("- [game, user-corrected, just now] note:strong")
    assert "note:weak" not in rendered


def test_evidence_is_redacted_before_it_is_written(tmp_path) -> None:
    config = make_config(tmp_path)
    store = FactStore(config)
    store.correct_ownership(
        "minions",
        "mine",
        evidence=f"the player pasted {SECRET} from {PRIVATE_IP}",
    )
    exported = store.to_json()
    store.close()
    assert SECRET not in exported
    assert PRIVATE_IP not in exported
    assert "<private-ip>" in exported


def test_export_and_import_round_trip_the_facts(tmp_path) -> None:
    config = make_config(tmp_path)
    store = FactStore(config)
    store.correct_ownership("minions", "mine")
    payload = json.loads(store.to_json())
    store.forget()
    assert store.facts() == []
    imported, skipped = store.import_(payload)
    store.close()
    assert (imported, skipped) == (1, 0)
    assert FactStore(config).lookup(f"{OWNERSHIP_KEY}:minions").value == "mine"


# -- the CLI -----------------------------------------------------------------


def test_the_cli_lists_what_the_coach_learned(tmp_path, capsys) -> None:
    config = make_config(tmp_path)
    path = config.save(tmp_path / "config.toml")
    store = FactStore(load(path))
    store.correct_ownership("minions", "mine")
    store.close()

    assert main(["--config", str(path), "--learned"]) == EXIT_OK
    output = capsys.readouterr().out
    assert "entity.ownership:minions" in output
    assert "mine" in output
    assert "user-corrected" in output


def test_the_cli_reads_the_facts_of_the_profile_it_is_given(tmp_path, capsys) -> None:
    """``--game`` names a profile id: the namespace is the profile, not a label."""
    config = make_config(tmp_path)
    config.set("profiles.other.game", "Another Game")
    path = config.save(tmp_path / "config.toml")
    mine = FactStore(load(path))
    mine.correct_ownership("minions", "mine")
    mine.close()

    assert main(["--config", str(path), "--learned", "--game", "other"]) == EXIT_OK
    assert "nothing learned yet" in capsys.readouterr().out
    assert main(["--config", str(path), "--learned", "--game", "default"]) == EXIT_OK
    assert "entity.ownership:minions" in capsys.readouterr().out


def test_the_cli_refuses_a_game_that_is_not_a_profile(tmp_path, capsys) -> None:
    config = make_config(tmp_path)
    path = config.save(tmp_path / "config.toml")

    assert (
        main(["--config", str(path), "--learned", "--game", "Path of Exile 2"]) == EXIT_GATE_FAILED
    )
    assert "keyed by its profile id" in capsys.readouterr().err


def test_the_cli_reports_learning_off_as_a_skip(tmp_path, capsys) -> None:
    config = make_config(tmp_path)
    config.set("coach.learning.enabled", False)
    path = config.save(tmp_path / "config.toml")

    assert main(["--config", str(path), "--learned"]) == EXIT_PENDING
    assert "learning is disabled" in capsys.readouterr().err


def test_the_cli_says_nothing_was_learned_yet(tmp_path, capsys) -> None:
    config = make_config(tmp_path)
    path = config.save(tmp_path / "config.toml")
    assert main(["--config", str(path), "--learned"]) == EXIT_OK
    assert "nothing learned yet" in capsys.readouterr().out
