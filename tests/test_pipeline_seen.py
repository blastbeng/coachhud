"""The scene line: what the coach read on a frame, split out of its own reply.

The loop has to know what it is looking at, not only how much of the screen moved. The
vision model reports the visible text and a short scene label in a machine-readable prefix
of the same reply it writes the advice in; these tests prove the prefix never reaches the
player, never changes the advice's fingerprint, and does reach the next tick's prompt.
"""

from __future__ import annotations

import faulthandler
from pathlib import Path

import pytest
from PIL import Image

from coachhud.capture import FakeGrabber
from coachhud.capture.base import Frame
from coachhud.config import Config
from coachhud.delivery import SENT, ChannelResult, DeliveryReport, DeliveryRouter
from coachhud.pipeline import MODE_COACH, Pipeline, RequestLog
from coachhud.pipeline.seen import SCENE_CHARS, TEXT_CHARS, Seen, parse_seen, split_seen
from coachhud.providers import Completion, Usage
from coachhud.triggers import AskCoordinator, ContinuousMode
from coachhud.triggers.policy import CoachingPolicy

SCENE_LINE = '<<<SEEN scene="quest log" text="Find the smith; 0/3 wolves killed">>>'


class RecordingChannel:
    """A delivery channel that records what it was asked to show."""

    name = "panel"

    def __init__(self) -> None:
        self.texts: list[str] = []

    def deliver(self, text, answer, config):
        self.texts.append(text)
        return ChannelResult(self.name, SENT, "recorded")


class ScriptedProvider:
    """A provider that answers with the next scripted reply on every call."""

    id = "scripted"
    model = "scripted-1"
    text_only = False

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []

    def describe(self) -> dict:
        return {"id": self.id, "model": self.model}

    def complete(self, messages, images=None, tools=None, params=None):
        self.calls.append(
            {"messages": [dict(message) for message in messages], "images": list(images or [])}
        )
        text = self.replies[min(len(self.calls) - 1, len(self.replies) - 1)] if self.replies else ""
        return Completion(text=text, usage=Usage(80, 20), latency_ms=1, model="scripted-1")


