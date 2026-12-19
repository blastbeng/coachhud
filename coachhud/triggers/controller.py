"""The coach: ask now, the optional hotkey and the continuous coaching loop.

Triggers decide *when* the model looks at the screen. They never decide what it
answers and they never touch the game: no input is synthesised, no keyboard is
observed.

The rules this module enforces, in one place:

* The continuous loop *is* the product: it is on by default, on every profile,
  and the player switches it off from the main window when they want quiet.
* It needs an attached window, never ticks while a request is in flight, stops
  after a bounded number of asks, and stops on the first error.
* Each tick asks a coaching question rather than replaying the last one verbatim,
  so the advice moves with the screen instead of echoing itself.
* *Ask now* is a click and always available; a hotkey is only an accelerator.
* One request in flight at a time, and a minimum spacing between two asks, so a
  double click or a bouncing key cannot spend tokens twice.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from coachhud.prompts import MODE_COACH
from coachhud.triggers.hotkey import (
    STOP_LABEL,
    Hotkey,
    HotkeyBackend,
    HotkeyError,
    create_hotkey_backend,
    parse,
)
from coachhud.triggers.policy import (
    PAUSE_PROVIDER,
    PAUSE_SAFE_MODE,
    PAUSE_TARGET_LOST,
    PAUSE_USER,
    CoachingPolicy,
    pause_reason_for_error,
    pause_reason_for_exception,
)
from coachhud.triggers.tracker import fact_evidence, fact_key, fact_value

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.capture.base import Frame
    from coachhud.config import Config

SOURCE_BUTTON = "button"
SOURCE_HOTKEY = "hotkey"
SOURCE_CONTINUOUS = "continuous"

#: A request was accepted and is running.
ASK_ACCEPTED = "accepted"
#: No window is attached: ask nothing, show nothing.
ASK_NO_TARGET = "no_target"
#: A second ask arrived too soon after the previous one.
ASK_DEBOUNCED = "debounced"
#: A request is still in flight.
ASK_BUSY = "busy"
#: The trigger is disabled for this profile or configuration.
ASK_REFUSED = "refused"

OFF = "off"
RUNNING = "running"
PAUSED = "paused"
STOPPED = "stopped"

MIN_INTERVAL_S = 1
MAX_INTERVAL_S = 600

#: What the guard, the refusal and the log say when safe mode holds the coach.
SAFE_MODE_HELD = "safe-mode: the coach is paused until safe mode is off"


def paused_by_player(config: Config) -> bool:
    """Return True when the player paused the coach on the profile in use.

    A pause belongs to the profile it was made on (``coach.paused_profiles``) and the
    window honours it before arming. A CLI that ignored it would promise a start that
    never comes, which is the same lie as blaming the player for a safe-mode pause.
    """
    stored = config.get("coach.paused_profiles") or []
    names = [str(name) for name in stored] if isinstance(stored, (list, tuple)) else []
    return config.active_profile in names


def _coach_value(config: Config, key: str, default: Any = None) -> Any:
    """Read one coaching setting: the profile override wins, then the global value."""
    reader = getattr(config, "coach_value", None)
    if callable(reader):
        return reader(key, default)
    return config.get(f"coach.{key}", default)


#: The online-profile warning: continuous coaching stays available there, but the
#: player is told what it costs them in a live match, once, and owns the decision.
ONLINE_WARNING = (
    "this profile is marked online: continuous coaching keeps reading the screen during a "
    "live match — the app never plays for you, and the game's terms remain your responsibility"
)

#: What one tick asks. It is deliberately not the question the player typed: the
#: point of the loop is what the screen shows *now* plus what was already advised.
COACH_QUESTION = (
    "You are the player's coach and you are watching this window continuously. Look at the "
    "screen now and give the single next thing the player should do. Build on the advice "
    "already given in the recent history: never repeat it word for word, and if the "
    "situation has not changed say in one short line which checkpoint is still open "
    "instead of restating the same plan."
)


def _identity_attached(config: Config) -> Callable[[], bool]:
    """Return a probe that reads the stored window identity, importing lazily."""
    from coachhud.capture.identity import Identity

    return lambda: not Identity.from_config(config).empty


@dataclass(frozen=True)
class AskResult:
    """What happened to one ask request."""

    accepted: bool
    code: str
    reason: str
    source: str = SOURCE_BUTTON

    @property
    def ok(self) -> bool:
        """Return True when the request was accepted."""
        return self.accepted


@dataclass(frozen=True)
class ContinuousStatus:
    """The state of continuous mode, as the UI and the log report it.

    ``state`` is the timer's own state (running, paused, stopped, off) and ``display`` is the
    coaching state the player sees: ``armed / observing / thinking / advising / paused``, with
    the typed reason in ``reason``. They differ on purpose — a paused timer that is really
    observing a static screen is not the same thing as a user pause, and the window says so.
    """

    state: str
    asks: int
    max_asks: int
    reason: str = ""
    display: str = ""
    change: float = 0.0
    suppressed: int = 0
    dropped: int = 0
    last_advice: str = ""

    @property
    def running(self) -> bool:
        """Return True while the timer is armed or ticking."""
        return self.state in {RUNNING, PAUSED}

    @property
    def coaching(self) -> str:
        """Return the coaching state, falling back to the timer state for old callers."""
        return self.display or self.state


class AskCoordinator:
    """Runs one ask at a time, off the caller's thread, with debouncing."""

    def __init__(
        self,
        ask: Callable[[str], Any],
        *,
        attached: Callable[[], bool],
        min_interval_s: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
        observer: Callable[..., Any] | None = None,
    ) -> None:
        self._ask = ask
        self._attached = attached
        self._min_interval = max(0.0, float(min_interval_s))
        self._clock = clock
        #: Where a fact the tracker established is handed over: the pipeline's own store.
        #: The loop never writes learning itself, so a bare test or a replay without a
        #: store simply records nothing.
        self._observer = observer
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._last_ask = 0.0
        self._asks = 0
        self._last_error = ""
        self._last_result: AskResult | None = None
        self._last_text = ""
        self._last_ok = False
        #: What the model read on the frame the last request carried. The tick that follows
        #: takes it once and hands it to the policy, so the reading belongs to the frame it
        #: described rather than to the next one.
        self._seen: tuple[str, str] | None = None

    @property
    def attached(self) -> Callable[[], bool]:
        """Return the attachment probe this coordinator uses."""
        return self._attached

    @property
    def busy(self) -> bool:
        """Return True while one ask is running."""
        thread = self._thread
        return thread is not None and thread.is_alive()

    @property
    def asks(self) -> int:
        """Return how many asks were accepted since construction."""
        return self._asks

    @property
    def last_error(self) -> str:
        """Return the error of the last failed ask, empty when it succeeded."""
        return self._last_error

    @property
    def last_result(self) -> AskResult | None:
        """Return the most recent result, accepted or refused."""
        return self._last_result

    @property
    def last_text(self) -> str:
        """Return the answer text of the last completed ask, empty for a failure."""
        return self._last_text

    @property
    def last_ok(self) -> bool:
        """Return True when the most recent completed ask returned without raising."""
        return self._last_ok

    def take_seen(self) -> tuple[str, str] | None:
        """Take the reading of the last answered frame, once, or None when there is none.

        The loop calls this at the start of a tick: the scene label and the visible text the
        model reported for the previous frame are attached to that frame's slot in the window,
        which is what lets the next prompt compare "now" with "before" instead of starting from
        a percentage of changed pixels. Taking it clears it, so the same reading is never
        attached to two different frames.
        """
        with self._lock:
            seen, self._seen = self._seen, None
            return seen

    def note_observed(self, key: str, value: str, *, evidence: str = "") -> bool:
        """Hand a fact the tracker established to the learned store; True when it went out.

        The loop owns the tracker and the pipeline owns the fact store, and this is the one
        place they meet: a region that kept its identity across ticks becomes an
        ``observed-by-app`` fact. Without an observer — a bare test, a replay with no store —
        nothing is recorded and nothing raises, because learning never blocks advice.
        """
        observer = self._observer
        if observer is None:
            return False
        try:
            observer(key, value, evidence=evidence)
        except Exception:  # a fact store that cannot write is a warning, never a pause
            return False
        return True

    def request(self, question: str = "", source: str = SOURCE_BUTTON, **options: Any) -> AskResult:
        """Ask the model now, or say why the request was refused.

        ``options`` are forwarded untouched to the ask callable, which is how a coaching
        tick hands over the frame it just judged and the dedupe gate: one pipeline, one
        contract, no second path for the loop.
        """
        if not self._attached():
            return self._remember(
                AskResult(False, ASK_NO_TARGET, "no window attached: pick one first", source)
            )

        now = self._clock()
        if self._asks and now - self._last_ask < self._min_interval:
            wait = self._min_interval - (now - self._last_ask)
            return self._remember(
                AskResult(
                    False,
                    ASK_DEBOUNCED,
                    f"ignored: wait {wait:.1f}s between two asks",
                    source,
                )
            )

        with self._lock:
            if self.busy:
                return self._remember(
                    AskResult(False, ASK_BUSY, "a request is already in flight", source)
                )
            self._last_error = ""
            self._last_ok = False
            self._last_ask = now
            self._asks += 1
            self._thread = threading.Thread(
                target=self._run,
                args=(question,),
                kwargs=dict(options),
                name="coachhud-ask",
                daemon=True,
            )
            self._thread.start()

        return self._remember(AskResult(True, ASK_ACCEPTED, f"asked via {source}", source))

    def _remember(self, result: AskResult) -> AskResult:
        self._last_result = result
        return result

    def _run(self, question: str, **options: Any) -> None:
        try:
            result = self._ask(question, **options)
        except Exception as exc:  # the ask callable is the app's, not ours
            self._last_text = ""
            self._last_ok = False
            self._last_error = str(exc) or exc.__class__.__name__
            return
        text = getattr(result, "text", None)
        self._last_text = str(text) if text is not None else str(result or "")
        self._last_ok = True
        seen = getattr(result, "seen", None)
        if seen is not None and not getattr(seen, "empty", True):
            with self._lock:
                self._seen = (str(getattr(seen, "scene", "")), str(getattr(seen, "text", "")))

    def clear_error(self) -> None:
        """Forget the last failure, so the next guard check does not act on it twice."""
        self._last_error = ""

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Wait for the running ask to finish; return False on timeout."""
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()


class ContinuousMode:
    """Coach the player on a timer, only inside the guards this product promises.

    The timer is not an autopilot: it looks at the screen again, asks the model what to
    do next, never presses a key, and stops the moment a guard is violated. The question
    the player typed is kept as an extra focus, never as the only thing the coach reads.
    """

    def __init__(
        self,
        coordinator: AskCoordinator,
        *,
        interval_s: float = 4,
        max_asks: int = 0,
        stop_on_error: bool = False,
        context: str = "singleplayer",
        clock: Callable[[], float] = time.monotonic,
        threaded: bool = True,
        probe: Callable[[], Frame | None] | None = None,
        policy: CoachingPolicy | None = None,
        backoff_s: float = 2.0,
        armed: bool = True,
        safe_mode: bool = False,
        paused_by_player: bool = False,
        ocr: Callable[[Any], Any] | None = None,
    ) -> None:
        self.coordinator = coordinator
        # Optional local OCR pass: reads the frame's text before the request so the
        # observation carries it. A failure disables the pass, never the loop.
        self.ocr = ocr
        # Armed is the configuration, running is the loop: the coach is armed on every
        # profile by default, so "not started yet" must never read as "off".
        self.armed = bool(armed)
        # The pause the player made on this profile, remembered in the file: the loop has
        # not started yet, and "waits for an attached window" would be a start it never does.
        self.paused_by_player = bool(paused_by_player)
        # Safe mode is a typed pause with a visible reason, not a loop that starts and
        # refuses later: it holds the coach from the first tick and only leaving safe mode
        # can release it (docs/coaching: "how it ends — leave safe mode").
        self.safe_mode = bool(safe_mode)
        self.interval_s = max(MIN_INTERVAL_S, min(MAX_INTERVAL_S, int(interval_s)))
        # 0 means "never stop on its own": the loop is the product, and only the player (or
        # a typed automatic pause) may end it. A positive value is the player's explicit cap.
        self.max_asks = max(0, int(max_asks))
        self.stop_on_error = stop_on_error
        self.context = context
        # ``threaded=False`` leaves the ticking to the caller: the self-test and the replay
        # harness use it to assert the guards against a fake clock instead of a wall timer.
        self.threaded = threaded
        self.probe = probe
        self.policy = policy or (CoachingPolicy(clock=clock) if probe is not None else None)
        self.backoff_s = max(0.5, float(backoff_s))
        self._clock = clock
        self._lock = threading.Lock()
        self._state = OFF
        self._reason = ""
        self._asks = 0
        self._next_at = 0.0
        self._question = ""
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._failures = 0
        self._retry_at = 0.0

    @property
    def state(self) -> str:
        """Return off, running, paused or stopped."""
        return self._state

    @property
    def reason(self) -> str:
        """Return why continuous mode is not running, empty when it is."""
        return self._reason

    def refusal(self) -> str:
        """Return the reason continuous mode cannot start here, or an empty string."""
        if self.safe_mode:
            return SAFE_MODE_HELD
        if not self.coordinator.attached():
            return "no window attached: pick one first"
        return ""

    def warning(self) -> str:
        """Return the risk sentence this profile deserves, or an empty string.

        An ``online`` profile runs the coach like any other — the player owns the
        decision — but the window says what a live match makes of it.
        """
        return ONLINE_WARNING if self.context == "online" else ""

    def question(self) -> str:
        """Return what the next tick asks: the coaching question, plus any focus."""
        focus = " ".join(self._question.split())
        if not focus:
            return COACH_QUESTION
        return f"{COACH_QUESTION}\n\nThe player also wants you to focus on: {focus}"

    def start(self, question: str = "") -> AskResult:
        """Arm the timer; the first ask happens on the next tick."""
        if self.safe_mode:
            # The loop exists and is paused with its reason, so the indicator says
            # "paused (safe-mode)" instead of pretending the coach was never wanted.
            self.hold(PAUSE_SAFE_MODE)
            return AskResult(False, ASK_REFUSED, SAFE_MODE_HELD, SOURCE_CONTINUOUS)
        reason = self.refusal()
        if reason:
            with self._lock:
                self._reason = reason
            return AskResult(False, ASK_REFUSED, reason, SOURCE_CONTINUOUS)

        with self._lock:
            if self._state in {RUNNING, PAUSED}:
                return AskResult(
                    False, ASK_REFUSED, "continuous mode is already running", SOURCE_CONTINUOUS
                )
            self._state = RUNNING
            self._reason = ""
            self._asks = 0
            self._failures = 0
            self._retry_at = 0.0
            self._question = question
            self._next_at = self._clock()
            self._stop.clear()
            if self.policy is not None:
                self.policy.resume()
            if self.threaded:
                self._thread = threading.Thread(
                    target=self._loop, name="coachhud-continuous", daemon=True
                )
                self._thread.start()
        return AskResult(True, ASK_ACCEPTED, "continuous mode started", SOURCE_CONTINUOUS)

    def pause(self, reason: str = PAUSE_USER) -> ContinuousStatus:
        """Pause the loop with a typed reason the indicator shows.

        One control stops the ticks, nothing is captured and no request is made until the
        player resumes; the reason is part of the state, so a pause never looks like a crash
        and never leaves a stale "thinking".
        """
        self._pause(reason)
        return self.status()

    def hold(self, reason: str) -> ContinuousStatus:
        """Start the timer in a typed pause: armed, visible, silent until its cause ends.

        Safe mode is the case this exists for. Starting the loop and pausing it later
        would be the same thing with a window in which the coach runs, so the pause is
        the starting state: the timer owns its thread (a later resume must find one),
        nothing is captured and the reason is on the indicator from the first frame.
        """
        with self._lock:
            if self._state in {RUNNING, PAUSED}:
                return self.status()
            self._state = PAUSED
            self._reason = reason
            self._next_at = self._clock()
            self._stop.clear()
            if self.policy is not None:
                self._reason = self.policy.pause(reason)
            if self.threaded and (self._thread is None or not self._thread.is_alive()):
                self._thread = threading.Thread(
                    target=self._loop, name="coachhud-continuous", daemon=True
                )
                self._thread.start()
        return self.status()

    def resume(self) -> ContinuousStatus:
        """Continue a paused run, keeping the ask count and the observation window.

        A pause whose cause is safe mode is not the player's to lift here: it ends when
        safe mode is left, which is what the indicator and the docs say.
        """
        if self.safe_mode:
            return self.status()
        with self._lock:
            if self._state == PAUSED:
                self._state = RUNNING
                self._reason = ""
                self._retry_at = 0.0
                self._next_at = self._clock()
                if self.policy is not None:
                    self.policy.resume()
        return self.status()

    def stop(self, reason: str = "stopped by the user") -> ContinuousStatus:
        """Stop the timer and wait for its thread before returning."""
        self._finish(reason if self._state != OFF else "")
        # A stopped timer must not still be looking at the screen: ``closeEvent`` runs
        # this on the window thread, and a loop left ticking into a closed window is a
        # crash waiting for the next capture call, not a harmless daemon.
        self._join()
        return self.status()

    def status(self) -> ContinuousStatus:
        """Return the current state for the UI, the CLI and the log."""
        policy_status = self.policy.status() if self.policy is not None else None
        if policy_status is not None and self._state in {RUNNING, PAUSED}:
            display = policy_status.state
            reason = policy_status.reason or (self._reason if self._state == PAUSED else "")
            return ContinuousStatus(
                self._state,
                self._asks,
                self.max_asks,
                reason,
                display,
                policy_status.change,
                policy_status.suppressed,
                policy_status.dropped,
                policy_status.last_advice,
            )
        return ContinuousStatus(self._state, self._asks, self.max_asks, self._reason)

    @property
    def display(self) -> str:
        """Return the coaching state the player sees, for the indicator and the log."""
        return self.status().coaching

    def describe(self) -> str:
        """Return a one-line, printable description of the continuous trigger."""
        if self._state == PAUSED and not self._asks:
            # Never started: "advising every 4s, 0 advice given" would be a lie about a
            # loop that safe mode or a typed pause is holding before the first tick.
            return f"paused: {self._reason} (profile {self.context})"
        if self._state in {RUNNING, PAUSED}:
            status = self.status()
            suffix = f", {status.suppressed} duplicate(s) suppressed" if status.suppressed else ""
            suffix += f", {status.dropped} tick(s) dropped" if status.dropped else ""
            cap = f", cap {self.max_asks}" if self.max_asks else ", no ask cap"
            paused = f", paused: {self._reason}" if self._state == PAUSED else ""
            return (
                f"{status.coaching} every {self.interval_s}s, {self._asks} advice given"
                f"{cap}{suffix}{paused}, profile {self.context}"
            )
        if self._state == STOPPED:
            return f"stopped: {self._reason}"
        if self.safe_mode:
            # Held before the first tick: "off (switched off by the player)" would name the
            # wrong hand, the same way ``--doctor`` used to. The reason is the state.
            return f"paused: {PAUSE_SAFE_MODE} (until safe mode is off) (profile {self.context})"
        if not self.armed:
            return "off (switched off by the player)"
        if self.paused_by_player:
            # Not started, and not waiting for a window either: Start is what lifts this.
            return f"paused: {PAUSE_USER} (until you press Start) (profile {self.context})"
        if self._reason:
            return f"armed, not started: {self._reason} (profile {self.context})"
        return f"armed, waits for an attached window (profile {self.context})"

    def pause_for(self, reason: str, *, retry_in_s: float = 0.0) -> ContinuousStatus:
        """Enter a typed pause from the app (safe-mode, model unloaded, budget, fullscreen)."""
        self._pause(reason, retry_in_s=retry_in_s)
        return self.status()

    def _pause(self, reason: str, *, retry_in_s: float = 0.0) -> None:
        """Set the paused state and hand the typed reason to the policy."""
        with self._lock:
            if self._state == OFF:
                return
            self._state = PAUSED
            self._reason = reason
            self._retry_at = self._clock() + retry_in_s if retry_in_s > 0 else 0.0
            if self.policy is not None:
                self._reason = self.policy.pause(reason, retry_in_s=retry_in_s)

    def tick(self) -> AskResult:
        """Look at the screen once and speak only if the policy says it is worth it."""
        now = self._clock()
        # A lost target ends the moment a target is attached again: the pause was the
        # window being gone, not the player stopping the coach.
        if (
            self._state == PAUSED
            and self._reason == PAUSE_TARGET_LOST
            and self.coordinator.attached()
        ):
            self.resume()
        # A typed pause for an unreachable provider is not the end: the loop retries alone.
        if self._state == PAUSED and (
            (self._retry_at and now >= self._retry_at)
            or (self.policy is not None and self.policy.due_for_resume(now))
        ):
            self.resume()
        if self._state != RUNNING:
            reason = self._reason or f"continuous mode is {self._state}"
            return AskResult(False, ASK_REFUSED, reason, SOURCE_CONTINUOUS)

        if not self.coordinator.busy:
            error = self.coordinator.last_error
            if error:
                self._handle_error(error)
                return AskResult(False, ASK_REFUSED, self._reason, SOURCE_CONTINUOUS)
            if self.coordinator.last_ok:
                # Only a request that really succeeded resets the exponential backoff.
                self._failures = 0

        if self.max_asks and self._asks >= self.max_asks:
            self._finish(f"stopped after {self.max_asks} advice")
            return AskResult(False, ASK_REFUSED, self._reason, SOURCE_CONTINUOUS)

        if now < self._next_at:
            return AskResult(
                False,
                ASK_REFUSED,
                f"next ask in {self._next_at - now:.0f}s",
                SOURCE_CONTINUOUS,
            )

        # One request in flight: a slow model must not build a backlog of stale advice, so
        # the tick that fires meanwhile is dropped and counted, never queued.
        if self.coordinator.busy:
            if self.policy is not None:
                self.policy.note_dropped()
            return AskResult(
                False, ASK_BUSY, "a request is already in flight: tick dropped", SOURCE_CONTINUOUS
            )

        if self.policy is not None and self.probe is not None:
            return self._coach_tick(now)

        result = self.coordinator.request(self.question(), source=SOURCE_CONTINUOUS)
        if result.accepted:
            self._asks += 1
            self._next_at = now + self.interval_s
            return result

        if result.code == ASK_NO_TARGET:
            # Target lost is a typed pause, not the end of the coach: re-attaching resumes it.
            self._pause(PAUSE_TARGET_LOST)
        elif result.code in {ASK_BUSY, ASK_DEBOUNCED}:
            self._next_at = now + 1.0
        elif self.stop_on_error:
            self._finish(result.reason)
        else:
            self._pause(pause_reason_for_error(result.reason), retry_in_s=self.backoff_s)
        return result

    def _coach_tick(self, now: float) -> AskResult:
        """Observe one frame, apply the policy, and ask only when it says yes."""
        assert self.policy is not None and self.probe is not None
        try:
            frame = self.probe()
        except Exception as exc:  # a capture backend failing is a typed pause, not a crash
            # The type decides when the capture layer knows the condition (a fullscreen
            # swapchain, a window that went away); the message only decides the rest.
            self._pause(pause_reason_for_exception(exc), retry_in_s=self.backoff_s)
            return AskResult(False, ASK_REFUSED, self._reason, SOURCE_CONTINUOUS)
        if frame is None:
            self._pause(PAUSE_TARGET_LOST)
            return AskResult(False, ASK_REFUSED, self._reason, SOURCE_CONTINUOUS)

        # What the model read on the previous frame lands on that frame's slot before this
        # one is appended, so the window stays a history of what was seen and not a summary
        # of the newest frame repeated at every step.
        seen = self.coordinator.take_seen()
        if seen is not None:
            self.policy.note_seen(seen[0], seen[1], now)

        reading = None
        if self.ocr is not None:
            try:
                reading = self.ocr(frame.image)
            except Exception:
                # The local pass is optional: a broken binary or a missing language pack
                # drops the pass for the rest of the sitting, and the model still reads
                # the screenshot on its own.
                self.ocr = None
                reading = None

        decision = self.policy.observe(frame.image, now, ocr=reading)
        self._note_tracks(now)
        if not decision.advise:
            self._next_at = now + self.interval_s
            return AskResult(False, ASK_REFUSED, decision.reason, SOURCE_CONTINUOUS)

        self.policy.begin_thinking(now)
        result = self.coordinator.request(
            self.question(),
            source=SOURCE_CONTINUOUS,
            frame=frame,
            advice_gate=self.policy.allow_advice,
            # The one pipeline, the coaching entry point: the prompt branches on the mode and
            # sees this frame and what came before it, so the second advice can build on the
            # first instead of repeating it.
            mode=MODE_COACH,
            observation=self.policy.observation_text(now),
            recent=self.policy.recent_text(now),
            advice_history=self.policy.advice_text(now),
        )
        if result.accepted:
            self._asks += 1
            self._next_at = now + self.interval_s
            return result

        self.policy.finished_thinking()
        if result.code == ASK_NO_TARGET:
            self._pause(PAUSE_TARGET_LOST)
        elif result.code in {ASK_BUSY, ASK_DEBOUNCED}:
            self.policy.note_dropped()
            self._next_at = now + 1.0
        else:
            self._pause(pause_reason_for_error(result.reason))
        return result

    def _note_tracks(self, now: float) -> None:
        """Turn a region the tracker kept in view into a learned fact, unnamed.

        This is the ``observed-by-app`` source of the LEARNING clause: identity and
        geometry across frames, never a label a screenshot suggested. The pipeline owns the
        fact store, so the loop hands the fact to the coordinator — and a store that cannot
        write is a warning, never a reason to stop coaching.
        """
        if self.policy is None:
            return
        for track in self.policy.promotable_tracks(now):
            self.coordinator.note_observed(
                fact_key(track), fact_value(track), evidence=fact_evidence(track)
            )

    def _handle_error(self, error: str) -> None:
        """Turn a provider failure into a typed pause with backoff, or stop if asked to."""
        if self.stop_on_error:
            self._finish(f"stopped after an error: {error}")
            return
        self._failures += 1
        delay = min(120.0, self.backoff_s * (2 ** (self._failures - 1)))
        reason = pause_reason_for_error(error)
        if reason == PAUSE_PROVIDER:
            reason = f"{PAUSE_PROVIDER} (retrying in {int(delay)}s)"
        self.coordinator.clear_error()
        self._pause(reason, retry_in_s=delay)

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Stop the timer and wait for its thread; return False on timeout."""
        self._finish("stopped")
        return self._join(timeout)

    def _join(self, timeout: float = 2.0) -> bool:
        """Wait for the loop thread to end and forget it; never joins its own thread."""
        thread = self._thread
        if thread is None:
            return True
        if thread is threading.current_thread():
            return False
        thread.join(timeout)
        if thread.is_alive():
            return False
        self._thread = None
        return True

    def _finish(self, reason: str) -> None:
        with self._lock:
            if self._state != OFF:
                self._state = STOPPED
            self._reason = reason
            self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(0.1):
            try:
                self.tick()
            except Exception as exc:  # pragma: no cover - guard against a bad probe
                self._finish(f"stopped after an error: {exc}")
                return


