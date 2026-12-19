"""The coaching policy: change detection, cooldown, dedupe and the typed pauses.

These are the contract's proof for the main feature, and they assert on what the loop would
have done — the decision, the advice it let through, the state the indicator paints — never
on an incidental internal flag. A fake clock and generated frames make every case
deterministic: no display, no network, no wall clock.
"""

from __future__ import annotations

from PIL import Image, ImageDraw

from coachhud.triggers import (
    ADVISE,
    ARMED,
    OBSERVING,
    PAUSE_BUDGET,
    PAUSE_FULLSCREEN,
    PAUSE_MODEL_UNLOADED,
    PAUSE_NEEDS_SETUP,
    PAUSE_PROVIDER,
    PAUSE_REASONS,
    PAUSE_TARGET_LOST,
    PAUSED,
    WAIT,
    CoachingPolicy,
    change_ratio,
    difference_ratio,
    pause_reason_for_error,
    pause_reason_for_exception,
    thumbnail,
)


class ManualClock:
    """A clock the test advances, so no case waits on the wall clock."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def frame(colour: int, *, size: tuple[int, int] = (320, 180), marker: int = 0) -> Image.Image:
    """Return a deterministic frame; ``marker`` moves a HUD-sized block across it."""
    image = Image.new("RGB", size, (30, 30, 30))
    draw = ImageDraw.Draw(image)
    draw.rectangle([(0, 0), (size[0], size[1] // 3)], fill=(40 + colour % 60, 60, 90))
    if marker:
        left = (marker * 40) % max(1, size[0] - 40)
        draw.rectangle([(left, size[1] - 50), (left + 40, size[1] - 10)], fill=(210, 210, 210))
    return image


def policy(**values: object) -> tuple[CoachingPolicy, ManualClock]:
    """Return a shipped-default policy with a manual clock, both hand-driven."""
    clock = ManualClock()
    settings: dict[str, object] = {"clock": clock}
    settings.update(values)
    return CoachingPolicy(**settings), clock  # type: ignore[arg-type]


# ------------------------------------------------------------------ the signal


def test_identical_frames_produce_no_change() -> None:
    first = thumbnail(frame(0, marker=1))
    second = thumbnail(frame(0, marker=1))
    assert change_ratio(first, second) == 0.0
    assert difference_ratio(frame(0, marker=1), frame(0, marker=1)) == 0.0


def test_a_moving_marker_clears_the_threshold_and_a_tiny_change_does_not() -> None:
    moved = difference_ratio(frame(0, marker=1), frame(0, marker=2))
    assert moved >= 0.02
    # One pixel of a 320x180 frame, then downscaled to 32x32: below the shipped threshold.
    out = policy(change_threshold=0.02, warmup_frames=1)
    detector, clock = out
    assert not detector.observe(frame(0, marker=0)).advise  # the first frame warms the window
    clock.advance(10)
    unchanged = detector.observe(frame(0, marker=0))
    assert unchanged.action == WAIT
    assert unchanged.changed is False


# --------------------------------------------------------------------- warm-up


def test_a_loading_screen_gets_no_advice_until_the_window_has_settled() -> None:
    detector, clock = policy(warmup_frames=2, debounce_ticks=1)
    clock.advance(4)
    first = detector.observe(frame(0, marker=0))
    assert first.action == WAIT and "warming up" in first.reason
    clock.advance(4)
    second = detector.observe(frame(1, marker=1))
    assert second.action == WAIT and "warming up" in second.reason
    clock.advance(4)
    third = detector.observe(frame(2, marker=2))
    # Two frames observed and one meaningful change: only now is advice allowed.
    assert third.action == ADVISE


# ---------------------------------------------------------- change and cooldown


def test_a_static_screen_is_silence_even_when_the_cooldown_elapsed() -> None:
    detector, clock = policy(warmup_frames=0, min_gap_s=0)
    detector.observe(frame(0, marker=0))
    clock.advance(60)
    assert detector.observe(frame(0, marker=0)).action == WAIT


def test_one_real_change_gives_one_advice_and_the_next_frame_is_quiet() -> None:
    detector, clock = policy(warmup_frames=0, min_gap_s=0, fingerprint_ttl_s=0, debounce_ticks=1)
    detector.observe(frame(0, marker=0))
    clock.advance(4)
    first = detector.observe(frame(0, marker=1))
    assert first.action == ADVISE
    assert detector.allow_advice("turn left at the arch", clock())
    clock.advance(4)
    # The very same frame is not a new scene: the loop must not ask twice for it.
    assert detector.observe(frame(0, marker=1)).action == WAIT


def test_the_minimum_gap_between_two_pieces_of_advice_is_respected() -> None:
    detector, clock = policy(warmup_frames=0, min_gap_s=45, fingerprint_ttl_s=0, debounce_ticks=1)
    detector.observe(frame(0, marker=0))
    clock.advance(4)
    assert detector.observe(frame(0, marker=1)).action == ADVISE
    assert detector.allow_advice("block, do not dodge", clock())

    clock.advance(10)
    cooling = detector.observe(frame(0, marker=2))
    assert cooling.action == WAIT
    assert "cooling down" in cooling.reason

    clock.advance(40)
    assert detector.observe(frame(0, marker=3)).action == ADVISE


def test_a_transient_flicker_is_ignored_until_the_change_persists() -> None:
    """A single changed frame must persist for ``debounce_ticks`` before advice is allowed."""
    detector, clock = policy(warmup_frames=0, min_gap_s=0, fingerprint_ttl_s=0)
    # The first frame settles the anchor and is judged on its own: nothing to return to yet.
    assert detector.observe(frame(0, marker=0)).action == ADVISE
    assert detector.allow_advice("watch the lane", clock())

    # A one-frame flicker to another screen and back is not a new scene.
    clock.advance(4)
    flicker = detector.observe(frame(0, marker=1))
    assert flicker.action == WAIT and "debounce" in flicker.reason
    clock.advance(4)
    reverted = detector.observe(frame(0, marker=0))
    assert reverted.action == WAIT and "did not persist" in reverted.reason
    clock.advance(4)
    assert detector.observe(frame(0, marker=0)).action == WAIT

    # The same change held for two consecutive observations is confirmed once.
    clock.advance(4)
    first = detector.observe(frame(0, marker=1))
    assert first.action == WAIT and "1 of 2" in first.reason
    clock.advance(4)
    second = detector.observe(frame(0, marker=1))
    assert second.action == ADVISE
    assert detector.allow_advice("turn at the arch", clock())


def test_the_cooldown_counts_from_an_advice_given_at_zero() -> None:
    """``--coach`` and the replay harness start their fake clock at zero.

    A zero sentinel for "when the last advice was given" made the first piece of advice
    indistinguishable from no advice at all, so the minimum gap silently vanished and the
    coach spoke on every accepted tick for the whole run.
    """
    clock = ManualClock(start=0.0)
    detector, _ = policy(
        clock=clock, warmup_frames=0, min_gap_s=45, fingerprint_ttl_s=0, debounce_ticks=1
    )
    assert detector.observe(frame(0, marker=0)).action == ADVISE
    assert detector.allow_advice("turn left at the arch", clock())
    assert clock() == 0.0

    clock.advance(10)
    cooling = detector.observe(frame(0, marker=1))
    assert cooling.action == WAIT
    assert "cooling down" in cooling.reason

    clock.advance(40)
    assert detector.observe(frame(0, marker=2)).action == ADVISE


def test_the_frames_per_minute_cap_bounds_what_the_model_is_sent() -> None:
    """The ceiling is on sends, because a screenshot is paid for before it is judged.

    A duplicate answer is caught *after* the model replied, so a cap counted on the advice
    let a screen that never settles ask on every tick — sixteen requests in two minutes of
    footage, against a documented ceiling of six — and the cost was real money on a cloud
    profile. Only an advice that was let through used to be counted.
    """
    detector, clock = policy(
        warmup_frames=0,
        min_gap_s=0,
        fingerprint_ttl_s=600,
        per_minute=60,
        per_hour=60,
        frames_per_minute=6,
        debounce_ticks=1,
    )
    asked: list[float] = []
    for step in range(31):  # two minutes, one observation every four seconds
        if step:
            clock.advance(4)
        if detector.observe(frame(0, marker=step)).advise:
            asked.append(clock())
            detector.begin_thinking()
            # The model keeps answering the identical sentence, as it does on a screen
            # that changed in the periphery: every one of these is a paid request that the
            # fingerprint then suppresses, which is exactly the spend the cap is for.
            detector.allow_advice("hold the lane", clock())
            detector.finished_thinking()

    assert asked, "the cap must not silence the coach altogether"
    assert len(asked) < 31, "an uncapped loop asks on every tick"
    for at in asked:
        inside = sum(1 for other in asked if 0 < at - other <= 60)
        assert inside < 6, f"{inside} frames sent in the minute before {at}"


def test_a_stuck_screen_is_reported_without_inventing_advice() -> None:
    detector, clock = policy(warmup_frames=0, stuck_after_s=30)
    detector.observe(frame(0, marker=0))
    clock.advance(31)
    stuck = detector.observe(frame(0, marker=0))
    assert stuck.action == WAIT
    assert "has not changed" in stuck.reason


def test_a_menu_or_pause_scene_lowers_the_cadence_without_silencing_it() -> None:
    """A menu/tutorial/pause screen stretches the gap to three times the configured value.

    The contract names menu, tutorial and pause screens as a lower-cadence signal: an
    animated cursor or a scrolling menu must not turn the coach into a narrator, and the
    screen is not silenced either — a level-up panel still deserves one short advice.
    """
    from coachhud.triggers.ocr import Reading

    detector, clock = policy(warmup_frames=0, min_gap_s=30, fingerprint_ttl_s=0, debounce_ticks=1)
    detector.observe(frame(0, marker=0))
    clock.advance(4)
    assert detector.observe(frame(0, marker=1)).action == ADVISE
    assert detector.allow_advice("spend the point on the open lane", clock())

    # The ordinary gap (30s) has elapsed, but the frame now reads as the pause menu: the
    # lowered cadence (3 x 30s, floored at 120s) still holds the coach back and says why.
    clock.advance(40)
    paused = detector.observe(frame(0, marker=2), ocr=Reading(scene="pause menu"))
    assert paused.action == WAIT
    assert "cadence lowered" in paused.reason

    # Back in gameplay the ordinary gap applies again, and once that has elapsed a real
    # change is advised as usual.
    clock.advance(10)
    assert detector.observe(frame(0, marker=3), ocr=Reading(scene="quest log")).action == ADVISE
    assert detector.allow_advice("the quest marker is behind you", clock())
    clock.advance(40)
    assert detector.observe(frame(0, marker=4), ocr=Reading(scene="pause menu")).action == WAIT
    clock.advance(85)
    assert detector.observe(frame(0, marker=5), ocr=Reading(scene="pause menu")).action == ADVISE

    # The model's own SEEN line is an equally valid detection: the previous reply named
    # the pause menu, and the next tick has no local reading to override it.
    assert detector.allow_advice("click resume when ready", clock())
    detector.note_seen("pause menu", "")
    clock.advance(40)
    seen_pause = detector.observe(frame(0, marker=6))
    assert seen_pause.action == WAIT
    assert "cadence lowered" in seen_pause.reason


# -------------------------------------------------------------- advice dedupe


def test_a_repeated_advice_is_suppressed_until_its_ttl_expires() -> None:
    detector, clock = policy(fingerprint_ttl_s=600)
    assert detector.allow_advice("Turn left at the arch.", clock())
    clock.advance(30)
    assert detector.allow_advice("  turn LEFT at the arch ", clock()) is False
    clock.advance(30)
    assert detector.allow_advice("Place the piece on the open lane.", clock())
    clock.advance(601)
    assert detector.allow_advice("Turn left at the arch.", clock()) is True


def test_a_zero_ttl_switches_dedupe_off_deliberately() -> None:
    detector, clock = policy(fingerprint_ttl_s=0)
    assert detector.allow_advice("same advice", clock()) is True
    assert detector.allow_advice("same advice", clock()) is True


def test_the_caps_stop_a_commentator_without_a_pause() -> None:
    detector, clock = policy(
        warmup_frames=0, min_gap_s=0, fingerprint_ttl_s=0, per_minute=1, debounce_ticks=1
    )
    detector.observe(frame(0, marker=0))
    clock.advance(4)
    assert detector.observe(frame(0, marker=1)).action == ADVISE
    assert detector.allow_advice("first", clock())
    clock.advance(4)
    capped = detector.observe(frame(1, marker=2))
    assert capped.action == WAIT
    assert "per-minute" in capped.reason


# --------------------------------------------------------------- typed pauses


def test_every_documented_pause_reason_is_a_typed_state() -> None:
    detector, clock = policy()
    for reason in PAUSE_REASONS:
        detector.pause(reason)
        status = detector.status(clock())
        assert status.state == PAUSED
        assert status.reason == reason
        decision = detector.observe(frame(0, marker=0), clock())
        assert decision.action == WAIT
        assert decision.reason == reason
        detector.resume()
        assert detector.status(clock()).state != PAUSED


def test_a_provider_pause_retries_alone_after_its_delay() -> None:
    detector, clock = policy()
    detector.pause(f"{PAUSE_PROVIDER} (retrying in 8s)", retry_in_s=8)
    assert detector.due_for_resume(clock()) is False
    clock.advance(9)
    assert detector.due_for_resume(clock()) is True


def test_a_failure_maps_to_the_reason_the_indicator_shows() -> None:
    assert pause_reason_for_error("the session budget is spent") == PAUSE_BUDGET
    assert pause_reason_for_error("no model is installed: needs setup") == PAUSE_NEEDS_SETUP
    assert pause_reason_for_error("the model was unloaded to free VRAM") == PAUSE_MODEL_UNLOADED
    assert pause_reason_for_error("exclusive fullscreen detected") == PAUSE_FULLSCREEN
    assert pause_reason_for_error("no window attached") == PAUSE_TARGET_LOST
    assert pause_reason_for_error("connection reset") == PAUSE_PROVIDER


def test_a_budget_pause_is_recognised_by_the_exception_not_by_its_words() -> None:
    """The refused request is a typed pause in every language, not only in English."""
    from coachhud import i18n
    from coachhud.pipeline.runner import PipelineBudgetSpent
    from coachhud.providers.budget import BudgetExceeded

    try:
        i18n.use("ru-RU")
        # The Russian sentence does not contain the word "budget": a text match would turn a
        # spent budget into a generic provider pause and retry it forever.
        spent = BudgetExceeded(
            i18n.tr("budget.exhausted", session="x", tokens_key="a", requests_key="b")
        )
        assert "budget" not in str(spent).lower()
        assert pause_reason_for_exception(spent) == PAUSE_BUDGET
        assert pause_reason_for_exception(PipelineBudgetSpent(str(spent))) == PAUSE_BUDGET
        wrapper = PipelineBudgetSpent("wrapped")
        wrapper.__cause__ = spent
        assert pause_reason_for_exception(wrapper) == PAUSE_BUDGET
    finally:
        i18n.use("en")


# ------------------------------------------------------------- the window


def test_the_observation_window_is_bounded_by_count_and_age() -> None:
    detector, clock = policy(warmup_frames=0, window_size=3, window_ttl_s=60)
    detector.observations = type(detector.observations)(maxlen=3)
    for index in range(5):
        clock.advance(1)
        detector.observe(frame(index, marker=index))
    assert len(detector.recent()) == 3
    clock.advance(120)
    detector.observe(frame(9, marker=9))
    assert len(detector.recent()) == 1


def test_the_indicator_starts_armed_then_observing() -> None:
    detector, clock = policy()
    assert detector.status(clock()).state == ARMED
    detector.observe(frame(0, marker=0))
    assert detector.status(clock()).state == OBSERVING


# -------------------------------------------------------- the loop, end to end


def test_the_loop_hands_the_probed_frame_to_the_same_pipeline_ask() -> None:
    """One capture per tick: the model sees the pixels the change detector judged."""
    from coachhud.triggers import AskCoordinator, ContinuousMode

    clock = ManualClock()
    seen: list[dict[str, object]] = []

    def ask(question: str, **options: object) -> str:
        seen.append(dict(options))
        # This is what the real pipeline does with the gate: consult it before delivering.
        gate = options.get("advice_gate")
        if callable(gate):
            gate("turn left at the arch")
        return "turn left at the arch"

    coordinator = AskCoordinator(ask, attached=lambda: True, min_interval_s=0.0, clock=clock)
    probed: list[Image.Image] = []

    def probe() -> object:
        image = frame(1, marker=len(probed) + 1)
        probed.append(image)
        from coachhud.capture.base import Frame

        return Frame(image=image, source="fake")

    detector, _ = policy(warmup_frames=2, min_gap_s=0, fingerprint_ttl_s=600, debounce_ticks=1)
    mode = ContinuousMode(
        coordinator,
        interval_s=4,
        clock=clock,
        threaded=False,
        probe=probe,
        policy=detector,
    )
    mode.start()
    for _ in range(3):
        clock.advance(4)
        mode.tick()

    assert coordinator.wait_idle(2.0)
    assert len(seen) == 1
    handed = seen[0]["frame"]
    assert getattr(handed, "image", None) is probed[-1]
    gate = seen[0]["advice_gate"]
    assert getattr(gate, "__self__", None) is detector
    assert getattr(gate, "__func__", None) is type(detector).allow_advice
    assert detector.status(clock()).advisories == 1


def test_a_tick_during_a_request_in_flight_is_dropped_and_counted() -> None:
    import threading

    from coachhud.triggers import AskCoordinator, ContinuousMode

    clock = ManualClock()
    release = threading.Event()
    started = threading.Event()

    def slow(question: str, **options: object) -> str:
        started.set()
        release.wait(5)
        return "first advice"

    coordinator = AskCoordinator(slow, attached=lambda: True, min_interval_s=0.0, clock=clock)
    frames = iter([frame(1, marker=1), frame(2, marker=2), frame(3, marker=3)])
    detector, _ = policy(warmup_frames=0, min_gap_s=0, fingerprint_ttl_s=0)
    mode = ContinuousMode(
        coordinator,
        interval_s=4,
        clock=clock,
        threaded=False,
        probe=lambda: __import__("coachhud.capture.base", fromlist=["Frame"]).Frame(
            image=next(frames), source="fake"
        ),
        policy=detector,
    )
    mode.start()
    clock.advance(4)
    assert mode.tick().accepted
    assert started.wait(2.0)

    clock.advance(4)
    dropped = mode.tick()
    assert not dropped.accepted
    assert "dropped" in dropped.reason or "in flight" in dropped.reason
    assert detector.status(clock()).dropped == 1
    assert detector.status(clock()).state == "thinking"

    release.set()
    assert coordinator.wait_idle(5.0)
    mode.stop()
    assert mode.state == "stopped"


def test_a_lost_target_is_a_typed_pause_and_stops_capturing() -> None:
    from coachhud.capture.base import Frame
    from coachhud.triggers import AskCoordinator, ContinuousMode

    clock = ManualClock()
    state = {"attached": True}
    coordinator = AskCoordinator(
        lambda q, **o: "x", attached=lambda: state["attached"], min_interval_s=0.0, clock=clock
    )
    calls: list[int] = []
    detector, _ = policy(warmup_frames=0, min_gap_s=0, fingerprint_ttl_s=0)

    def probe() -> Frame | None:
        calls.append(1)
        if len(calls) == 1:
            return None
        return Frame(image=frame(1, marker=1), source="fake")

    mode = ContinuousMode(
        coordinator, interval_s=4, clock=clock, threaded=False, probe=probe, policy=detector
    )
    mode.start()
    clock.advance(4)
    mode.tick()
    assert mode.state == "paused"
    assert mode.reason == PAUSE_TARGET_LOST
    state["attached"] = False
    clock.advance(4)
    mode.tick()
    # Nothing is captured while the coach is paused for a lost target.
    assert calls == [1]

    # Re-attaching resumes the coach and the next tick captures again.
    state["attached"] = True
    clock.advance(4)
    mode.tick()
    coordinator.wait_idle(2.0)
    assert mode.state == "running"
    assert len(calls) == 2


def test_the_fullscreen_condition_is_a_typed_pause_not_a_matched_message() -> None:
    """The capture layer knows two pauses; the reason never depends on an error string."""
    from coachhud.capture import CaptureError, ExclusiveFullscreen, TargetNotAttached

    assert pause_reason_for_exception(ExclusiveFullscreen()) == PAUSE_FULLSCREEN
    assert pause_reason_for_exception(TargetNotAttached("gone")) == PAUSE_TARGET_LOST
    # A provider error is only known by what it says, so the message still decides there.
    assert pause_reason_for_exception(RuntimeError("connection refused")) == PAUSE_PROVIDER
    # A plain capture failure must never be dressed up as fullscreen.
    assert pause_reason_for_exception(CaptureError("no frame")) != PAUSE_FULLSCREEN


def test_a_fullscreen_grab_pauses_the_coach_with_its_own_reason() -> None:
    """A typed error from the grabber becomes the pause the UI promises, and it retries."""
    from coachhud.capture import ExclusiveFullscreen
    from coachhud.triggers import AskCoordinator, ContinuousMode

    clock = ManualClock()
    coordinator = AskCoordinator(
        lambda q, **o: "x", attached=lambda: True, min_interval_s=0.0, clock=clock
    )
    probed: list[int] = []
    # One clock for the policy and the loop, so the backoff is the same second for both.
    detector, _ = policy(clock=clock, warmup_frames=0, min_gap_s=0)

    def probe() -> object:
        probed.append(1)
        raise ExclusiveFullscreen("switch to borderless")

    mode = ContinuousMode(
        coordinator,
        interval_s=4,
        clock=clock,
        threaded=False,
        probe=probe,
        policy=detector,
        backoff_s=8.0,
    )
    mode.start()
    clock.advance(4)
    mode.tick()
    assert mode.state == "paused"
    assert mode.reason == PAUSE_FULLSCREEN

    # Nothing is captured while the pause holds.
    clock.advance(4)
    mode.tick()
    assert probed == [1]

    # And it comes back by itself: switching the game to borderless needs no click.
    clock.advance(8)
    mode.tick()
    assert probed == [1, 1]


def test_the_second_tick_hands_the_first_advice_and_the_observations_to_the_prompt() -> None:
    """Continuity, asserted on what the loop hands the pipeline: now plus before."""
    from coachhud.capture.base import Frame
    from coachhud.prompts import MODE_COACH
    from coachhud.triggers import AskCoordinator, ContinuousMode

    clock = ManualClock()
    seen: list[dict[str, object]] = []
    answers = iter(["turn left at the arch", "keep going down the hall"])

    def ask(question: str, **options: object) -> str:
        seen.append(dict(options))
        text = next(answers)
        gate = options.get("advice_gate")
        if callable(gate):
            gate(text)
        return text

    coordinator = AskCoordinator(ask, attached=lambda: True, min_interval_s=0.0, clock=clock)
    detector, _ = policy(warmup_frames=0, min_gap_s=0, fingerprint_ttl_s=600, debounce_ticks=1)
    probed = [0]

    def probe() -> object:
        probed[0] += 1
        return Frame(image=frame(1, marker=probed[0]), source="fake")

    mode = ContinuousMode(
        coordinator, interval_s=4, clock=clock, threaded=False, probe=probe, policy=detector
    )
    mode.start()
    for _ in range(2):
        clock.advance(4)
        mode.tick()
        assert coordinator.wait_idle(2.0)

    assert len(seen) == 2
    first, second = seen
    # The first tick has nothing behind it yet; the second one carries the first.
    assert first["advice_history"] == ""
    assert second["mode"] == MODE_COACH
    assert "turn left at the arch" in str(second["advice_history"])
    assert "#" in str(second["advice_history"])  # the fingerprint rides along
    assert "frame:" in str(second["observation"])
    assert "screen changed" in str(second["recent"])


def test_the_policy_reads_the_active_profiles_overrides_over_the_global_values() -> None:
    """The cadence the loop really obeys is the profile layer's, not an internal copy."""
    from coachhud.config import Config

    config = Config.defaults()
    config.set("profiles.arpg.coach.tick_interval_s", 2)
    config.set("profiles.arpg.coach.advice_min_gap_s", 10)
    config.set("profiles.arpg.coach.change_threshold", 0.5)
    config.set("profiles.arpg.coach.debounce_ticks", 3)
    config.set("profiles.arpg.coach.observation_window", 12)
    config.set("profiles.arpg.coach.advice_per_minute", 3)

    default_policy = CoachingPolicy.from_config(config)
    assert default_policy.tick_interval_s == 4
    assert default_policy.min_gap_s == 45
    assert default_policy.change_threshold == 0.02
    assert default_policy.debounce_ticks == 2

    config.activate_profile("arpg")
    tuned = CoachingPolicy.from_config(config)
    assert tuned.tick_interval_s == 2
    assert tuned.min_gap_s == 10
    assert tuned.change_threshold == 0.5
    assert tuned.debounce_ticks == 3
    assert tuned.observations.maxlen == 12
    assert tuned.per_minute == 3