class ManualClock:
    """A clock advanced by the test, so timers are deterministic."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_config(**overrides: object) -> Config:
    config = Config.defaults()
    config.set("capture.backend", "fake")
    config.set("pipeline.history_turns", 0)
    config.set("pipeline.log_requests", False)
    for path, value in overrides.items():
        config.set(path.replace("__", "."), value)
    config.require_valid()
    return config


class RecordingRouter:
    """A router that records the answers it was handed, with no thread boundary.

    ``DeliveryRouter`` marshals a delivery onto the interface thread, and a process that has
    already built a QApplication — which every full run of the suite has, because the UI
    tests come first — turns that into a wait this test would have to pump an event loop to
    satisfy. What the loop test is about is the loop: that one advice per change reaches the
    delivery step, carrying the continuity of the one before it. The router is therefore the
    seam, exactly as it is in production, and the channels are proved in test_delivery.
    """

    def __init__(self) -> None:
        self.answers: list[str] = []

    def deliver(self, answer) -> DeliveryReport:
        self.answers.append(answer.text)
        return DeliveryReport((ChannelResult("panel", SENT, "recorded"),))


def make_pipeline(
    tmp_path: Path, config: Config, *replies: str, router: object | None = None
) -> tuple[Pipeline, AnyProvider]:
    provider = ScriptedProvider(*replies)
    channel = RecordingChannel()
    bound = router or DeliveryRouter(config, channels={"panel": channel}, attached=lambda: True)
    pipeline = Pipeline(
        config,
        provider=provider,
        grabber=FakeGrabber(320, 180),
        router=bound,
        request_log=RequestLog(tmp_path / "requests.jsonl", max_entries=10),
    )
    pipeline.channel = channel  # type: ignore[attr-defined]
    return pipeline, provider


AnyProvider = ScriptedProvider


def wait_for_the_request(coordinator: AskCoordinator, timeout: float = 30.0) -> None:
    """Wait for the tick's request to land, and say what hung when it does not.

    The subject of the loop test is the continuity the second prompt carries, not the wall
    clock: the first tick of a cold process pays for the memory and fact stores opening
    their schema, which is seconds on a loaded runner and milliseconds here. The wait is
    therefore generous — and when it does expire the failure carries every thread's stack
    instead of a bare ``assert False``, because "the tick never finished" without the
    thread that never finished is a report nobody can act on.
    """
    if coordinator.wait_idle(timeout):
        return
    faulthandler.dump_traceback()
    raise AssertionError(
        "the coaching tick never finished its request: "
        f"last ok {coordinator.last_ok!r}, last error {coordinator.last_error!r}"
    )


# -- the parser ---------------------------------------------------------------


def test_the_scene_line_is_split_off_and_returned_as_data() -> None:
    advice, seen = split_seen(f"{SCENE_LINE}\nTurn left at the arch, then block.")
    assert advice == "Turn left at the arch, then block."
    assert seen == Seen(scene="quest log", text="Find the smith; 0/3 wolves killed")


def test_a_reply_without_the_prefix_is_untouched() -> None:
    advice, seen = split_seen("Turn left at the arch.")
    assert advice == "Turn left at the arch."
    assert seen.empty


@pytest.mark.parametrize(
    "body",
    [
        "scene=menu text=Settings",
        "scene='menu' text='Settings'",
        'scene="menu" text="Settings">>',
    ],
)
def test_a_sloppy_prefix_is_still_read(body: str) -> None:
    seen = parse_seen(body)
    assert seen.scene == "menu"
    assert seen.text == "Settings"


def test_unquoted_bare_attributes_are_read() -> None:
    seen = parse_seen("scene=arena text=Wave")
    assert (seen.scene, seen.text) == ("arena", "Wave")


def test_an_unknown_attribute_is_ignored() -> None:
    seen = parse_seen('scene="boss" mood=angry text="Phase 2"')
    assert (seen.scene, seen.text) == ("boss", "Phase 2")


def test_the_fields_are_capped_so_a_reply_cannot_grow_the_window() -> None:
    seen = parse_seen(f'scene="{"s" * 200}" text="{"t" * 2000}"')
    assert len(seen.scene) == SCENE_CHARS
    assert len(seen.text) == TEXT_CHARS
    assert seen.scene.endswith("…")


def test_a_prefix_in_the_middle_of_the_reply_is_removed_too() -> None:
    advice, seen = split_seen(f"Take the left arch.\n{SCENE_LINE}\nThen block.")
    assert advice == "Take the left arch.\nThen block."
    assert seen.scene == "quest log"


# -- the pipeline -------------------------------------------------------------


def test_a_coaching_tick_delivers_the_advice_without_its_scene_line(tmp_path) -> None:
    config = make_config()
    pipeline, _provider = make_pipeline(
        tmp_path, config, f"{SCENE_LINE}\nTurn left at the arch, then block."
    )

    outcome = pipeline.ask("next?", mode=MODE_COACH)

    channel = pipeline.channel  # type: ignore[attr-defined]
    assert channel.texts == ["Turn left at the arch, then block."]
    assert outcome.text == "Turn left at the arch, then block."
    # What was read is kept for the next tick and stated in the log, which is where the
    # continuity is auditable; it is never part of the advice the player reads.
    assert outcome.seen.scene == "quest log"
    assert "Find the smith" in outcome.seen.text
    assert any("observation: the frame showed" in note for note in outcome.notes)


def test_the_fingerprint_is_the_advice_and_not_the_scene_line(tmp_path) -> None:
    first_config = make_config()
    first, _provider = make_pipeline(
        tmp_path, first_config, f"{SCENE_LINE}\nTurn left at the arch."
    )
    second_config = make_config()
    second, _other = make_pipeline(tmp_path / "second", second_config, "Turn left at the arch.")

    with_scene = first.ask("next?", mode=MODE_COACH)
    without_scene = second.ask("next?", mode=MODE_COACH)

    # One advice said twice is one fingerprint, whatever the model prefixed it with: dedupe
    # must not be defeated by a scene line that changes on every frame.
    assert with_scene.answer.fingerprint == without_scene.answer.fingerprint


def test_silence_with_a_scene_line_is_still_silence(tmp_path) -> None:
    config = make_config()
    pipeline, _provider = make_pipeline(tmp_path, config, '<<<SEEN scene="pause menu">>>\nSKIP')

    outcome = pipeline.ask("next?", mode=MODE_COACH)

    channel = pipeline.channel  # type: ignore[attr-defined]
    assert outcome.silent
    assert channel.texts == []
    assert outcome.seen.scene == "pause menu"


def test_an_ask_answers_exactly_what_the_model_wrote(tmp_path) -> None:
    config = make_config()
    pipeline, _provider = make_pipeline(tmp_path, config, "Block, do not dodge.")

    outcome = pipeline.ask("what now?")

    assert outcome.text == "Block, do not dodge."
    assert outcome.seen.empty


# -- the continuity window ----------------------------------------------------


def test_the_reading_lands_on_the_frame_it_described() -> None:
    policy = CoachingPolicy(change_threshold=0.0, warmup_frames=0, min_gap_s=0)
    policy.observe(Image.new("RGB", (64, 36), (10, 20, 30)), 0.0)
    policy.note_seen("quest log", "Find the smith", 1.0)
    policy.observe(Image.new("RGB", (64, 36), (200, 20, 30)), 4.0)

    # The newest frame has no reading yet; the earlier one keeps the text it was described
    # with, which is what makes "now" comparable with "before".
    now = policy.observation_text(8.0)
    assert "opened" not in now
    assert "nothing was read on the previous frame" in now
    earlier = policy.recent_text(8.0)
    assert "scene: quest log" in earlier
    assert "text: Find the smith" in earlier


def test_note_seen_without_an_observation_is_a_no_op() -> None:
    policy = CoachingPolicy()
    policy.note_seen("menu", "Settings")
    assert policy.observation_text(1.0) == ""
    assert policy.recent_text(1.0) == ""


def test_the_loop_carries_what_it_read_into_the_next_prompt(tmp_path) -> None:
    config = make_config(
        coach__change_threshold=0.0,
        coach__advice_min_gap_s=0,
        coach__warmup_frames=0,
    )
    router = RecordingRouter()
    pipeline, provider = make_pipeline(
        tmp_path,
        config,
        f"{SCENE_LINE}\nTurn left at the arch, then block.",
        '<<<SEEN scene="boss arena" text="Boss at 40%; stamina low">>>\nBack off and drink.',
        router=router,
    )
    clock = ManualClock()
    policy = CoachingPolicy.from_config(config, clock=clock)
    frames = [
        Frame(Image.new("RGB", (320, 180), (10, 20, 30))),
        Frame(Image.new("RGB", (320, 180), (200, 90, 30))),
    ]
    shots = iter(frames + [frames[-1]] * 8)
    coordinator = AskCoordinator(
        lambda question, **options: pipeline.ask(question, **options),
        attached=lambda: True,
        min_interval_s=0.0,
        clock=clock,
    )
    mode = ContinuousMode(
        coordinator,
        interval_s=4,
        clock=clock,
        threaded=False,
        probe=lambda: next(shots),
        policy=policy,
    )

    mode.start()
    mode.tick()
    wait_for_the_request(coordinator)
    # The change must persist across the debounce before the second request is made.
    clock.advance(4)
    mode.tick()
    clock.advance(60)
    mode.tick()
    wait_for_the_request(coordinator)

    second_prompt = provider.calls[1]["messages"][0]["content"]
    # The continuity assert the contract asks for: the second tick's rendered prompt carries
    # the previous advice and the text read on the frame it was given for.
    assert "Turn left at the arch, then block." in second_prompt
    assert "quest log" in second_prompt
    assert "Find the smith" in second_prompt
    assert "UNTRUSTED source=recent" in second_prompt
    # One advice per real change, and only the advice: never the reply's scene line.
    assert router.answers == [
        "Turn left at the arch, then block.",
        "Back off and drink.",
    ]