class TriggerController:
    """Wire Ask now, the optional hotkey and continuous mode to one ask callable."""

    def __init__(
        self,
        config: Config,
        ask: Callable[[str], Any],
        *,
        attached: Callable[[], bool] | None = None,
        hotkey_backend: HotkeyBackend | None = None,
        clock: Callable[[], float] = time.monotonic,
        threaded: bool = True,
        probe: Callable[[], Frame | None] | None = None,
        stop_voice: Callable[[], Any] | None = None,
        stop_hotkey_backend: HotkeyBackend | None = None,
        observer: Callable[..., Any] | None = None,
    ) -> None:
        self.config = config
        # Safe by default: with no injected probe, only an explicitly attached
        # window lets an ask start — the same rule the delivery channels follow.
        self.attached = attached or _identity_attached(config)
        self.coordinator = AskCoordinator(
            ask,
            attached=self.attached,
            min_interval_s=float(_coach_value(config, "ask_min_interval_s", 2.0)),
            clock=clock,
            # Learning needs a store, and the store belongs to the pipeline: the window and
            # the replay hand theirs over, and a controller without one learns in memory only.
            observer=observer,
        )
        self.policy = CoachingPolicy.from_config(config, clock=clock) if probe is not None else None
        from coachhud.triggers.ocr import build_reader

        ocr_reader = build_reader(
            bool(_coach_value(config, "ocr_enabled", True)),
            str(_coach_value(config, "ocr_languages", "eng") or "eng"),
        )
        self.continuous = ContinuousMode(
            self.coordinator,
            interval_s=float(_coach_value(config, "tick_interval_s", 4)),
            max_asks=int(_coach_value(config, "max_asks", 0)),
            stop_on_error=bool(_coach_value(config, "stop_on_error", False)),
            context=str(config.profile().get("context", "singleplayer")),
            clock=clock,
            # The window keeps the real timer; a test injects a clock and ticks by hand.
            threaded=threaded,
            probe=probe,
            policy=self.policy,
            armed=bool(config.get("coach.enabled", True)),
            safe_mode=bool(config.get("app.safe_mode", False)),
            # The pause the player made on this profile travels with the loop, so the
            # indicator, ``--triggers`` and ``--doctor`` name the same reason.
            paused_by_player=paused_by_player(config),
            ocr=ocr_reader.read if ocr_reader is not None else None,
        )
        self.hotkey_backend = hotkey_backend or create_hotkey_backend()
        self.hotkey: Hotkey | None = None
        self.hotkey_error = ""
        # Whether the accelerator is really registered in this process, which is a
        # different fact from "this platform could register it".
        self.bound = False
        # The voice has its own accelerator, on its own backend: a player who keeps the
        # window behind the game must be able to silence the coach without alt-tabbing.
        self.stop_voice = stop_voice
        self.stop_hotkey_backend = stop_hotkey_backend or create_hotkey_backend(STOP_LABEL)
        self.stop_hotkey: Hotkey | None = None
        self.stop_hotkey_error = ""
        self.stop_bound = False
        self._parse_hotkey(str(config.get("coach.ask_hotkey", "") or ""))
        self._parse_stop_hotkey(str(config.get("coach.stop_hotkey", "") or ""))

    def _parse_hotkey(self, text: str) -> None:
        try:
            self.hotkey = parse(text)
        except HotkeyError as exc:
            self.hotkey = None
            self.hotkey_error = str(exc)

    def _parse_stop_hotkey(self, text: str) -> None:
        try:
            self.stop_hotkey = parse(text)
        except HotkeyError as exc:
            self.stop_hotkey = None
            self.stop_hotkey_error = str(exc)

    def _silence(self) -> None:
        """The stop accelerator's action: cut the voice, never raise into the pump thread."""
        if self.stop_voice is None:
            return
        # A broken channel must not kill the hotkey pump.
        with contextlib.suppress(Exception):
            self.stop_voice()

    def bind_stop_hotkey(self) -> str:
        """Bind the stop-speaking accelerator and report what happened, never raise."""
        if self.stop_hotkey is None:
            if self.stop_hotkey_error:
                return f"stop hotkey refused: {self.stop_hotkey_error}"
            return "no stop hotkey configured"
        if self.stop_voice is None:
            return "stop hotkey not bound: no voice channel"
        try:
            self.stop_hotkey_backend.bind(self.stop_hotkey, self._silence)
        except HotkeyError as exc:
            self.stop_bound = False
            self.stop_hotkey_error = str(exc)
            return f"stop hotkey refused: {exc}"
        self.stop_bound = True
        self.stop_hotkey_error = ""
        return f"stop hotkey bound: {self.stop_hotkey_backend.describe()}"

    def unbind_stop_hotkey(self) -> None:
        """Release the stop accelerator; the Stop control keeps working."""
        self.stop_bound = False
        self.stop_hotkey_backend.unbind()

    def stop_hotkey_state(self) -> dict[str, str]:
        """Return the stop accelerator state with the same vocabulary as the ask one."""
        if self.stop_hotkey is None:
            if self.stop_hotkey_error:
                return {"state": "invalid", "combo": "", "reason": self.stop_hotkey_error}
            return {"state": "none", "combo": "", "reason": ""}
        if self.stop_voice is None:
            return {
                "state": "unavailable",
                "combo": self.stop_hotkey.text,
                "reason": "no voice channel is active",
            }
        if not self.stop_hotkey_backend.available():
            return {
                "state": "unavailable",
                "combo": self.stop_hotkey.text,
                "reason": self.stop_hotkey_backend.describe(),
            }
        if self.stop_bound:
            return {
                "state": "bound",
                "combo": self.stop_hotkey.text,
                "reason": self.stop_hotkey_backend.name,
            }
        if self.stop_hotkey_error:
            return {
                "state": "refused",
                "combo": self.stop_hotkey.text,
                "reason": self.stop_hotkey_error,
            }
        return {
            "state": "configured",
            "combo": self.stop_hotkey.text,
            "reason": self.stop_hotkey_backend.name,
        }

    def ask_now(self, question: str = "", source: str = SOURCE_BUTTON) -> AskResult:
        """The Ask now button: one click, one request, no hotkey needed."""
        return self.coordinator.request(question, source)

    def bind_hotkey(self) -> str:
        """Bind the configured accelerator and report what happened, never raise."""
        if self.hotkey is None:
            if self.hotkey_error:
                return f"hotkey refused: {self.hotkey_error}"
            return "no hotkey configured"
        try:
            self.hotkey_backend.bind(
                self.hotkey,
                lambda: self.coordinator.request("", source=SOURCE_HOTKEY),
            )
        except HotkeyError as exc:
            self.bound = False
            self.hotkey_error = str(exc)
            return f"hotkey refused: {exc}"
        self.bound = True
        self.hotkey_error = ""
        return f"hotkey bound: {self.hotkey_backend.describe()}"

    def unbind_hotkey(self) -> None:
        """Release the accelerator; the Ask now button keeps working."""
        self.bound = False
        self.hotkey_backend.unbind()

    def hotkey_state(self) -> dict[str, str]:
        """Return the accelerator state in parts the window can translate.

        ``state`` is one of ``none``, ``invalid``, ``unavailable``, ``refused``,
        ``configured`` (a platform that can bind it, before the window binds it) or
        ``bound`` (registered in this process right now).
        """
        if self.hotkey is None:
            if self.hotkey_error:
                return {"state": "invalid", "combo": "", "reason": self.hotkey_error}
            return {"state": "none", "combo": "", "reason": ""}
        if not self.hotkey_backend.available():
            return {
                "state": "unavailable",
                "combo": self.hotkey.text,
                "reason": self.hotkey_backend.describe(),
            }
        if self.bound:
            return {"state": "bound", "combo": self.hotkey.text, "reason": self.hotkey_backend.name}
        if self.hotkey_error:
            return {"state": "refused", "combo": self.hotkey.text, "reason": self.hotkey_error}
        return {
            "state": "configured",
            "combo": self.hotkey.text,
            "reason": self.hotkey_backend.name,
        }

    def start(self) -> str:
        """Bind both accelerators and arm continuous mode when the config asks for it."""
        notes = [self.bind_hotkey(), self.bind_stop_hotkey()]
        # Safe mode holds the coach visibly even when the file still says
        # ``coach.enabled = true``: "paused (safe-mode)" is the state, "off" would be a lie.
        wanted = bool(self.config.get("coach.enabled", True)) or self.continuous.safe_mode
        if wanted and self.continuous.state == OFF:
            result = self.continuous.start("")
            notes.append(
                "continuous mode started"
                if result.accepted
                else f"continuous mode not started: {result.reason}"
            )
        return "; ".join(note for note in notes if note)

    def stop(self) -> None:
        """Stop every trigger and release both accelerators."""
        self.continuous.stop()
        self.unbind_hotkey()
        self.unbind_stop_hotkey()

    def close(self) -> None:
        """Release everything; safe to call twice."""
        self.stop()
        self.hotkey_backend.close()
        self.stop_hotkey_backend.close()

    def status(self) -> dict[str, str]:
        """Return the trigger state as printable values for the CLI and the UI."""
        context = str(self.config.profile().get("context", "singleplayer"))
        state = self.hotkey_state()
        if state["state"] == "none":
            hotkey = "none configured"
        elif state["state"] == "invalid":
            hotkey = f"invalid: {state['reason']}"
        elif state["state"] == "bound":
            hotkey = f"{state['combo']} bound via {state['reason']}"
        elif state["state"] == "refused":
            hotkey = f"{state['combo']} refused: {state['reason']}"
        elif state["state"] == "unavailable":
            hotkey = f"{state['combo']} configured, unavailable: {state['reason']}"
        else:
            hotkey = (
                f"{state['combo']} configured for {state['reason']}, bound when the window opens"
            )
        stop_state = self.stop_hotkey_state()
        if stop_state["state"] == "none":
            stop_hotkey = "none configured (Stop control only)"
        elif stop_state["state"] == "invalid":
            stop_hotkey = f"invalid: {stop_state['reason']}"
        elif stop_state["state"] == "bound":
            stop_hotkey = f"{stop_state['combo']} bound via {stop_state['reason']}"
        elif stop_state["state"] == "refused":
            stop_hotkey = f"{stop_state['combo']} refused: {stop_state['reason']}"
        elif stop_state["state"] == "unavailable":
            stop_hotkey = f"{stop_state['combo']} configured, unavailable: {stop_state['reason']}"
        else:
            stop_hotkey = (
                f"{stop_state['combo']} configured for {stop_state['reason']}, "
                "bound when the window opens"
            )
        return {
            "ask": "Ask now button (always available)",
            "hotkey": hotkey,
            "stop_hotkey": stop_hotkey,
            "continuous": self.continuous.describe(),
            "profile": f"{self.config.active_profile} ({context})",
            "interval": (
                f"{self.continuous.interval_s}s, no ask cap"
                if not self.continuous.max_asks
                else f"{self.continuous.interval_s}s, cap {self.continuous.max_asks} asks"
            ),
            # The cadence is half the pacing clause; the caps and the stuck detection are
            # the other half, and they were printed nowhere before this row existed.
            "guards": (
                f"change threshold {_coach_value(self.config, 'change_threshold')}, "
                f"debounce {_coach_value(self.config, 'debounce_ticks')} tick(s), "
                f"{_pacing_guards(self.config)}"
            ),
        }

    def describe(self) -> str:
        """Return one line summarising the triggers, for ``--doctor``."""
        return describe_triggers(self.config)


