"""The frame tracker: identity and geometry across ticks, never a label.

What is proved here is what the LEARNING clause promises about ``observed-by-app``: an
object that moved a little is the same object on the next tick, an object that appeared
elsewhere is a new one, a track is forgotten after its TTL, the prompt says where the
regions are without naming them, and a track that persisted becomes a session fact whose
source is the tracker and not the model.

The tracker works by frame differencing, so a region that does not move produces no
evidence at all: that is the quiet-by-default rule, not a gap. The tests therefore drive
motion, which is what a running game produces.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from coachhud.capture.base import Frame
from coachhud.config import Config, load
from coachhud.memory.facts import SCOPE_SESSION, SOURCE_OBSERVED, FactStore
from coachhud.triggers import AskCoordinator, ContinuousMode
from coachhud.triggers.policy import CoachingPolicy
from coachhud.triggers.tracker import (
    FrameTracker,
    fact_evidence,
    fact_key,
    fact_value,
    position_words,
)


def frame(marks: list[tuple[int, int, int]]) -> Image.Image:
    """Return a dark frame with one bright square per ``(x, y, size)`` mark."""
    image = Image.new("RGB", (640, 360), (12, 14, 18))
    draw = ImageDraw.Draw(image)
    for x, y, size in marks:
        draw.rectangle((x, y, x + size, y + size), fill=(230, 200, 90))
    return image


def moving(step: int, *, x: int = 300, y: int = 250, size: int = 44, others=None) -> Image.Image:
    """Return a frame in which one blob has advanced ``step`` paces to the right."""
    marks = [(x + 10 * step, y, size)]
    marks.extend(others or [])
    return frame(marks)


def make_config(tmp_path: Path) -> Config:
    return load(tmp_path / "config.toml")


# -- identity ----------------------------------------------------------------


def test_a_region_that_moved_a_little_is_the_same_object_on_the_next_tick() -> None:
    tracker = FrameTracker()
    tracker.update(moving(0), 0.0)
    seen = tracker.update(moving(1), 4.0)

    assert [track.id for track in seen] == [1], "one moving object is one track, not two"
    assert seen[0].hits == 1, "identity starts on the first frame that actually moved"
    assert seen[0].first_seen == 4.0
    assert seen[0].moved < 3.0

    again = tracker.update(moving(2), 8.0)
    assert [track.id for track in again] == [1], "the same region keeps its id on every tick"
    assert again[0].hits == 2
    assert again[0].first_seen == 4.0


def test_a_region_that_appeared_elsewhere_is_a_new_object() -> None:
    tracker = FrameTracker()
    tracker.update(moving(0), 0.0)
    tracker.update(moving(1), 4.0)
    seen = tracker.update(moving(2, others=[(60, 30, 40)]), 8.0)

    ids = sorted(track.id for track in seen)
    assert ids == [1, 2], "a second region must be a second track, not the first one moved"
    hits = {track.id: track.hits for track in tracker.live()}
    assert hits == {1: 2, 2: 1}


def test_the_first_frame_never_invents_a_track() -> None:
    tracker = FrameTracker()
    # Nothing has moved yet: a fresh frame is not an object appearing out of nowhere.
    assert tracker.update(moving(0), 0.0) == ()
    assert tracker.live() == ()


def test_an_unchanged_frame_matches_nothing() -> None:
    tracker = FrameTracker()
    tracker.update(moving(0), 0.0)
    tracker.update(moving(1), 4.0)
    assert tracker.update(moving(1), 8.0) == (), "a still screen is not a new object"


def test_a_track_is_forgotten_after_its_ttl() -> None:
    tracker = FrameTracker(ttl_s=10.0)
    tracker.update(moving(0), 0.0)
    tracker.update(moving(1), 4.0)
    assert tracker.live()

    # The screen stops moving for longer than the TTL: the track is gone, not paused.
    tracker.update(moving(1), 20.0)
    assert tracker.live() == (), "a region unseen for longer than the TTL is not remembered"


def test_reset_forgets_everything_a_new_target_requires() -> None:
    tracker = FrameTracker()
    tracker.update(moving(0), 0.0)
    tracker.update(moving(1), 4.0)
    assert tracker.live()

    tracker.reset()
    assert tracker.live() == ()
    # A new target restarts the identity, which is what "this is a different game" means.
    tracker.update(moving(0), 0.0)
    assert [track.id for track in tracker.update(moving(1), 4.0)] == [1]


# -- what the prompt reads ---------------------------------------------------


def test_the_lines_say_where_a_region_is_and_never_name_it() -> None:
    tracker = FrameTracker()
    tracker.update(moving(0, x=460, y=260), 0.0)
    seen = tracker.update(moving(1, x=460, y=260), 4.0)
    lines = tracker.lines(4.0)

    assert lines, "a matched region has to be printable"
    assert "#1" in lines[0]
    assert "player usually is" in lines[0], "low centre is where games keep the player"
    assert seen[0].x > 0.5 and seen[0].y > 0.6


def test_positions_are_words_not_coordinates() -> None:
    assert position_words(0.1, 0.1) == "the upper left"
    assert position_words(0.5, 0.5) == "the centre"
    assert position_words(0.5, 0.9) == "the lower centre"
    assert "0." not in position_words(0.9, 0.2)


def test_the_block_is_capped_so_a_busy_frame_cannot_flood_the_prompt() -> None:
    tracker = FrameTracker()
    crowded = [(20 + 70 * index, 20 + 60 * index, 26) for index in range(8)]
    tracker.update(frame([]), 0.0)
    tracker.update(frame(crowded), 4.0)
    assert len(tracker.lines(4.0)) <= 3


def test_only_a_region_that_persisted_earns_a_fact_and_only_once() -> None:
    tracker = FrameTracker(promote_hits=3)
    tracker.update(moving(0), 0.0)
    tracker.update(moving(1), 4.0)
    assert tracker.promotable(4.0) == (), "one frame of motion is not a persistent object"

    tracker.update(moving(2), 8.0)
    assert tracker.promotable(8.0) == (), "two frames of motion are not persistent either"

    tracker.update(moving(3), 12.0)
    earned = tracker.promotable(12.0)
    assert [track.id for track in earned] == [1]
    assert tracker.promotable(12.0) == (), "the same track never earns a second fact"


def test_a_flash_that_matched_three_times_in_one_second_is_not_an_object() -> None:
    tracker = FrameTracker(promote_hits=3, promote_after_s=6.0)
    # Three matched ticks inside half a second: a muzzle flash or a loading spinner, not
    # something the coach learned anything durable about.
    for step, at in ((0, 0.0), (1, 0.2), (2, 0.4)):
        tracker.update(moving(step), at)
    assert tracker.promotable(0.4) == ()

    tracker.update(moving(3), 8.0)
    assert [track.id for track in tracker.promotable(8.0)] == [1]


def test_one_sitting_promotes_a_bounded_number_of_regions() -> None:
    tracker = FrameTracker(promote_hits=1, promote_after_s=0.0, max_promotions=2)
    tracker.update(moving(0), 0.0)
    for step, at in ((1, 4.0), (2, 8.0), (3, 12.0)):
        tracker.update(moving(step, others=[(40 + 60 * step, 30, 30)]), at)
    # A busy scene throws a new blob at the tracker on every tick; the learned block is
    # twelve lines at most, so the tracker stops promoting long before the store fills.
    promoted = 0
    for at in (4.0, 8.0, 12.0, 16.0):
        tracker.update(moving(4, others=[(400, 300, 30)]), at)
        promoted += len(tracker.promotable(at))
    assert promoted == 2


def test_the_fact_is_identity_and_geometry_with_the_trackers_own_source() -> None:
    tracker = FrameTracker()
    tracker.update(moving(0), 0.0)
    for at, step in ((4.0, 1), (8.0, 2), (12.0, 3)):
        tracker.update(moving(step), at)
    (earned,) = tracker.promotable(12.0)

    assert fact_key(earned) == "entity.tracked:1"
    assert "same region" in fact_value(earned)
    assert "frames" in fact_evidence(earned)


# -- the policy and the store ------------------------------------------------


def test_the_policy_carries_the_tracked_regions_into_the_observation() -> None:
    policy = CoachingPolicy(warmup_frames=1, change_threshold=0.01)
    policy.observe(moving(0), 0.0)
    policy.observe(moving(1), 4.0)

    text = policy.observation_text(4.0)
    assert "regions the tracker kept in view" in text
    assert "the lower centre" in text or "the upper left" in text


def test_a_new_target_resets_the_tracker_with_the_window() -> None:
    policy = CoachingPolicy(warmup_frames=1)
    policy.observe(moving(0), 0.0)
    policy.observe(moving(1), 4.0)
    assert policy.track_lines(4.0)

    policy.reset()
    assert policy.track_lines(4.0) == []


def test_a_persistent_track_becomes_a_session_fact_the_prompt_can_carry(tmp_path) -> None:
    config = make_config(tmp_path)
    store = FactStore(config)
    tracker = FrameTracker(promote_hits=2, promote_after_s=0.0)
    tracker.update(moving(0), 0.0)
    for at, step in ((6.0, 1), (10.0, 2)):
        tracker.update(moving(step), at)
    for track in tracker.promotable(10.0):
        store.observe(fact_key(track), fact_value(track), evidence=fact_evidence(track))

    facts = store.facts(scope=SCOPE_SESSION)
    assert [fact.source for fact in facts] == [SOURCE_OBSERVED]
    assert "entity.tracked:1" in store.render(now=11.0)
    store.close()


def test_session_persistence_stays_off_for_what_the_tracker_saw(tmp_path) -> None:
    config = make_config(tmp_path)
    store = FactStore(config)
    store.observe("entity.tracked:9", "the centre, the same region since it appeared")
    store.close()
    # A session leaves no trace unless the player asked for it.
    assert FactStore(config).facts(scope=SCOPE_SESSION) == []


# -- the loop and the store --------------------------------------------------


class SteppingClock:
    """A clock the test advances, so the loop's cadence is deterministic."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_a_region_the_tracker_kept_comes_out_of_the_loop_as_a_fact(tmp_path: Path) -> None:
    """The loop promotes the track; the fact lands in the store the pipeline owns.

    ``observed-by-app`` is a fact the *loop* produces, and the pipeline is what can write it,
    so the seam between the two is the coordinator. This drives the real loop over a scripted
    sequence and asserts on the store, which is the same path the window and the replay use.
    """
    config = make_config(tmp_path)
    store = FactStore(config)
    clock = SteppingClock()
    coordinator = AskCoordinator(
        lambda question, **options: "hold the centre",
        attached=lambda: True,
        min_interval_s=0.0,
        clock=clock,
        observer=lambda key, value, evidence="": store.observe(key, value, evidence=evidence),
    )
    detector = CoachingPolicy(
        warmup_frames=0,
        min_gap_s=0.0,
        clock=clock,
        tracker=FrameTracker(promote_hits=2, promote_after_s=0.0),
    )
    steps = iter(range(8))
    mode = ContinuousMode(
        coordinator,
        interval_s=4,
        clock=clock,
        threaded=False,
        probe=lambda: Frame(image=moving(next(steps)), source="fake"),
        policy=detector,
    )
    mode.start()
    for _ in range(5):
        clock.advance(4)
        mode.tick()
        # The ask runs off the caller's thread and a tick that fires while it is still
        # running is dropped by design: wait for it so the next tick observes the next
        # frame instead of letting promotion depend on thread scheduling.
        assert coordinator.wait_idle(5.0)
    mode.stop()

    facts = store.facts(scope=SCOPE_SESSION)
    assert [fact.key for fact in facts] == ["entity.tracked:1"], "one region, one fact"
    assert facts[0].source == SOURCE_OBSERVED
    assert "same region" in facts[0].value
    assert "frames" in facts[0].evidence
    store.close()


def test_a_coordinator_without_a_store_drops_the_fact_instead_of_raising() -> None:
    """A bare loop — a unit test, a replay with no store — has nothing to learn into."""
    coordinator = AskCoordinator(lambda question, **options: "ok", attached=lambda: True)
    assert coordinator.note_observed("entity.tracked:1", "the centre") is False


def test_a_store_that_cannot_write_never_stops_the_loop() -> None:
    """Learning never blocks advice: a failing fact store is a warning, not a pause."""

    def broken(key: str, value: str, *, evidence: str = "") -> object:
        raise RuntimeError("the fact store is locked")

    coordinator = AskCoordinator(
        lambda question, **options: "ok", attached=lambda: True, observer=broken
    )
    assert coordinator.note_observed("entity.tracked:1", "the centre") is False
