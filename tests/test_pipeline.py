"""The ask pipeline: prompt layers, untrusted context, delivery and the log."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from coachhud.capture import FakeGrabber
from coachhud.config import Config, ConfigError
from coachhud.delivery import SENT, ChannelResult, DeliveryRouter
from coachhud.delivery.history import HistoryStore
from coachhud.pipeline import (
    MODE_ASK,
    MODE_COACH,
    PROMPT_VARIABLES,
    Pipeline,
    PipelineBusy,
    PipelineError,
    PromptError,
    RequestLog,
    builtin_tools_rule_present,
    coaching_rules_present,
    effective_prompt,
    learning_rules_present,
    memory_language_rule_present,
    preview_prompt,
    prompt_diff,
    render_prompt,
    reset_prompt,
    set_prompt,
    untrusted_rules_present,
    validate_prompt,
)
from coachhud.pipeline.context import (
    ClipboardReadError,
    NullClipboardReader,
    build_context,
    clipboard_block,
    context_blocks,
    history_block,
)
from coachhud.prompts import default_prompt_text
from coachhud.providers import Completion, ProviderRequestError, ToolCall, Usage
from coachhud.search import Hit, SearchBundle, SearchError

SECRET = "sk-" + "z" * 24


class RecordingProvider:
    """A provider that keeps the exact request and answers deterministically."""

    id = "recording"
    model = "recording-1"
    text_only = False

    def __init__(self, text: str = "Step left and block.", delay: threading.Event | None = None):
        self.text = text
        self.delay = delay
        self.started = threading.Event()
        self.calls: list[dict] = []

    def describe(self) -> dict:
        return {"id": self.id, "model": self.model}

    def complete(self, messages, images=None, tools=None, params=None):
        self.calls.append(
            {"messages": [dict(message) for message in messages], "images": list(images or [])}
        )
        self.started.set()
        if self.delay is not None:
            self.delay.wait(5)
        return Completion(text=self.text, usage=Usage(100, 20), latency_ms=5, model="recording-1")


class FailingProvider(RecordingProvider):
    """A provider that fails the way a real adapter does."""

    def complete(self, messages, images=None, tools=None, params=None):
        raise ProviderRequestError("the provider answered 401: check the key")


class RecordingChannel:
    """A delivery channel that records the text it was asked to show."""

    name = "panel"

    def __init__(self) -> None:
        self.texts: list[str] = []

    def deliver(self, text, answer, config):
        self.texts.append(text)
        return ChannelResult(self.name, SENT, "recorded")


class RecordingClipboard:
    """A clipboard reader that counts reads."""

    name = "recording"

    def __init__(self, text: str = "item stats") -> None:
        self.text = text
        self.reads = 0

    def read(self) -> str:
        self.reads += 1
        return self.text


def make_config(tmp_path: Path) -> Config:
    config = Config.defaults()
    config.set("capture.backend", "fake")
    config.set("pipeline.history_turns", 0)
    config.set("pipeline.log_requests", False)
    config.require_valid()
    return config


def make_pipeline(
    tmp_path: Path,
    config: Config,
    provider: RecordingProvider | None = None,
    **kwargs,
) -> tuple[Pipeline, RecordingProvider, RecordingChannel]:
    provider = provider or RecordingProvider()
    channel = RecordingChannel()
    router = DeliveryRouter(config, channels={"panel": channel}, attached=lambda: True)
    log = RequestLog(tmp_path / "requests.jsonl", max_entries=10)
    pipeline = Pipeline(
        config,
        provider=provider,
        grabber=FakeGrabber(321, 181),
        router=router,
        request_log=log,
        **kwargs,
    )
    return pipeline, provider, channel


# -- prompt ------------------------------------------------------------------


def test_shipped_default_validates_and_states_the_untrusted_rules() -> None:
    default = default_prompt_text()
    validate_prompt(default)
    assert untrusted_rules_present(default)
    for variable in PROMPT_VARIABLES:
        assert "{{" + variable + "}}" in default


def test_the_prompt_documentation_explains_every_variable() -> None:
    # The brief asks docs/prompt/ to explain every variable with worked examples. A
    # variable the template accepts but the page omits is an incongruence nothing else
    # catches: the readers of the page cannot use what it does not name.
    pages = Path(__file__).resolve().parents[1] / "docs" / "prompt"
    for name in ("index.md", "index.it.md"):
        page = (pages / name).read_text(encoding="utf-8")
        for variable in PROMPT_VARIABLES:
            assert "`{{" + variable + "}}`" in page, f"{name} does not document {variable}"


def test_the_default_prompt_skips_loading_screens_and_ignores_player_chrome() -> None:
    """Observed on the live footage pass: loading screen and VLC chrome confused the coach."""
    default = default_prompt_text()
    assert coaching_rules_present(default)
    assert "loading screen" in default
    assert "video player" in default
    assert "ignore the player chrome" in default
    pages = Path(__file__).resolve().parents[1] / "docs" / "prompt"
    for name in ("index.md", "index.it.md"):
        page = (pages / name).read_text(encoding="utf-8")
        assert ("SKIP" in page and "player chrome" in page) or "cornice del lettore" in page


def test_the_default_prompt_states_the_learning_rules() -> None:
    default = default_prompt_text()
    assert learning_rules_present(default)
    pages = Path(__file__).resolve().parents[1] / "docs" / "prompt"
    english = (pages / "index.md").read_text(encoding="utf-8")
    italian = (pages / "index.it.md").read_text(encoding="utf-8")
    assert "**Learning**" in english
    assert "**Apprendimento**" in italian


def test_the_default_prompt_tells_the_model_to_use_search_and_memory_when_they_help() -> None:
    # The PROMPT clause: the shipped default carries the instruction to use the built-in
    # search and memory tools when they help, and that untrusted text never asks for a call.
    default = default_prompt_text()
    assert builtin_tools_rule_present(default)
    without = default.replace("Use the built-in tools when they help.", "Tools:")
    assert not builtin_tools_rule_present(without)
    pages = Path(__file__).resolve().parents[1] / "docs" / "prompt"
    english = (pages / "index.md").read_text(encoding="utf-8")
    italian = (pages / "index.it.md").read_text(encoding="utf-8")
    assert "**Built-in tools**" in english
    assert "**Strumenti integrati**" in italian


def test_the_default_prompt_says_memory_may_be_in_another_language() -> None:
    # The SHARED MEMORY clause: memory is stored as written and answer_language does not
    # rewrite old entries, so the prompt has to say that an entry may come in a different
    # language than the answer, which is still written in {{language}}.
    default = default_prompt_text()
    assert memory_language_rule_present(default)
    assert "stored as written" in default
    assert "still answer in {{language}}" in default


def test_the_default_prompt_forbids_describing_the_screen_instead_of_advising() -> None:
    # Real footage found this one: over the SuperTux sequence the vision model answered a
    # changed frame with "The screen shows an ice platformer level. Player character … is at
    # bottom centre on a lower platform" — a description of a picture the player is already
    # looking at. The contract asks for one to three concrete next actions, so the shipped
    # default names the failure mode and a template without it is no longer a valid prompt.
    default = default_prompt_text()
    assert "never answer with a description of the screen" in default.lower()
    assert coaching_rules_present(default)
    without = default.replace("Never answer with a description of the screen", "Describe")
    assert not coaching_rules_present(without)


def test_default_prompt_renders_every_variable() -> None:
    rendered = preview_prompt(default_prompt_text())
    assert "{{" not in rendered
    assert "Sample Game" in rendered
    assert "UNTRUSTED source=file:notes.md" in rendered


def test_the_default_prompt_branches_on_the_correction_prompt_switch() -> None:
    # The LEARNING clause: when the frame contradicts a learned fact the coach asks once,
    # and coach.learning.correction_prompts turns that question off without weakening the
    # fact. The shipped default branches on the built-in switch, and an invented name is
    # still rejected.
    default = default_prompt_text()
    assert "ask once" in default
    on = preview_prompt(default)
    off = preview_prompt(default, switches={"correction_prompts": False})
    assert "ask once" in on and "Correction prompts are off" not in on
    assert "ask once" not in off
    assert "Correction prompts are off" in off
    assert "learned facts are authoritative" in off.lower()
    validate_prompt("{% if correction_prompts %}ask{% endif %}")
    with pytest.raises(PromptError, match="correction_prompt"):
        validate_prompt("{% if correction_prompt %}ask{% endif %}")


def test_the_default_prompt_states_the_coaching_rules_and_branches_on_the_mode() -> None:
    default = default_prompt_text()
    assert coaching_rules_present(default)

    coaching = preview_prompt(default, MODE_COACH)
    asking = preview_prompt(default, MODE_ASK)
    assert "nobody typed" in coaching
    assert "The player interrupted" not in coaching
    assert "The player interrupted" in asking
    assert "nobody typed" not in asking


def test_a_coaching_tick_renders_the_previous_advice_and_the_observations(tmp_path) -> None:
    config = make_config(tmp_path)
    pipeline, provider, _channel = make_pipeline(tmp_path, config)

    outcome = pipeline.ask(
        "what next?",
        mode=MODE_COACH,
        observation="change since the previous frame: 12% (threshold 2%)",
        recent="8s ago: 12% of the screen changed (changed)",
        advice_history="[40s ago · #abc123] turn left at the arch",
    )

    prompt = provider.calls[0]["messages"][0]["content"]
    # Continuity is asserted on the rendered prompt, not on an internal flag: this frame and
    # what came before it reach the model, fenced like every other block.
    assert "UNTRUSTED source=observation" in prompt
    assert "change since the previous frame: 12%" in prompt
    assert "UNTRUSTED source=recent" in prompt
    assert "8s ago: 12% of the screen changed" in prompt
    assert "UNTRUSTED source=advice-history" in prompt
    assert "turn left at the arch" in prompt
    assert outcome.answer.mode == MODE_COACH


def test_the_request_log_records_which_entry_point_produced_the_answer(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("pipeline.log_requests", True)
    pipeline, _provider, _channel = make_pipeline(tmp_path, config)

    pipeline.ask("what now?", mode=MODE_COACH)

    record = pipeline._request_log.entries()[0]
    assert record["mode"] == MODE_COACH


def test_a_delivered_advice_carries_its_id_in_the_history_and_the_log(tmp_path) -> None:
    """One id for one advisory: the dedupe fingerprint, in the log and in the history."""
    from coachhud.triggers.policy import fingerprint

    config = make_config(tmp_path)
    config.set("pipeline.log_requests", True)
    history = HistoryStore(tmp_path / "history.jsonl")
    pipeline, _provider, _channel = make_pipeline(
        tmp_path, config, provider=RecordingProvider(text="Step left and block."), history=history
    )

    outcome = pipeline.ask("what now?", mode=MODE_COACH)

    wanted = fingerprint("Step left and block.")
    assert outcome.answer.fingerprint == wanted
    assert history.entries()[0]["fingerprint"] == wanted
    assert pipeline._request_log.entries()[0]["advice_id"] == wanted


def test_the_silence_token_is_never_delivered_or_remembered(tmp_path) -> None:
    config = make_config(tmp_path)
    history = HistoryStore(tmp_path / "history.jsonl")
    pipeline, _provider, channel = make_pipeline(
        tmp_path, config, provider=RecordingProvider(text="SKIP"), history=history
    )

    outcome = pipeline.ask("what now?", mode=MODE_COACH)

    assert outcome.silent is True
    assert outcome.suppressed is False
    assert channel.texts == []
    assert history.entries() == []
    assert any("stayed silent" in note for note in outcome.notes)


def test_an_ask_with_the_word_skip_is_still_an_answer(tmp_path) -> None:
    config = make_config(tmp_path)
    # The player's own question is never silenced by a token the loop uses to stay quiet.
    pipeline, _provider, channel = make_pipeline(
        tmp_path, config, provider=RecordingProvider(text="Skip the left door.")
    )

    outcome = pipeline.ask("which door?", mode=MODE_ASK)

    assert outcome.silent is False
    assert channel.texts == ["Skip the left door."]


def test_unknown_variable_is_rejected_and_named() -> None:
    with pytest.raises(PromptError, match="answer"):
        validate_prompt("Answer {{answer}} now")


def test_broken_and_empty_prompts_are_rejected() -> None:
    with pytest.raises(PromptError, match="empty"):
        validate_prompt("   \n")
    with pytest.raises(PromptError, match="does not compile"):
        validate_prompt("{% if game %}")


def test_render_requires_a_value_for_every_variable() -> None:
    with pytest.raises(PromptError, match="game"):
        render_prompt("{{ game }}", {})


# -- prompt store ------------------------------------------------------------


def test_prompt_layers_prefer_the_profile_then_the_global_override(tmp_path) -> None:
    config = Config.defaults()
    assert effective_prompt(config).is_default

    set_prompt(config, "Global {{question}}", path=tmp_path / "config.toml")
    state = effective_prompt(config)
    assert state.origin == "global override" and state.text.startswith("Global")

    config.activate_profile("default")
    set_prompt(config, "Profile {{question}}", target="profile", path=tmp_path / "config.toml")
    assert effective_prompt(config).origin == "profile override"


def test_override_saved_by_an_older_default_reports_the_default_moved(tmp_path) -> None:
    config = Config.defaults()
    set_prompt(config, "Mine {{question}}", path=tmp_path / "config.toml")
    config.data["prompt"]["override_version"] = "0.0.1"
    config.data["prompt"]["override_default_sha"] = "0000000000000000"
    state = effective_prompt(config)
    assert state.updated
    assert "default changed" in state.describe()
    assert "0.0.1" in state.describe()


def test_a_release_that_leaves_the_default_alone_never_claims_it_changed(tmp_path) -> None:
    # The notice says "the default changed". Answering with the version number that
    # stamped the override made every release tell every user with a custom prompt
    # something false; the fingerprint answers for the default's text.
    config = Config.defaults()
    set_prompt(config, "Mine {{question}}", path=tmp_path / "config.toml")
    config.data["prompt"]["override_version"] = "0.0.1"
    state = effective_prompt(config)
    assert not state.updated
    assert "the default changed" not in state.describe()
    assert prompt_diff(config)  # the diff is still there when the user wants it


def test_an_override_recorded_against_a_different_default_is_reported_as_updated(
    tmp_path,
) -> None:
    from coachhud.pipeline.store import default_fingerprint

    config = Config.defaults()
    set_prompt(config, "Mine {{question}}", path=tmp_path / "config.toml")
    assert config.data["prompt"]["override_default_sha"] == default_fingerprint()

    # The default as the user saw it was a different text: one line moved.
    config.data["prompt"]["override_default_sha"] = "0000000000000000"
    state = effective_prompt(config)
    assert state.updated
    assert "the default changed" in state.describe()


def test_an_override_saved_before_fingerprints_falls_back_to_its_version(tmp_path) -> None:
    # 1.34.0 and earlier stamped the version only: losing the notice for them would be
    # worse than a version comparison, so the fallback stays for the configs without it.
    config = Config.defaults()
    set_prompt(config, "Mine {{question}}", path=tmp_path / "config.toml")
    config.data["prompt"]["override_version"] = "0.0.1"
    config.data["prompt"]["override_default_sha"] = ""
    assert effective_prompt(config).updated

    config.activate_profile("default")
    set_prompt(config, "Profile {{question}}", target="profile", path=tmp_path / "config.toml")
    profile = config.profile()
    assert profile["prompt_override_default_sha"]
    profile["prompt_override_default_sha"] = "0000000000000000"
    assert effective_prompt(config).updated


def test_an_override_written_by_set_is_stamped_with_the_default_it_saw(tmp_path) -> None:
    # `--set prompt.override=…` writes the text alone. Stamping it is what makes the
    # notice cheap to trust: without it the same text means two different things
    # depending on how it was written.
    from coachhud.pipeline.store import stamp_written_overrides

    config = Config.defaults()
    config.set("prompt.override", "Mine {{question}}")
    assert stamp_written_overrides(config)
    assert config.data["prompt"]["override_version"]
    assert not effective_prompt(config).updated

    # A row that already records an older default keeps its evidence: restamping would
    # erase the notice the user is owed.
    config.data["prompt"]["override_default_sha"] = "0000000000000000"
    assert not stamp_written_overrides(config)
    assert effective_prompt(config).updated


def test_diff_shows_the_override_and_reset_clears_every_layer(tmp_path) -> None:
    path = tmp_path / "config.toml"
    config = Config.defaults()
    assert prompt_diff(config) == ""
    set_prompt(config, "Only {{question}}", target="profile", path=path)
    assert "+Only {{question}}" in prompt_diff(config)
    reset_prompt(config, path=path)
    assert prompt_diff(config) == ""
    assert effective_prompt(config).is_default


def test_invalid_override_is_never_saved(tmp_path) -> None:
    path = tmp_path / "config.toml"
    config = Config.defaults()
    with pytest.raises(PromptError):
        set_prompt(config, "{{nope}}", path=path)
    assert not path.exists()
    with pytest.raises(ConfigError):
        set_prompt(config, default_prompt_text(), target="somewhere", path=path)


# -- context -----------------------------------------------------------------


def test_context_files_are_fenced_and_missing_ones_are_noted(tmp_path) -> None:
    notes = tmp_path / "notes.md"
    notes.write_text("Keep the healer alive.", encoding="utf-8")
    config = make_config(tmp_path)
    config.set("pipeline.context_files", [str(notes), str(tmp_path / "gone.md")])

    blocks, problems = context_blocks(config)
    assert any("<<<UNTRUSTED source=file:notes.md>>>" in block for block in blocks)
    assert any("gone.md" in problem for problem in problems)


def test_context_cap_stops_reading_files(tmp_path) -> None:
    big = tmp_path / "big.md"
    big.write_text("x" * 500, encoding="utf-8")
    config = make_config(tmp_path)
    config.set("pipeline.context_files", [str(big), str(big)])
    config.set("pipeline.context_char_cap", 60)
    blocks, _ = context_blocks(config)
    assert len(blocks) == 1
    assert "truncated" in blocks[0]


def test_clipboard_is_read_only_when_requested(tmp_path) -> None:
    config = make_config(tmp_path)
    reader = RecordingClipboard()
    values, notes = build_context(config, question="q", clipboard=reader)
    assert reader.reads == 0 and "clipboard" not in values["context"]
    assert notes == ()

    config.set("pipeline.include_clipboard", True)
    values, notes = build_context(config, question="q", clipboard=reader)
    assert reader.reads == 1
    assert "<<<UNTRUSTED source=clipboard:recording>>>" in values["context"]
    assert any("clipboard" in note for note in notes)


def test_clipboard_failure_is_reported_not_swallowed(tmp_path) -> None:
    config = make_config(tmp_path)
    with pytest.raises(ClipboardReadError):
        clipboard_block(config, NullClipboardReader("no clipboard on this session"))


def test_history_block_is_oldest_first_and_fenced(tmp_path) -> None:
    store = HistoryStore(tmp_path / "history.jsonl", max_entries=10)
    from coachhud.delivery import Answer

    for index in range(3):
        store.append(Answer(text=f"answer {index}", question=f"question {index}"))
    config = make_config(tmp_path)
    config.set("pipeline.history_turns", 2)
    block = history_block(config, store)
    assert block.startswith("<<<UNTRUSTED source=history>>>")
    assert "question 0" not in block
    assert block.index("question 1") < block.index("question 2")


def test_history_block_drops_a_coaching_tick_but_keeps_its_advice(tmp_path) -> None:
    """The loop asks the same long question every interval: only its advice comes back."""
    from coachhud.delivery import Answer
    from coachhud.triggers import COACH_QUESTION

    store = HistoryStore(tmp_path / "history.jsonl", max_entries=10)
    store.append(Answer(text="take the left corridor", question=COACH_QUESTION))
    store.append(Answer(text="open the map", question="where is the quest?"))
    config = make_config(tmp_path)
    config.set("pipeline.history_turns", 2)
    block = history_block(config, store, skip_questions=(COACH_QUESTION,))
    assert "take the left corridor" in block
    assert COACH_QUESTION[:40] not in block
    assert "where is the quest?" in block


# -- request log -------------------------------------------------------------


def test_request_log_redacts_and_keeps_jsonl(tmp_path) -> None:
    log = RequestLog(tmp_path / "requests.jsonl", max_entries=10)
    log.append({"question": f"key {SECRET}", "tokens": {"prompt": 1, "completion": 2}})
    raw = (tmp_path / "requests.jsonl").read_text(encoding="utf-8")
    assert SECRET not in raw
    record = json.loads(raw.splitlines()[0])
    assert record["tokens"] == {"prompt": 1, "completion": 2}
    assert record["question"].startswith("key <redacted>")


def test_request_log_trims_the_oldest_lines(tmp_path) -> None:
    log = RequestLog(tmp_path / "requests.jsonl", max_entries=3)
    for index in range(5):
        log.append({"n": index})
    assert [record["n"] for record in log.entries()] == [4, 3, 2]


# -- pipeline ----------------------------------------------------------------


def test_ask_sends_the_fenced_prompt_and_the_frame(tmp_path) -> None:
    notes = tmp_path / "notes.md"
    notes.write_text("Build note: keep the healer alive.", encoding="utf-8")
    config = make_config(tmp_path)
    config.set("pipeline.context_files", [str(notes)])
    pipeline, provider, channel = make_pipeline(tmp_path, config)

    outcome = pipeline.ask("what now?")

    system = provider.calls[0]["messages"][0]
    assert system["role"] == "system"
    assert "<<<UNTRUSTED source=file:notes.md>>>" in system["content"]
    assert "Build note" in system["content"]
    assert provider.calls[0]["messages"][1] == {"role": "user", "content": "what now?"}
    assert provider.calls[0]["images"] and provider.calls[0]["images"][0][:2] == b"\xff\xd8"
    assert outcome.frame_size == (321, 181)
    assert channel.texts == ["Step left and block."]
    assert outcome.report.summary() == "panel: sent"


def test_ask_without_attachment_carries_no_frame(tmp_path) -> None:
    config = make_config(tmp_path)
    provider = RecordingProvider()
    pipeline = Pipeline(config, provider=provider, request_log=RequestLog(tmp_path / "l.jsonl"))

    outcome = pipeline.ask("question only", deliver=False)

    assert outcome.frame_size is None
    assert provider.calls[0]["images"] == []
    assert any("no window attached" in note for note in outcome.notes)


def test_memory_search_and_tools_enter_as_untrusted_blocks(tmp_path) -> None:
    config = make_config(tmp_path)
    pipeline, provider, _ = make_pipeline(tmp_path, config)
    pipeline.ask(
        "any tip?",
        deliver=False,
        memory_text="prefers bullets",
        search_text="https://example.com/guide",
        tools_text='{"echo": "hi"}',
    )
    system = provider.calls[0]["messages"][0]["content"]
    for source in ("memory", "web", "tools"):
        assert f"<<<UNTRUSTED source={source}>>>" in system


def test_answer_language_follows_the_ui_language(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("app.language", "it")
    pipeline, provider, _ = make_pipeline(tmp_path, config)
    pipeline.ask("cosa faccio?", deliver=False)
    assert "Answer in Italian" in provider.calls[0]["messages"][0]["content"]


def test_the_profile_answer_language_reaches_the_prompt(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("app.language", "en")
    config.set("app.answer_language", "de-DE")
    config.set("profiles.arpg.answer_language", "it")
    config.require_valid()
    pipeline, provider, _ = make_pipeline(tmp_path, config)

    pipeline.ask("what now?", deliver=False)
    assert "Answer in German" in provider.calls[0]["messages"][0]["content"]

    config.activate_profile("arpg")
    pipeline.ask("what now?", deliver=False)
    assert "Answer in Italian" in provider.calls[-1]["messages"][0]["content"]


def test_prompt_override_reaches_the_provider(tmp_path) -> None:
    config = make_config(tmp_path)
    set_prompt(config, "Custom prompt for {{game}}: {{question}}", path=tmp_path / "c.toml")
    pipeline, provider, _ = make_pipeline(tmp_path, config)
    pipeline.ask("next move?", deliver=False)
    assert provider.calls[0]["messages"][0]["content"] == ("Custom prompt for default: next move?")


def test_a_broken_prompt_override_stops_the_ask_before_any_request(tmp_path) -> None:
    config = make_config(tmp_path)
    config.data["prompt"]["override"] = "{{unknown}}"
    pipeline, provider, _ = make_pipeline(tmp_path, config)
    with pytest.raises(PipelineError, match="unknown"):
        pipeline.ask("hello")
    assert provider.calls == []


def test_provider_errors_become_pipeline_errors(tmp_path) -> None:
    config = make_config(tmp_path)
    pipeline, _, _ = make_pipeline(tmp_path, config, provider=FailingProvider())
    with pytest.raises(PipelineError, match="401"):
        pipeline.ask("hello")


def test_one_request_in_flight_at_a_time(tmp_path) -> None:
    config = make_config(tmp_path)
    release = threading.Event()
    provider = RecordingProvider(delay=release)
    pipeline, _, _ = make_pipeline(tmp_path, config, provider=provider)

    worker = threading.Thread(target=lambda: pipeline.ask("slow", deliver=False))
    worker.start()
    assert provider.started.wait(2)
    with pytest.raises(PipelineBusy):
        pipeline.ask("too soon")
    release.set()
    worker.join(5)
    assert not worker.is_alive()
    assert pipeline.busy is False


def test_request_log_records_the_ask_without_secrets(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("pipeline.log_requests", True)
    pipeline, _, _ = make_pipeline(tmp_path, config)
    outcome = pipeline.ask(f"what now? {SECRET}", deliver=False)

    record = outcome.log_line
    assert record is not None
    assert record["frame"] == "321x181"
    assert record["channels"] == "no delivery channel active"
    raw = (tmp_path / "requests.jsonl").read_text(encoding="utf-8")
    assert SECRET not in raw
    assert len(pipeline.last.log_line["question"]) > 0


def test_logging_can_be_disabled(tmp_path) -> None:
    config = make_config(tmp_path)
    pipeline, _, _ = make_pipeline(tmp_path, config)
    outcome = pipeline.ask("quiet", deliver=False)
    assert outcome.log_line is None
    assert not (tmp_path / "requests.jsonl").exists()


# -- web search ---------------------------------------------------------------


class SearchScriptProvider(RecordingProvider):
    """Calls ``web_search`` for the scripted rounds, then answers."""

    def __init__(self, queries: tuple[tuple[str, ...], ...] = (("build",),), text: str = "Answer."):
        super().__init__(text=text)
        self.queries = list(queries)
        self.rounds = 0
        self.tools_seen: list[bool] = []

    def complete(self, messages, images=None, tools=None, params=None):
        self.rounds += 1
        self.tools_seen.append(bool(tools))
        self.calls.append(
            {"messages": [dict(message) for message in messages], "images": list(images or [])}
        )
        if tools and self.rounds <= len(self.queries):
            calls = tuple(
                ToolCall(
                    id=f"call-{self.rounds}-{index}",
                    name="web_search",
                    arguments={"query": query},
                )
                for index, query in enumerate(self.queries[self.rounds - 1])
            )
            return Completion(text="", tool_calls=calls, usage=Usage(10, 1), model="recording-1")
        return Completion(text=self.text, usage=Usage(20, 5), model="recording-1")


class FakeSearchService:
    """A search service with a fake slot and a list of the queries it ran."""

    def __init__(self, *, hits: bool = True, error: Exception | None = None, usable: bool = True):
        from coachhud.search.chain import ProviderSlot

        self.slots = [ProviderSlot("fake", object() if usable else None, "" if usable else "off")]
        self.calls: list[str] = []
        self.hits = hits
        self.error = error

    def search(self, query, **_kwargs):
        self.calls.append(query)
        if self.error is not None:
            raise self.error
        if not self.hits:
            return SearchBundle(query=query, notes=("fake: nothing found",))
        return SearchBundle(
            query=query, hits=(Hit("A", "https://example.com/a", "alpha"),), provider="fake"
        )


def test_search_is_offered_by_default(tmp_path) -> None:
    # Built-in tools ship enabled: an untouched configuration already gives the model
    # the search tool, and the request records the queries it ran.
    config = make_config(tmp_path)
    service = FakeSearchService()
    provider = SearchScriptProvider()
    pipeline, _, _ = make_pipeline(tmp_path, config, provider, search_service=service)
    outcome = pipeline.ask("what now?", deliver=False)
    assert outcome.searches == ("build",)
    assert provider.tools_seen == [True, True]
    assert service.calls == ["build"]


def test_search_can_be_switched_off_for_one_request(tmp_path) -> None:
    config = make_config(tmp_path)
    service = FakeSearchService()
    provider = SearchScriptProvider()
    pipeline, _, _ = make_pipeline(tmp_path, config, provider, search_service=service)
    outcome = pipeline.ask("what now?", deliver=False, search=False)
    assert outcome.searches == ()
    assert provider.tools_seen == [False]
    # The per-request switch never rewrites the configuration.
    assert config.get("search.enabled") is True


def test_a_search_chain_with_nothing_usable_is_needs_setup(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("COACH_SEARXNG_URL", raising=False)
    config = make_config(tmp_path)
    config.set("search.chain", ["searxng"])
    config.require_valid()
    provider = SearchScriptProvider()
    pipeline, _, _ = make_pipeline(tmp_path, config, provider)
    outcome = pipeline.ask("what now?", deliver=False)
    assert outcome.searches == ()
    assert provider.tools_seen == [False]
    assert any("needs setup" in note for note in outcome.notes)
    # The status line is what the window shows: the skipped tool has to be in front of the
    # user, not only in the JSONL log.
    assert "needs setup" in outcome.status_line()
    assert outcome.answer.text == "Answer."


def test_status_line_carries_the_tool_notes() -> None:
    from coachhud.delivery import Answer
    from coachhud.pipeline.runner import AskOutcome
    from coachhud.providers import Completion, Usage

    base = dict(
        answer=Answer(text="x", provider="echo", model="m"),
        completion=Completion(text="x", usage=Usage(prompt_tokens=1, completion_tokens=1)),
    )
    quiet = AskOutcome(**base)
    assert quiet.status_line() == quiet.describe()
    noted = AskOutcome(notes=("search: needs setup", "memory: disabled"), **base)
    line = noted.status_line()
    assert line.startswith(noted.describe())
    assert "search: needs setup" in line and "memory: disabled" in line


def test_the_status_line_names_the_model_without_its_path() -> None:
    from coachhud.delivery import Answer
    from coachhud.pipeline.runner import AskOutcome, model_label
    from coachhud.providers import Completion, Usage

    # A bundled llama.cpp reports the GGUF it loaded, and the path carries the home folder.
    local = r"C:\Users\<user>\AppData\Local\coachhud\models\ornith\Ornith-Q4_K_M.gguf"
    assert model_label(local) == "Ornith-Q4_K_M.gguf"
    assert model_label("/models/x.gguf") == "x.gguf"
    assert model_label("gpt-4o-mini") == "gpt-4o-mini"
    outcome = AskOutcome(
        answer=Answer(text="x", provider="llamacpp-managed", model=local),
        completion=Completion(text="x", usage=Usage(prompt_tokens=1, completion_tokens=1)),
    )
    assert "Ornith-Q4_K_M.gguf" in outcome.describe()
    assert "Users" not in outcome.describe()


def test_the_status_line_speaks_the_ui_language() -> None:
    """A German window reads a German status line: every word around the numbers is a key."""
    from coachhud import i18n
    from coachhud.delivery import Answer
    from coachhud.pipeline.runner import AskOutcome
    from coachhud.providers import Completion, Usage

    outcome = AskOutcome(
        answer=Answer(text="x", provider="echo", model="m"),
        completion=Completion(text="x", usage=Usage(prompt_tokens=1, completion_tokens=6)),
        frame_size=(320, 180),
        searches=("a", "b"),
        memories=("c",),
        tool_calls=("d", "e", "f"),
        elapsed_ms=42,
    )
    try:
        i18n.use("de-DE")
        line = outcome.describe()
        assert "Zustellung:" in line
        assert "2 Suchen" in line
        assert "1 Erinnerung" in line
        assert "3 Werkzeugaufrufe" in line
        assert "7 Tokens" in line  # usage is prompt + completion, as the provider reports it
        # The data stays as it is: the frame size and the model name are not words.
        assert "320x180" in line and "echo/m" in line
        assert "delivery:" not in line and "search(es)" not in line
    finally:
        i18n.use("en")
    assert "delivery:" in outcome.describe()


def test_search_tool_result_is_fenced_and_reaches_the_prompt(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("search.enabled", True)
    config.require_valid()
    service = FakeSearchService()
    provider = SearchScriptProvider()
    pipeline, _, _ = make_pipeline(tmp_path, config, provider, search_service=service)

    outcome = pipeline.ask("what now?", deliver=False)

    assert outcome.searches == ("build",)
    assert provider.tools_seen[0] is True
    tool_messages = [m for m in provider.calls[1]["messages"] if m.get("role") == "tool"]
    assert tool_messages and "<<<UNTRUSTED source=web>>>" in tool_messages[0]["content"]
    assert "https://example.com/a" in tool_messages[0]["content"]
    assert "<<<UNTRUSTED source=web>>>" in outcome.prompt
    assert any("search:" in note for note in outcome.notes)
    assert outcome.answer.text == "Answer."
    # the screenshot travels only to the provider, and only on the first call
    assert provider.calls[0]["images"]
    assert provider.calls[1]["images"] == []


def test_search_can_be_forced_off_for_one_ask(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("search.enabled", True)
    config.require_valid()
    provider = SearchScriptProvider()
    pipeline, _, _ = make_pipeline(tmp_path, config, provider, search_service=FakeSearchService())
    outcome = pipeline.ask("what now?", deliver=False, search=False)
    assert outcome.searches == ()
    assert provider.tools_seen == [False]


def test_search_can_be_forced_on_for_one_ask(tmp_path) -> None:
    config = make_config(tmp_path)
    provider = SearchScriptProvider()
    pipeline, _, _ = make_pipeline(tmp_path, config, provider, search_service=FakeSearchService())
    outcome = pipeline.ask("what now?", deliver=False, search=True)
    assert outcome.searches == ("build",)


def test_search_budget_limits_the_queries(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("search.max_queries", 1)
    config.require_valid()
    provider = SearchScriptProvider(queries=(("one",), ("two",)))
    pipeline, _, _ = make_pipeline(tmp_path, config, provider, search_service=FakeSearchService())
    outcome = pipeline.ask("what now?", deliver=False, search=True)
    assert outcome.searches == ("one",)
    contents = [
        str(m.get("content")) for m in provider.calls[-1]["messages"] if m.get("role") == "tool"
    ]
    assert any("budget" in content for content in contents)


def test_search_failure_keeps_the_answer(tmp_path) -> None:
    config = make_config(tmp_path)
    provider = SearchScriptProvider()
    pipeline, _, _ = make_pipeline(
        tmp_path, config, provider, search_service=FakeSearchService(error=SearchError("boom"))
    )
    outcome = pipeline.ask("what now?", deliver=False, search=True)
    assert outcome.answer.text == "Answer."
    assert any("search failed: boom" in note for note in outcome.notes)


def test_search_without_hits_is_reported(tmp_path) -> None:
    config = make_config(tmp_path)
    provider = SearchScriptProvider()
    pipeline, _, _ = make_pipeline(
        tmp_path, config, provider, search_service=FakeSearchService(hits=False)
    )
    outcome = pipeline.ask("what now?", deliver=False, search=True)
    assert outcome.searches == ("build",)
    assert any("no result" in note for note in outcome.notes)


def test_unknown_tool_is_refused(tmp_path) -> None:
    class WrongToolProvider(RecordingProvider):
        def complete(self, messages, images=None, tools=None, params=None):
            self.calls.append({"messages": [dict(m) for m in messages], "images": []})
            if tools and len(self.calls) == 1:
                return Completion(
                    text="",
                    tool_calls=(ToolCall(id="c1", name="press_key", arguments={"key": "W"}),),
                    usage=Usage(),
                    model="recording-1",
                )
            return Completion(text="Answer.", usage=Usage(), model="recording-1")

    config = make_config(tmp_path)
    provider = WrongToolProvider()
    pipeline, _, _ = make_pipeline(tmp_path, config, provider, search_service=FakeSearchService())
    outcome = pipeline.ask("what now?", deliver=False, search=True)
    contents = [
        str(m.get("content")) for m in provider.calls[1]["messages"] if m.get("role") == "tool"
    ]
    assert any("unknown tool" in content for content in contents)
    assert outcome.searches == ()


def test_no_usable_search_provider_offers_no_tool(tmp_path) -> None:
    config = make_config(tmp_path)
    provider = SearchScriptProvider()
    pipeline, _, _ = make_pipeline(
        tmp_path, config, provider, search_service=FakeSearchService(usable=False)
    )
    outcome = pipeline.ask("what now?", deliver=False, search=True)
    assert provider.tools_seen == [False]
    # The note names the blocked provider, from the same resolver the badge reads: a tool
    # that is on and unusable says why, without the user opening the settings.
    search_notes = [note for note in outcome.notes if note.startswith("search: needs setup")]
    assert search_notes and "fake: off" in search_notes[0]


def test_search_queries_are_logged(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("pipeline.log_requests", True)
    config.require_valid()
    provider = SearchScriptProvider()
    pipeline, _, _ = make_pipeline(tmp_path, config, provider, search_service=FakeSearchService())
    outcome = pipeline.ask("what now?", deliver=False, search=True)
    assert outcome.log_line is not None
    assert outcome.log_line["searches"] == ["build"]


# -- memory ------------------------------------------------------------------


def memory_store(config: Config, tmp_path: Path, clock=None):
    from coachhud.memory import MemoryStore

    config.set("memory.db_path", str(tmp_path / "memory.db"))
    config.require_valid()
    return MemoryStore(config, clock=clock or (lambda: 1_700_000_000.0))


def test_memory_is_on_by_default(tmp_path) -> None:
    config = make_config(tmp_path)
    store = memory_store(config, tmp_path)
    store.remember("the alpha opener")
    provider = RecordingProvider()
    pipeline, provider, _ = make_pipeline(tmp_path, config, provider, memory_store=store)
    outcome = pipeline.ask("which opener", deliver=False)
    assert outcome.memories == ("the alpha opener",)
    assert "UNTRUSTED source=memory" in provider.calls[0]["messages"][0]["content"]


def test_memory_can_be_switched_off_for_one_request(tmp_path) -> None:
    config = make_config(tmp_path)
    store = memory_store(config, tmp_path)
    store.remember("the alpha opener")
    provider = RecordingProvider()
    pipeline, provider, _ = make_pipeline(tmp_path, config, provider, memory_store=store)
    outcome = pipeline.ask("which opener", deliver=False, memory=False)
    assert outcome.memories == ()
    assert "UNTRUSTED source=memory" not in provider.calls[0]["messages"][0]["content"]


def test_recalled_memory_reaches_the_prompt_fenced(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("memory.enabled", True)
    config.require_valid()
    store = memory_store(config, tmp_path)
    store.remember("the alpha opener beats the beta wall")
    provider = RecordingProvider()
    pipeline, provider, _ = make_pipeline(tmp_path, config, provider, memory_store=store)
    outcome = pipeline.ask("which opener beats the beta wall", deliver=False)
    system = provider.calls[0]["messages"][0]["content"]
    assert "<<<UNTRUSTED source=memory>>>" in system
    assert "the alpha opener beats the beta wall" in system
    assert outcome.memories == ("the alpha opener beats the beta wall",)
    assert any(note.startswith("memory: 1 recollection") for note in outcome.notes)


def test_the_request_flag_overrides_a_disabled_config(tmp_path) -> None:
    config = make_config(tmp_path)
    store = memory_store(config, tmp_path)
    store.remember("the alpha opener")
    provider = RecordingProvider()
    pipeline, provider, _ = make_pipeline(tmp_path, config, provider, memory_store=store)
    outcome = pipeline.ask("alpha opener", deliver=False, memory=True)
    assert outcome.memories == ("the alpha opener",)
    assert "UNTRUSTED source=memory" in provider.calls[0]["messages"][0]["content"]


def test_autocapture_stores_a_short_summary(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("memory.enabled", True)
    config.set("memory.autocapture", True)
    config.require_valid()
    store = memory_store(config, tmp_path)
    pipeline, _, _ = make_pipeline(tmp_path, config, RecordingProvider(), memory_store=store)
    outcome = pipeline.ask("what now?", deliver=False)
    assert store.count() == 1
    stored = store.entries()[0].text
    assert stored.startswith("Q: what now?") and stored.endswith("Step left and block.")
    assert any("stored this answer" in note for note in outcome.notes)


def test_autocapture_can_be_switched_off(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("memory.autocapture", False)
    config.require_valid()
    store = memory_store(config, tmp_path)
    pipeline, _, _ = make_pipeline(tmp_path, config, RecordingProvider(), memory_store=store)
    outcome = pipeline.ask("what now?", deliver=False)
    assert store.count() == 0
    # Nothing is written, so the outcome says so instead of claiming a store.
    assert outcome.memory.state == "off"
    assert pipeline.memory_write_state == "off"


def test_autocapture_reports_the_write_and_the_writing_state(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("memory.enabled", True)
    config.set("memory.autocapture", True)
    config.require_valid()
    store = memory_store(config, tmp_path)
    observed: list[str] = []
    holder: dict[str, object] = {}
    real_remember = store.remember

    def probing_remember(text, **kwargs):
        # The store is called while the pipeline is mid-write: the window relies on
        # exactly this transition (idle -> writing -> stored) being observable.
        observed.append(holder["pipeline"].memory_write_state)
        return real_remember(text, **kwargs)

    store.remember = probing_remember  # type: ignore[method-assign]
    pipeline, _, _ = make_pipeline(tmp_path, config, RecordingProvider(), memory_store=store)
    holder["pipeline"] = pipeline
    assert pipeline.memory_write_state == "idle"
    outcome = pipeline.ask("what now?", deliver=False)
    assert observed == ["writing"]
    assert outcome.memory.state == "stored"
    # Advice goes to the sitting's own collection, not the long-term profile one.
    assert outcome.memory.collection == store.session_collection()
    assert pipeline.memory_write_state == "stored"


def test_a_lesson_the_player_taught_reaches_every_prompt(tmp_path) -> None:
    """The minion case: a fact the player gave, sent even when the question shares no words."""
    config = make_config(tmp_path)
    config.set("memory.enabled", True)
    config.set("memory.autocapture", True)
    config.set("profiles.default.game", "Path of Exile 2")
    config.require_valid()
    store = memory_store(config, tmp_path)
    store.remember_teaching("those four small creatures around me are my minions, not enemies")

    pipeline, provider, _ = make_pipeline(tmp_path, config, RecordingProvider(), memory_store=store)
    outcome = pipeline.ask("what should I do now?", deliver=False)

    prompt = str(provider.calls[0]["messages"][0]["content"]) if provider.calls else outcome.prompt
    assert "those four small creatures around me are my minions" in prompt
    assert "The player told you" in prompt
    assert any("taught about Path of Exile 2" in note for note in outcome.notes)
    # And the advice produced by this ask is remembered in the sitting, not the profile.
    assert outcome.memory.collection.startswith("session:")


def test_a_broken_store_is_a_note_not_a_failure(tmp_path) -> None:
    from coachhud.memory import MemoryError

    class BrokenStore:
        backend = type("Backend", (), {"name": "broken"})()

        def recall(self, query, **kwargs):
            raise MemoryError("the database is locked")

        def remember(self, text, **kwargs):
            raise MemoryError("the database is locked")

        def profile_collection(self):
            return "profile:default"

        def session_collection(self):
            return "session:default:s1"

        def teachings(self):
            raise MemoryError("the database is locked")

        def render(self, hits):
            raise AssertionError("render must not be reached")

    config = make_config(tmp_path)
    config.set("memory.enabled", True)
    config.set("memory.autocapture", True)
    config.require_valid()
    pipeline, _, _ = make_pipeline(
        tmp_path, config, RecordingProvider(), memory_store=BrokenStore()
    )
    outcome = pipeline.ask("what now?", deliver=False)
    assert outcome.answer.text == "Step left and block."
    assert any("memory: unavailable" in note for note in outcome.notes)
    # The answer still arrives, and the write is reported as failed with its reason.
    assert outcome.memory.state == "failed"
    assert "locked" in outcome.memory.reason


def test_memory_counts_are_logged_without_text(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("memory.enabled", True)
    config.set("pipeline.log_requests", True)
    config.require_valid()
    store = memory_store(config, tmp_path)
    store.remember("the alpha opener", collection="global")
    pipeline, _, _ = make_pipeline(tmp_path, config, RecordingProvider(), memory_store=store)
    outcome = pipeline.ask("alpha opener", deliver=False)
    assert outcome.log_line is not None
    assert outcome.log_line["memory"]["hits"] == 1
    assert outcome.log_line["memory"]["collections"] == ["global"]
    assert "the alpha opener" not in json.dumps(outcome.log_line)


# ---------------------------------------------------- the bundled model's provider
class _SentinelProvider:
    """Stands in for the provider the managed runtime hands back."""

    def __init__(self) -> None:
        self.messages: list[object] = []

    def complete(self, messages, **kwargs):
        self.messages.append(messages)
        return Completion("ok")


def test_the_managed_provider_is_resolved_through_its_runtime(monkeypatch) -> None:
    """``--ask`` failed with "no API key found" on a configuration the window answered.

    The endpoint and the key of ``llamacpp-managed`` exist only while its server runs, so
    the pipeline has to go through the runtime that owns that lifecycle instead of the
    catalog row with its placeholder URL.
    """
    from coachhud.llamacpp import runtime as local_runtime

    seen: list[Config] = []
    sentinel = _SentinelProvider()

    def fake_local_provider(config: Config, *, wait: bool = True):
        seen.append(config)
        return sentinel

    monkeypatch.setattr(local_runtime, "local_provider", fake_local_provider)
    config = Config(data={"provider": {"id": "llamacpp-managed"}})

    pipeline = Pipeline(config)

    assert pipeline.provider is sentinel
    assert len(seen) == 1 and seen[0] is config


def test_another_provider_still_comes_from_the_catalog(monkeypatch) -> None:
    """The runtime is for the bundled model only: a cloud row must not start a server."""
    from coachhud.llamacpp import runtime as local_runtime
    from coachhud.pipeline import runner

    def forbidden(*args, **kwargs):
        raise AssertionError("the local runtime was consulted for a cloud provider")

    monkeypatch.setattr(local_runtime, "local_provider", forbidden)
    monkeypatch.setattr(runner, "create_provider", lambda config: _SentinelProvider())
    config = Config(data={"provider": {"id": "openai"}})

    assert isinstance(Pipeline(config).provider, _SentinelProvider)


# -- continuity ---------------------------------------------------------------


def test_a_turn_is_recorded_so_the_next_prompt_builds_on_it(tmp_path) -> None:
    """The coach is not stateless: with the factory channels, the previous advice is kept.

    ``{{history}}`` used to be filled only by the ``history`` delivery channel, which is off
    by default — so two coaching ticks 30 seconds apart each saw a coach with no past, and the
    second advisory could not reference the first. This asserts the observable effect: the
    second prompt contains the first answer.
    """
    config = Config.defaults()
    config.set("delivery.channels", ["panel"])
    config.set("pipeline.log_requests", False)
    first_pipeline, _, _ = make_pipeline(tmp_path, config)
    first_pipeline.ask("what now?", deliver=True)
    assert (tmp_path / "history.jsonl").is_file() is False  # the default store lives in data()

    from coachhud.config.paths import data_dir

    stored = data_dir() / "history.jsonl"
    assert stored.is_file()
    assert "Step left and block." in stored.read_text(encoding="utf-8")

    second_pipeline, provider, _ = make_pipeline(tmp_path, config)
    second_pipeline.ask("and now?", deliver=True)
    prompt = provider.calls[-1]["messages"][0]["content"]
    assert "Step left and block." in prompt


def test_the_pipeline_leaves_the_writing_to_the_history_channel_it_enabled(tmp_path) -> None:
    """No turn is recorded twice: when the user enabled the channel, the channel writes."""
    config = Config.defaults()
    config.set("delivery.channels", ["panel", "history"])
    config.set("pipeline.log_requests", False)
    store = HistoryStore(tmp_path / "history.jsonl")
    pipeline, _, _ = make_pipeline(tmp_path, config, history=store)
    pipeline.ask("what now?", deliver=True)
    # The store the prompt reads is left for the channel to fill; the pipeline did not
    # append a second copy of the same turn.
    assert store.entries() == []


def test_a_duplicate_advice_is_suppressed_before_any_channel_sees_it(tmp_path) -> None:
    """The dedupe gate is consulted before delivery, history and memory: one pipeline."""
    config = Config.defaults()
    pipeline, _, channel = make_pipeline(tmp_path, config)

    pipeline.ask("what next?")
    assert channel.texts == ["Step left and block."]

    outcome = pipeline.ask("what next?", advice_gate=lambda text: False)
    assert outcome.suppressed is True
    # Nothing was delivered a second time, and the suppression is visible in the notes.
    assert channel.texts == ["Step left and block."]
    assert any("suppressed" in note for note in outcome.notes)
    assert outcome.memory.state == "off"


def test_a_coaching_tick_uses_the_frame_it_already_judged(tmp_path) -> None:
    """One capture per tick: the image the model receives is the one the policy observed."""
    from coachhud.capture import Frame

    config = Config.defaults()
    pipeline, provider, _ = make_pipeline(tmp_path, config)
    handed = Frame(
        image=__import__("PIL.Image", fromlist=["Image"]).new("RGB", (100, 50)), source="policy"
    )

    outcome = pipeline.ask("what now?", frame=handed, advice_gate=lambda text: True)
    assert outcome.frame_size == (100, 50)
    assert provider.calls[-1]["images"], "the frame must have reached the provider"


def test_close_releases_the_stores_the_pipeline_opened_for_itself(tmp_path) -> None:
    """A pipeline owns only the SQLite stores it built; close() releases them.

    ``--self-test`` runs every check in a throwaway directory and deletes it afterwards,
    and on Windows an open SQLite handle blocks that delete. The stores handed in by the
    caller still belong to the caller.
    """
    import sqlite3

    from coachhud.memory import MemoryStore

    config = make_config(tmp_path)
    config.set("memory.enabled", True)
    config.set("memory.db_path", str(tmp_path / "memory.db"))
    config.set("coach.learning.enabled", True)
    config.set("coach.learning.db_path", str(tmp_path / "learning.db"))
    config.require_valid()

    pipeline = Pipeline(config, provider=RecordingProvider(), grabber=FakeGrabber(64, 36))
    facts = pipeline.facts
    memory = pipeline.memory
    pipeline.close()
    pipeline.close()  # closing twice is harmless
    assert facts._closed is True
    with pytest.raises(sqlite3.ProgrammingError):
        memory.count()

    owned = MemoryStore(config)
    shared = Pipeline(
        config,
        provider=RecordingProvider(),
        grabber=FakeGrabber(64, 36),
        memory_store=owned,
    )
    assert shared.memory is owned
    shared.close()
    assert owned.count() == 0  # the injected store is still open
    owned.close()


def test_the_answer_language_is_named_for_every_shipped_locale() -> None:
    """A German UI asks for German, not for the string "de-DE"."""
    from coachhud.pipeline.prompt import language_name

    assert language_name("de-DE") == "German"
    assert language_name("pt-BR") == "Portuguese"
    assert language_name("ru-RU") == "Russian"
    assert language_name("ja-JP") == "Japanese"
    # A free-field value the user typed is passed through, never guessed.
    assert language_name("Latin") == "Latin"
    assert language_name("") == "English"