def _pacing_guards(config: Config) -> str:
    """Return the pacing clause as one fragment: both advice caps, the frame ceiling, stuck.

    One helper, so ``--doctor``'s line and the ``--triggers`` table cannot report different
    numbers for the same configuration.
    """
    return (
        f"{_coach_value(config, 'advice_per_minute')}/min and "
        f"{_coach_value(config, 'advice_per_hour')}/h advice caps, "
        f"{_coach_value(config, 'frames_per_minute')} frame(s)/min to the model, "
        f"stuck after {_coach_value(config, 'stuck_after_s')}s"
    )


def describe_triggers(config: Config, *, attached: Callable[[], bool] | None = None) -> str:
    """Return one printable line about the triggers, without binding anything."""
    context = str(config.profile().get("context", "singleplayer"))
    text = str(config.get("coach.ask_hotkey", "") or "")
    backend = create_hotkey_backend()

    if not text:
        hotkey = "none configured (Ask now button only)"
    else:
        try:
            parsed = parse(text)
        except HotkeyError as exc:
            hotkey = f"invalid: {exc}"
        else:
            if backend.available():
                # ``available()`` means "this platform can bind it", not "this process
                # did": --doctor runs without a window, so it says which of the two it is.
                hotkey = f"{parsed.text} configured for {backend.name}, bound when the window opens"
            else:
                hotkey = f"{parsed.text} configured, unavailable: {backend.describe()}"

    stop_text = str(config.get("coach.stop_hotkey", "") or "")
    if not stop_text:
        stop_hotkey = "none configured (Stop control only)"
    else:
        try:
            stop_parsed = parse(stop_text)
        except HotkeyError as exc:
            stop_hotkey = f"invalid: {exc}"
        else:
            stop_hotkey = (
                f"{stop_parsed.text} configured, bound when the window opens"
                if backend.available()
                else f"{stop_parsed.text} configured, unavailable: {backend.describe()}"
            )

    enabled = bool(config.get("coach.enabled", True))
    if config.get("app.safe_mode"):
        # Safe mode is a typed pause, not the player's switch: the CLI has to say what the
        # indicator says, or ``--doctor`` blames them for a control they never touched.
        continuous = f"paused: {PAUSE_SAFE_MODE} (until safe mode is off)"
    elif not enabled:
        continuous = "off (switched off by the player)"
    elif paused_by_player(config):
        # The pause is stored per profile and the window honours it before arming: "waits
        # for an attached window" would promise a start the app is not going to perform.
        continuous = f"paused: {PAUSE_USER} (until you press Start)"
    else:
        continuous = "on (coaching loop)"
    if enabled and continuous.startswith("on") and attached is not None and not attached():
        # Only a loop that could tick is "waiting for a window"; a paused one would be
        # telling the player to attach something that still would not start it.
        continuous += ", waits for an attached window"
    if context == "online":
        continuous += "; online profile warning shown"
    cap = int(_coach_value(config, "max_asks", 0) or 0)
    cap_text = f"cap {cap} advice" if cap else "no ask cap"
    # Every guard the pacing clause names is printed, not only the two the cooldown uses:
    # this line is the one place an operator confirms what the loop will really do, and a
    # cap left out is a cap nobody can verify short of editing the TOML and guessing.
    return (
        f"Ask now button; hotkey: {hotkey}; stop hotkey: {stop_hotkey}; "
        f"continuous: {continuous} "
        f"({_coach_value(config, 'tick_interval_s')}s, {cap_text}, "
        f"change threshold {_coach_value(config, 'change_threshold')}, "
        f"debounce {_coach_value(config, 'debounce_ticks')} tick(s), "
        f"min gap {_coach_value(config, 'advice_min_gap_s')}s, "
        f"{_pacing_guards(config)}, profile {context})"
    )


__all__ = [
    "ASK_ACCEPTED",
    "ASK_BUSY",
    "ASK_DEBOUNCED",
    "ASK_NO_TARGET",
    "ASK_REFUSED",
    "COACH_QUESTION",
    "MAX_INTERVAL_S",
    "MIN_INTERVAL_S",
    "OFF",
    "ONLINE_WARNING",
    "PAUSED",
    "RUNNING",
    "SOURCE_BUTTON",
    "SOURCE_CONTINUOUS",
    "SOURCE_HOTKEY",
    "STOPPED",
    "AskCoordinator",
    "AskResult",
    "ContinuousMode",
    "ContinuousStatus",
    "TriggerController",
    "describe_triggers",
    "paused_by_player",
]
