"""Triggers offline: accelerator parsing, ask guards, continuous mode, binding."""

from __future__ import annotations

import sys
import threading

import pytest

from coachhud.config import Config, ConfigError
from coachhud.triggers import (
    ASK_ACCEPTED,
    ASK_BUSY,
    ASK_DEBOUNCED,
    ASK_NO_TARGET,
    COACH_QUESTION,
    ONLINE_WARNING,
    PAUSED,
    RUNNING,
    STOPPED,
    AskCoordinator,
    ContinuousMode,
    Hotkey,
    HotkeyError,
    NullHotkeyBackend,
    TriggerController,
    create_hotkey_backend,
    describe_triggers,
    parse,
    virtual_key,
    windows_binding,
)
from coachhud.triggers.hotkey import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT


class ManualClock:
    """A clock advanced by the test, so timers are deterministic."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RecordingHotkey:
    """A backend that records the binding instead of taking the keyboard."""

    name = "recording"

    def __init__(self, available: bool = True, failure: str = "") -> None:
        self._available = available
        self._failure = failure
        self.bound: Hotkey | None = None
        self.callback = None
        self.unbound = 0

    def available(self) -> bool:
        return self._available

    def bind(self, hotkey, callback) -> None:
        if self._failure:
            raise HotkeyError(self._failure)
        self.bound = hotkey
        self.callback = callback

    def unbind(self) -> None:
        self.bound = None
        self.callback = None
        self.unbound += 1

    def describe(self) -> str:
        return f"recording: {self.bound.text if self.bound else 'not bound'}"

    def close(self) -> None:
        self.unbind()


def make_config(**overrides: object) -> Config:
    config = Config.defaults()
    for path, value in overrides.items():
        config.set(path.replace("__", "."), value)
    config.require_valid()
    return config


def coordinator(
    asked: list[str] | None = None,
    *,
    attached: bool = True,
    clock: ManualClock | None = None,
    min_interval_s: float = 2.0,
) -> AskCoordinator:
    asked = asked if asked is not None else []
    return AskCoordinator(
        asked.append,
        attached=lambda: attached,
        min_interval_s=min_interval_s,
        clock=clock or ManualClock(),
    )


# ------------------------------------------------------------------ accelerator


@pytest.mark.parametrize(
    ("text", "canonical"),
    [
        ("F9", "F9"),
        ("ctrl+alt+h", "Ctrl+Alt+H"),
        ("CTRL + SHIFT + F12", "Ctrl+Shift+F12"),
        ("Ctrl+Shift+Page Up", "Ctrl+Shift+PageUp"),
        ("Win+Space", "Win+Space"),
        ("Meta+1", "Win+1"),
        ("Alt+Enter", "Alt+Enter"),
    ],
)
def test_parse_accepts_usable_accelerators(text: str, canonical: str) -> None:
    hotkey = parse(text)
    assert hotkey is not None
    assert hotkey.text == canonical


def test_empty_accelerator_means_no_hotkey() -> None:
    assert parse("") is None
    assert parse("   ") is None


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("H", "plain key"),
        ("5", "plain key"),
        ("Ctrl+Hyper+H", "unknown modifier"),
        ("Ctrl+Hype", "unknown key"),
        ("Ctrl+Ctrl+H", "twice"),
        ("Ctrl++H", "empty part"),
        ("Ctrl+", "empty part"),
    ],
)
def test_parse_rejects_unsafe_or_malformed_accelerators(text: str, message: str) -> None:
    with pytest.raises(HotkeyError) as error:
        parse(text)
    assert message in str(error.value)


def test_windows_binding_carries_modifiers_vk_and_no_repeat() -> None:
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None
    modifiers, key = windows_binding(hotkey)
    assert modifiers & MOD_CONTROL
    assert modifiers & MOD_ALT
    assert modifiers & MOD_NOREPEAT
    assert not modifiers & MOD_SHIFT
    assert key == ord("H")


@pytest.mark.parametrize(("text", "code"), [("F1", 0x70), ("F12", 0x7B), ("F24", 0x87)])
def test_function_keys_map_to_their_virtual_codes(text: str, code: int) -> None:
    hotkey = parse(text)
    assert hotkey is not None
    assert virtual_key(hotkey) == code


def test_named_keys_map_to_their_virtual_codes() -> None:
    hotkey = parse("Ctrl+PageDown")
    assert hotkey is not None
    assert virtual_key(hotkey) == 0x22


# ----------------------------------------------------------------- config gate


def test_config_accepts_a_valid_hotkey_and_rejects_an_invalid_one() -> None:
    config = Config.defaults()
    config.set("coach.ask_hotkey", "Ctrl+Alt+H")
    config.require_valid()
    assert config.get("coach.ask_hotkey") == "Ctrl+Alt+H"

    bad = Config.defaults()
    bad.set("coach.ask_hotkey", "Ctrl+NotAKey")
    with pytest.raises(ConfigError) as error:
        bad.require_valid()
    assert "coach.ask_hotkey" in str(error.value)


def test_config_rejects_a_plain_key_as_a_hotkey() -> None:
    config = Config.defaults()
    config.set("coach.ask_hotkey", "H")
    with pytest.raises(ConfigError) as error:
        config.require_valid()
    assert "plain key" in str(error.value)


def test_config_defaults_start_the_coach_and_leave_the_hotkey_off() -> None:
    config = Config.defaults()
    assert config.get("coach.ask_hotkey") == ""
    # The coach is the product: it is on out of the box, and the window switches it off.
    assert config.get("coach.enabled") is True
    # 0 means the coach never stops on its own: only the player or a typed pause ends it.
    assert config.get("coach.max_asks") == 0


# ----------------------------------------------------------------- coordinator


def test_ask_now_is_accepted_and_runs_off_the_caller_thread() -> None:
    asked: list[str] = []
    ask = coordinator(asked)
    result = ask.request("what now?")
    assert result.accepted
    assert result.code == ASK_ACCEPTED
    assert ask.wait_idle(2.0)
    assert asked == ["what now?"]
    assert ask.asks == 1


def test_ask_without_an_attached_window_is_refused() -> None:
    ask = coordinator(attached=False)
    result = ask.request("what now?")
    assert not result.accepted
    assert result.code == ASK_NO_TARGET
    assert "no window attached" in result.reason


def test_a_second_ask_inside_the_debounce_window_is_ignored() -> None:
    clock = ManualClock()
    ask = coordinator(clock=clock, min_interval_s=2.0)
    assert ask.request("one").accepted
    ask.wait_idle(2.0)
    second = ask.request("two")
    assert not second.accepted
    assert second.code == ASK_DEBOUNCED
    clock.advance(2.5)
    assert ask.request("three").accepted
    ask.wait_idle(2.0)


def test_a_second_ask_while_one_is_in_flight_is_refused() -> None:
    release = threading.Event()
    started = threading.Event()

    def slow_ask(question: str) -> None:
        started.set()
        release.wait(5.0)

    ask = AskCoordinator(
        slow_ask,
        attached=lambda: True,
        min_interval_s=0.0,
        clock=ManualClock(),
    )
    assert ask.request("one").accepted
    assert started.wait(2.0)
    busy = ask.request("two")
    assert not busy.accepted
    assert busy.code == ASK_BUSY
    release.set()
    assert ask.wait_idle(2.0)


def test_a_failing_ask_is_recorded_and_does_not_raise() -> None:
    def broken(question: str) -> None:
        raise RuntimeError("provider said no")

    ask = AskCoordinator(broken, attached=lambda: True, min_interval_s=0.0)
    assert ask.request("one").accepted
    assert ask.wait_idle(2.0)
    assert ask.last_error == "provider said no"


# -------------------------------------------------------------- continuous mode


def test_an_online_profile_coaches_with_a_warning_instead_of_a_refusal() -> None:
    mode = ContinuousMode(coordinator(), context="online", threaded=False)
    assert mode.warning() == ONLINE_WARNING
    result = mode.start()
    assert result.accepted
    assert mode.state == RUNNING
    assert "online" in mode.describe()


def test_a_single_player_profile_carries_no_warning() -> None:
    mode = ContinuousMode(coordinator(), context="singleplayer", threaded=False)
    assert mode.warning() == ""


def test_continuous_mode_needs_an_attached_window() -> None:
    mode = ContinuousMode(coordinator(attached=False), threaded=False)
    result = mode.start()
    assert not result.accepted
    assert "no window attached" in result.reason


def test_safe_mode_holds_the_coach_paused_with_its_reason_instead_of_starting_it() -> None:
    # ``safe-mode`` is one of the typed pauses the contract lists with a visible reason, and
    # the only way out is leaving safe mode. Starting the loop and pausing it afterwards
    # would run the coach for the time it takes to notice, so the pause is the first state.
    asked: list[str] = []
    clock = ManualClock()
    mode = ContinuousMode(
        coordinator(asked, clock=clock), clock=clock, threaded=False, safe_mode=True
    )

    result = mode.start()

    assert not result.accepted
    assert "safe mode" in result.reason
    assert mode.state == PAUSED
    assert mode.reason == "safe-mode"
    assert mode.display == "paused"
    assert mode.describe().startswith("paused: safe-mode")
    # Nothing is captured and nothing is asked while it is held.
    for _ in range(5):
        clock.advance(30)
        assert not mode.tick().accepted
    assert asked == []
    # The switch cannot lift it: leave safe mode instead.
    assert mode.resume().state == PAUSED
    assert mode.reason == "safe-mode"
    assert not mode.tick().accepted
    assert asked == []


def test_leaving_safe_mode_is_what_releases_the_coach() -> None:
    asked: list[str] = []
    clock = ManualClock()
    # A new controller is built when the configuration is saved, which is what leaving safe
    # mode does: the same loop starts normally once the flag is off.
    clock.advance(4)
    mode = ContinuousMode(coordinator(asked, clock=clock), clock=clock, threaded=False)
    assert mode.start().accepted
    assert mode.state == RUNNING
    assert mode.tick().accepted
    mode.coordinator.wait_idle(2.0)
    assert asked == [COACH_QUESTION]


def test_continuous_mode_asks_on_the_interval_and_stops_at_the_cap() -> None:
    asked: list[str] = []
    clock = ManualClock()
    ask = coordinator(asked, clock=clock, min_interval_s=2.0)
    mode = ContinuousMode(ask, interval_s=30, max_asks=2, clock=clock, threaded=False)

    assert mode.start("what now?").accepted
    assert mode.state == RUNNING
    assert mode.tick().accepted  # the first ask is immediate
    ask.wait_idle(2.0)
    assert len(asked) == 1

    clock.advance(10)
    early = mode.tick()
    assert not early.accepted
    assert "next ask" in early.reason

    clock.advance(25)
    assert mode.tick().accepted
    ask.wait_idle(2.0)
    assert len(asked) == 2

    clock.advance(31)
    stopped = mode.tick()
    assert not stopped.accepted
    assert mode.state == STOPPED
    assert "2 advice" in mode.reason


def test_each_tick_asks_the_coaching_question_not_the_last_one() -> None:
    """The loop must move with the screen, not replay the same sentence."""
    asked: list[str] = []
    clock = ManualClock()
    ask = coordinator(asked, clock=clock, min_interval_s=0.0)
    mode = ContinuousMode(ask, interval_s=30, clock=clock, threaded=False)

    assert mode.start("").accepted
    assert mode.tick().accepted
    ask.wait_idle(2.0)
    assert asked == [COACH_QUESTION]


def test_the_players_focus_rides_along_with_the_coaching_question() -> None:
    asked: list[str] = []
    mode = ContinuousMode(coordinator(asked, min_interval_s=0.0), interval_s=30, threaded=False)
    assert mode.start("  how do I\n finish the race?  ").accepted
    question = mode.question()
    assert question.startswith(COACH_QUESTION)
    assert "how do I finish the race?" in question


def test_continuous_mode_stops_on_the_first_error() -> None:
    calls = {"count": 0}

    def failing(question: str) -> None:
        calls["count"] += 1
        raise RuntimeError("gateway down")

    clock = ManualClock()
    ask = AskCoordinator(failing, attached=lambda: True, min_interval_s=0.0, clock=clock)
    mode = ContinuousMode(ask, interval_s=30, clock=clock, stop_on_error=True, threaded=False)

    assert mode.start().accepted
    assert mode.tick().accepted
    ask.wait_idle(2.0)
    clock.advance(31)
    mode.tick()
    ask.wait_idle(2.0)
    assert mode.state == STOPPED
    assert "gateway down" in mode.reason
    assert calls["count"] == 1


def test_continuous_mode_keeps_running_after_an_error_when_asked_to() -> None:
    def failing(question: str) -> None:
        raise RuntimeError("transient")

    clock = ManualClock()
    ask = AskCoordinator(failing, attached=lambda: True, min_interval_s=0.0, clock=clock)
    mode = ContinuousMode(ask, interval_s=30, clock=clock, stop_on_error=False, threaded=False)

    mode.start()
    mode.tick()
    ask.wait_idle(2.0)
    # The failure is a typed pause with a retry, never an exception in the loop and never a
    # silent stop: the reason is visible and the loop resumes by itself.
    mode.tick()
    assert mode.state == PAUSED
    assert "provider unreachable" in mode.reason
    clock.advance(31)
    assert mode.tick().accepted
    ask.wait_idle(2.0)
    assert mode.state == RUNNING


def test_continuous_mode_pauses_resumes_and_stops() -> None:
    asked: list[str] = []
    clock = ManualClock()
    ask = coordinator(asked, clock=clock, min_interval_s=0.0)
    mode = ContinuousMode(ask, interval_s=30, clock=clock, threaded=False)

    mode.start("go")
    mode.tick()
    ask.wait_idle(2.0)
    assert mode.pause().state == PAUSED
    clock.advance(60)
    paused = mode.tick()
    assert not paused.accepted
    assert "paused" in paused.reason

    assert mode.resume().state == RUNNING
    assert mode.tick().accepted
    ask.wait_idle(2.0)
    assert mode.stop().state == STOPPED
    assert mode.reason == "stopped by the user"


def test_continuous_mode_stops_when_the_window_goes_away() -> None:
    state = {"attached": True}
    asked: list[str] = []
    clock = ManualClock()
    ask = AskCoordinator(
        lambda question: asked.append(question),
        attached=lambda: state["attached"],
        min_interval_s=0.0,
        clock=clock,
    )
    mode = ContinuousMode(ask, interval_s=30, clock=clock, threaded=False)
    mode.start()
    state["attached"] = False
    clock.advance(1)
    result = mode.tick()
    assert result.code == ASK_NO_TARGET
    # Target lost is a typed pause with a reason, not the end of the coach: re-attaching
    # resumes it and nothing is captured while it is paused.
    assert mode.state == PAUSED
    assert "target lost" in mode.reason
    clock.advance(60)
    assert not mode.tick().accepted
    assert mode.state == PAUSED
    assert asked == []

    state["attached"] = True
    clock.advance(1)
    result = mode.tick()
    ask.wait_idle(2.0)
    assert result.accepted
    assert mode.state == RUNNING
    assert len(asked) == 1


def test_the_threaded_timer_asks_once_and_stops_cleanly() -> None:
    asked: list[str] = []
    mode = ContinuousMode(coordinator(asked, min_interval_s=0.0), interval_s=600)
    assert mode.start("what now?").accepted
    deadline = threading.Event()
    for _ in range(100):
        if asked:
            break
        deadline.wait(0.02)
    assert len(asked) == 1
    assert asked[0].startswith(COACH_QUESTION)
    assert "what now?" in asked[0]
    assert mode.stop().state == STOPPED


# ------------------------------------------------------------- trigger wiring


def test_controller_binds_and_releases_the_hotkey() -> None:
    asked: list[str] = []
    config = make_config(coach__ask_hotkey="Ctrl+Alt+H", coach__ask_min_interval_s=0)
    recorder = RecordingHotkey()
    controller = TriggerController(
        config, asked.append, attached=lambda: True, hotkey_backend=recorder
    )

    message = controller.start()
    assert "hotkey bound" in message
    assert recorder.bound is not None
    assert recorder.bound.text == "Ctrl+Alt+H"
    recorder.callback()
    assert controller.coordinator.wait_idle(2.0)
    assert asked == [""]

    controller.close()
    assert recorder.bound is None
    assert recorder.unbound >= 1


def test_controller_survives_a_backend_that_refuses_the_hotkey() -> None:
    asked: list[str] = []
    config = make_config(coach__ask_hotkey="F9")
    controller = TriggerController(
        config,
        asked.append,
        attached=lambda: True,
        hotkey_backend=RecordingHotkey(failure="already taken"),
    )
    assert "refused" in controller.bind_hotkey()
    assert "already taken" in controller.hotkey_error
    assert controller.ask_now("still works").accepted
    assert controller.coordinator.wait_idle(2.0)
    assert asked == ["still works"]


def test_controller_reports_an_invalid_hotkey_without_breaking_ask_now() -> None:
    asked: list[str] = []
    config = Config.defaults()  # valid on its own, mutated to exercise the guard
    config.data["coach"]["ask_hotkey"] = "Ctrl+Nope"
    controller = TriggerController(
        config, asked.append, attached=lambda: True, hotkey_backend=RecordingHotkey()
    )
    assert controller.hotkey is None
    assert "unknown key" in controller.hotkey_error
    assert "refused" in controller.bind_hotkey()
    assert controller.ask_now("q").accepted
    assert controller.coordinator.wait_idle(2.0)


def test_controller_starts_continuous_mode_only_when_enabled() -> None:
    asked: list[str] = []
    config = make_config(coach__enabled=True, coach__ask_min_interval_s=0)
    controller = TriggerController(
        config, asked.append, attached=lambda: True, hotkey_backend=RecordingHotkey()
    )
    assert controller.start().startswith("no hotkey configured")
    assert controller.continuous.state == RUNNING
    controller.close()
    assert controller.continuous.state == STOPPED


def test_stopping_the_loop_joins_its_thread_and_can_hold_again() -> None:
    """``close()`` returns only once the timer stopped looking at the screen.

    The window closes from the UI thread; a loop left mid-tick ran a capture call after
    the window was gone and crashed the Windows runner in an access violation outside the
    test that owned the window. The join also leaves no stale thread behind, so a later
    ``hold()`` (safe mode) finds none and starts a fresh one.
    """
    config = make_config(coach__enabled=True, coach__ask_min_interval_s=0)
    ticked = threading.Event()
    controller = TriggerController(
        config,
        lambda question: None,
        attached=lambda: True,
        hotkey_backend=RecordingHotkey(),
        stop_hotkey_backend=RecordingHotkey(),
        probe=lambda: ticked.set() or None,
    )
    assert "continuous mode started" in controller.start()
    assert ticked.wait(2.0), "the loop never ticked"
    controller.close()
    assert [t for t in threading.enumerate() if t.name == "coachhud-continuous"] == []
    assert controller.continuous.state == STOPPED
    assert controller.continuous._thread is None
    # A held loop after a stop must own a thread again, or resuming would never tick.
    assert controller.continuous.hold("safe-mode").state == PAUSED
    live = [t for t in threading.enumerate() if t.name == "coachhud-continuous" and t.is_alive()]
    assert len(live) == 1
    controller.close()
    assert [t for t in threading.enumerate() if t.name == "coachhud-continuous"] == []


def test_controller_on_an_online_profile_runs_the_coach_and_warns() -> None:
    config = make_config(profiles__default__context="online", coach__enabled=True)
    controller = TriggerController(config, lambda question: None, attached=lambda: True)
    # The profile no longer switches the coach off; the window shows the risk instead.
    assert config.effective().get("coach.enabled") is True
    assert controller.continuous.refusal() == ""
    assert controller.continuous.warning() == ONLINE_WARNING
    assert controller.continuous.start("").accepted
    controller.close()


def test_the_default_attachment_probe_follows_the_stored_identity() -> None:
    config = make_config(coach__ask_min_interval_s=0)
    controller = TriggerController(config, lambda question: None)
    assert not controller.ask_now("nobody there").accepted
    config.set("capture.target_process", "fakegame")
    attached = TriggerController(config, lambda question: None)
    assert attached.continuous.refusal() == ""


def test_controller_status_and_description_are_printable() -> None:
    config = make_config(coach__ask_hotkey="F8", coach__enabled=True)
    controller = TriggerController(
        config,
        lambda question: None,
        attached=lambda: True,
        hotkey_backend=RecordingHotkey(available=True),
    )
    status = controller.status()
    assert status["ask"].startswith("Ask now button")
    assert "F8" in status["hotkey"]
    assert "recording" in status["hotkey"]
    assert "armed" in status["continuous"]
    assert "off" not in status["continuous"]
    line = describe_triggers(config)
    assert "Ask now button" in line
    assert "F8" in line
    assert "singleplayer" in line


def test_the_trigger_summary_calls_the_coach_armed_and_agrees_with_the_doctor() -> None:
    """The main feature is armed by default, so a summary may never call it off.

    ``--triggers`` builds a controller and never starts it, so the OFF state used to read
    ``off (profile singleplayer)`` while ``--doctor`` printed ``on (coaching loop)``: two
    surfaces answering the same question with opposite answers. Both say armed now.
    """
    config = Config.defaults()
    controller = TriggerController(config, lambda question: None, attached=lambda: True)
    continuous = controller.status()["continuous"]
    assert "armed" in continuous
    assert "off" not in continuous
    assert "waits for an attached window" in continuous
    assert "singleplayer" in continuous
    # The same question asked by ``--doctor``: the two lines cannot disagree again.
    assert "on (coaching loop)" in describe_triggers(config)


def test_the_trigger_summary_prints_every_pacing_guard_the_loop_obeys() -> None:
    """The summary is where an operator checks the cadence, so every cap belongs on it.

    Tick, cooldown and change threshold were printed while the per-minute and per-hour
    caps, the frames-per-minute ceiling and the stuck detection were not, which left half
    the pacing clause unverifiable from the CLI short of editing the TOML and hoping.
    """
    line = describe_triggers(Config.defaults())
    assert "6/min and 60/h advice caps" in line
    assert "6 frame(s)/min to the model" in line
    assert "stuck after 90s" in line
    assert "debounce 2 tick(s)" in line

    tuned = Config.defaults()
    tuned.set("coach.advice_per_minute", 3)
    tuned.set("coach.advice_per_hour", 20)
    tuned.set("coach.frames_per_minute", 2)
    tuned.set("coach.stuck_after_s", 150)
    tuned.set("coach.debounce_ticks", 3)
    tuned_line = describe_triggers(tuned)
    assert "3/min and 20/h advice caps" in tuned_line
    assert "2 frame(s)/min to the model" in tuned_line
    assert "stuck after 150s" in tuned_line
    assert "debounce 3 tick(s)" in tuned_line

    # The other surface that answers "what will the loop do" is the --triggers table, and
    # it prints the same fragment: one helper, so the two can never disagree.
    rows = TriggerController(tuned, lambda question: None, attached=lambda: True).status()
    assert rows["guards"] == (
        "change threshold 0.02, debounce 3 tick(s), 3/min and 20/h advice caps, "
        "2 frame(s)/min to the model, stuck after 150s"
    )


def test_the_triggers_line_names_the_safe_mode_pause_instead_of_the_player(capsys) -> None:
    """``--triggers`` builds the loop and never starts it, so safe mode used to read as a switch.

    The window says ``Paused: safe-mode`` and ``--doctor`` says the same; the third surface
    that answers this question is ``--triggers``, and it has to answer it the same way.
    """
    from coachhud.cli import _print_triggers

    config = Config.defaults()
    config.set("app.safe_mode", True)
    assert _print_triggers(config.effective()) == 0
    printed = capsys.readouterr().out
    continuous = next(line for line in printed.splitlines() if line.startswith("continuous"))
    assert "paused: safe-mode" in continuous
    assert "switched off by the player" not in continuous
    # One line, one reason: the refusal that produces the state is not repeated underneath.
    assert "note:" not in printed

    plain = Config.defaults()
    plain.set("coach.enabled", False)
    _print_triggers(plain)
    plain_printed = capsys.readouterr().out
    assert "switched off by the player" in next(
        line for line in plain_printed.splitlines() if line.startswith("continuous")
    )


def test_a_pause_remembered_on_the_profile_is_named_instead_of_armed(capsys) -> None:
    """A pause is stored per profile and the window honours it before arming.

    ``--triggers`` and ``--doctor`` used to answer "armed, waits for an attached window"
    about a coach the app keeps paused, which promises a start that never comes: the
    reason the loop is waiting is the player's own pause, and it has to be on screen.
    """
    from coachhud.cli import _print_triggers
    from coachhud.triggers import describe_triggers

    config = Config.defaults()
    config.set("coach.paused_profiles", [config.active_profile])

    assert _print_triggers(config) == 0
    printed = capsys.readouterr().out
    continuous = next(line for line in printed.splitlines() if line.startswith("continuous"))
    assert "paused: user paused" in continuous
    assert "armed" not in continuous
    # The sentence says how it ends, because "paused" alone leaves the player looking.
    assert "until you press Start" in continuous

    doctor_line = describe_triggers(config, attached=lambda: False)
    assert "paused: user paused" in doctor_line
    assert "on (coaching loop)" not in doctor_line
    # A disabled coach keeps its own reason: the pause list is not what switched it off.
    off = Config.defaults()
    off.set("coach.enabled", False)
    off.set("coach.paused_profiles", [off.active_profile])
    assert "switched off by the player" in describe_triggers(off)


def test_a_switched_off_config_says_so_instead_of_armed() -> None:
    config = Config.defaults()
    config.set("coach.enabled", False)
    controller = TriggerController(config, lambda question: None, attached=lambda: True)
    continuous = controller.status()["continuous"]
    assert "switched off by the player" in continuous
    assert "armed" not in continuous


def test_a_readable_trigger_summary_never_reports_a_cap_of_zero_asks() -> None:
    controller = TriggerController(Config.defaults(), lambda question: None, attached=lambda: True)
    interval = controller.status()["interval"]
    assert "no ask cap" in interval
    assert "max 0" not in interval


# -------------------------------------------------------------- stop hotkey


def test_the_stop_accelerator_silences_the_voice_on_its_own_backend() -> None:
    config = make_config(coach__stop_hotkey="Ctrl+Alt+S")
    ask_backend = RecordingHotkey()
    stop_backend = RecordingHotkey()
    stopped: list[int] = []
    controller = TriggerController(
        config,
        lambda question: None,
        attached=lambda: True,
        hotkey_backend=ask_backend,
        stop_hotkey_backend=stop_backend,
        stop_voice=lambda: stopped.append(1),
    )

    message = controller.start()
    assert "stop hotkey bound" in message
    # Two accelerators, two registrations: the ask one is empty here, so only the stop
    # one is registered, and pressing it cuts the voice without opening a request.
    assert ask_backend.bound is None
    assert stop_backend.bound is not None
    assert stop_backend.bound.text == "Ctrl+Alt+S"
    stop_backend.callback()
    assert stopped == [1]
    assert controller.stop_hotkey_state()["state"] == "bound"

    controller.close()
    assert stop_backend.bound is None
    assert stop_backend.unbound >= 1


def test_no_stop_hotkey_means_the_stop_control_only() -> None:
    config = make_config(coach__ask_hotkey="Ctrl+Alt+H")
    stop_backend = RecordingHotkey()
    controller = TriggerController(
        config,
        lambda question: None,
        attached=lambda: True,
        hotkey_backend=RecordingHotkey(),
        stop_hotkey_backend=stop_backend,
        stop_voice=lambda: None,
    )
    assert "no stop hotkey configured" in controller.start()
    assert stop_backend.bound is None
    assert controller.stop_hotkey_state()["state"] == "none"
    assert "none configured" in controller.status()["stop_hotkey"]
    controller.close()


def test_an_invalid_stop_hotkey_is_reported_and_ask_now_still_works() -> None:
    config = Config.defaults()
    config.data["coach"]["stop_hotkey"] = "Ctrl+Nope"
    stop_backend = RecordingHotkey()
    controller = TriggerController(
        config,
        lambda question: None,
        attached=lambda: True,
        hotkey_backend=RecordingHotkey(),
        stop_hotkey_backend=stop_backend,
        stop_voice=lambda: None,
    )
    assert controller.stop_hotkey is None
    assert "unknown key" in controller.stop_hotkey_error
    assert "refused" in controller.bind_stop_hotkey()
    assert controller.stop_hotkey_state()["state"] == "invalid"
    assert controller.ask_now("still here").accepted


def test_a_stop_hotkey_without_a_voice_channel_binds_nothing() -> None:
    config = make_config(coach__stop_hotkey="F10")
    stop_backend = RecordingHotkey()
    controller = TriggerController(
        config,
        lambda question: None,
        attached=lambda: True,
        hotkey_backend=RecordingHotkey(),
        stop_hotkey_backend=stop_backend,
    )
    assert "no voice channel" in controller.bind_stop_hotkey()
    assert stop_backend.bound is None
    assert controller.stop_hotkey_state()["state"] == "unavailable"


def test_the_doctor_line_names_the_stop_accelerator() -> None:
    config = make_config(coach__stop_hotkey="Ctrl+Alt+S")
    line = describe_triggers(config)
    assert "stop hotkey: Ctrl+Alt+S" in line
    assert "stop hotkey: none configured" in describe_triggers(Config.defaults())


# ------------------------------------------------------------------- backends


def test_null_backend_explains_why_it_cannot_bind() -> None:
    backend = NullHotkeyBackend("no backend here")
    assert backend.available() is False
    hotkey = parse("F9")
    assert hotkey is not None
    with pytest.raises(HotkeyError) as error:
        backend.bind(hotkey, lambda: None)
    assert "no backend here" in str(error.value)
    backend.unbind()
    assert backend.describe() == "no backend here"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows always has a backend")
def test_without_a_graphical_session_the_fallback_backend_says_what_to_do(monkeypatch) -> None:
    # A bare SSH login has no display and no session bus, so there is nothing to bind on: the
    # backend says so instead of pretending, and the button is the trigger.
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    backend = create_hotkey_backend()
    assert backend.available() is False
    assert "Ask now is the trigger" in backend.describe()


def test_a_profile_cadence_override_reaches_the_status_and_the_doctor_line() -> None:
    """The two surfaces an operator reads print the active profile's own cadence."""
    config = Config.defaults()
    config.set("profiles.arpg.coach.tick_interval_s", 2)
    config.set("profiles.arpg.coach.max_asks", 9)
    config.set("profiles.arpg.coach.advice_min_gap_s", 20)
    config.set("profiles.arpg.coach.change_threshold", 0.1)
    config.activate_profile("arpg")
    line = describe_triggers(config)
    assert "2s, cap 9 advice" in line
    assert "change threshold 0.1" in line
    assert "min gap 20s" in line
    controller = TriggerController(config, lambda question: None, attached=lambda: True)
    assert controller.status()["interval"].startswith("2s, cap 9 asks")
    assert "change threshold 0.1" in controller.status()["guards"]
    assert controller.continuous.interval_s == 2
    assert controller.continuous.max_asks == 9


def test_two_profiles_pace_the_same_loop_differently_on_a_fake_clock() -> None:
    """Racing every 2 s, a board every 4 s: the profile layer decides the cadence."""
    config = Config.defaults()
    config.set("coach.ask_min_interval_s", 0)
    config.set("profiles.arpg.coach.tick_interval_s", 2)

    def asked_times(profile: str) -> list[float]:
        config.activate_profile(profile)
        clock = ManualClock()
        asked: list[float] = []

        def ask(question: str) -> None:
            asked.append(clock())

        controller = TriggerController(
            config, ask, attached=lambda: True, clock=clock, threaded=False
        )
        assert controller.continuous.start("focus").accepted
        for _ in range(5):
            controller.continuous.tick()
            controller.coordinator.wait_idle(2.0)
            clock.advance(1)
        return asked

    assert asked_times("arpg") == [1000.0, 1002.0, 1004.0]
    assert asked_times("default") == [1000.0, 1004.0]
