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

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from coachhud.triggers.hotkey import (
    Hotkey,
    HotkeyBackend,
    HotkeyError,
    create_hotkey_backend,
    parse,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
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

MIN_INTERVAL_S = 5
MAX_INTERVAL_S = 600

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
    """The state of continuous mode, as the UI and the log report it."""

    state: str
    asks: int
    max_asks: int
    reason: str = ""

    @property
    def running(self) -> bool:
        """Return True while the timer is armed or ticking."""
        return self.state in {RUNNING, PAUSED}


class AskCoordinator:
    """Runs one ask at a time, off the caller's thread, with debouncing."""

    def __init__(
        self,
        ask: Callable[[str], Any],
        *,
        attached: Callable[[], bool],
        min_interval_s: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ask = ask
        self._attached = attached
        self._min_interval = max(0.0, float(min_interval_s))
        self._clock = clock
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._last_ask = 0.0
        self._asks = 0
        self._last_error = ""
        self._last_result: AskResult | None = None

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

    def request(self, question: str = "", source: str = SOURCE_BUTTON) -> AskResult:
        """Ask the model now, or say why the request was refused."""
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
            self._last_ask = now
            self._asks += 1
            self._thread = threading.Thread(
                target=self._run,
                args=(question,),
                name="coachhud-ask",
                daemon=True,
            )
            self._thread.start()

        return self._remember(AskResult(True, ASK_ACCEPTED, f"asked via {source}", source))

    def _remember(self, result: AskResult) -> AskResult:
        self._last_result = result
        return result

    def _run(self, question: str) -> None:
        try:
            self._ask(question)
        except Exception as exc:  # the ask callable is the app's, not ours
            self._last_error = str(exc) or exc.__class__.__name__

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
        interval_s: float = 30,
        max_asks: int = 20,
        stop_on_error: bool = True,
        context: str = "singleplayer",
        clock: Callable[[], float] = time.monotonic,
        threaded: bool = True,
    ) -> None:
        self.coordinator = coordinator
        self.interval_s = max(MIN_INTERVAL_S, min(MAX_INTERVAL_S, int(interval_s)))
        self.max_asks = max(1, int(max_asks))
        self.stop_on_error = stop_on_error
        self.context = context
        # ``threaded=False`` leaves the ticking to the caller: the self-test uses
        # it to assert the guards against a fake clock instead of a wall timer.
        self.threaded = threaded
        self._clock = clock
        self._lock = threading.Lock()
        self._state = OFF
        self._reason = ""
        self._asks = 0
        self._next_at = 0.0
        self._question = ""
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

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
            self._question = question
            self._next_at = self._clock()
            self._stop.clear()
            if self.threaded:
                self._thread = threading.Thread(
                    target=self._loop, name="coachhud-continuous", daemon=True
                )
                self._thread.start()
        return AskResult(True, ASK_ACCEPTED, "continuous mode started", SOURCE_CONTINUOUS)

    def pause(self) -> ContinuousStatus:
        """Stop ticking without forgetting the run."""
        with self._lock:
            if self._state == RUNNING:
                self._state = PAUSED
        return self.status()

    def resume(self) -> ContinuousStatus:
        """Continue a paused run, keeping the ask count."""
        with self._lock:
            if self._state == PAUSED:
                self._state = RUNNING
                self._next_at = self._clock()
        return self.status()

    def stop(self, reason: str = "stopped by the user") -> ContinuousStatus:
        """Stop the timer and release its thread."""
        self._finish(reason if self._state != OFF else "")
        return self.status()

    def status(self) -> ContinuousStatus:
        """Return the current state for the UI, the CLI and the log."""
        return ContinuousStatus(self._state, self._asks, self.max_asks, self._reason)

    def describe(self) -> str:
        """Return a one-line, printable description of the continuous trigger."""
        if self._state == RUNNING:
            return (
                f"running every {self.interval_s}s, {self._asks}/{self.max_asks} asks, "
                f"profile {self.context}"
            )
        if self._state == PAUSED:
            return f"paused after {self._asks}/{self.max_asks} asks"
        if self._state == STOPPED:
            return f"stopped: {self._reason}"
        return f"off (profile {self.context})"

    def tick(self) -> AskResult:
        """Ask once when the interval elapsed and the guards allow it."""
        if self._state != RUNNING:
            return AskResult(
                False, ASK_REFUSED, f"continuous mode is {self._state}", SOURCE_CONTINUOUS
            )

        now = self._clock()
        if self._asks >= self.max_asks:
            self._finish(f"stopped after {self.max_asks} asks")
            return AskResult(
                False,
                ASK_REFUSED,
                f"continuous mode stopped after {self.max_asks} asks",
                SOURCE_CONTINUOUS,
            )

        error = self.coordinator.last_error
        if self.stop_on_error and error and not self.coordinator.busy:
            self._finish(f"stopped after an error: {error}")
            return AskResult(False, ASK_REFUSED, self._reason, SOURCE_CONTINUOUS)

        if now < self._next_at:
            return AskResult(
                False,
                ASK_REFUSED,
                f"next ask in {self._next_at - now:.0f}s",
                SOURCE_CONTINUOUS,
            )

        result = self.coordinator.request(self.question(), source=SOURCE_CONTINUOUS)
        if result.accepted:
            self._asks += 1
            self._next_at = now + self.interval_s
            return result

        if result.code == ASK_NO_TARGET:
            self._finish(result.reason)
        elif result.code in {ASK_BUSY, ASK_DEBOUNCED}:
            self._next_at = now + 1.0
        else:
            self._finish(result.reason)
        return result

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Stop the timer and wait for its thread; return False on timeout."""
        self._finish("stopped")
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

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
    ) -> None:
        self.config = config
        # Safe by default: with no injected probe, only an explicitly attached
        # window lets an ask start — the same rule the delivery channels follow.
        self.attached = attached or _identity_attached(config)
        self.coordinator = AskCoordinator(
            ask,
            attached=self.attached,
            min_interval_s=float(config.get("triggers.ask_min_interval_s", 2.0)),
            clock=clock,
        )
        self.continuous = ContinuousMode(
            self.coordinator,
            interval_s=float(config.get("triggers.continuous_interval_s", 30)),
            max_asks=int(config.get("triggers.continuous_max_asks", 20)),
            stop_on_error=bool(config.get("triggers.continuous_stop_on_error", True)),
            context=str(config.profile().get("context", "singleplayer")),
            clock=clock,
            # The window keeps the real timer; a test injects a clock and ticks by hand.
            threaded=threaded,
        )
        self.hotkey_backend = hotkey_backend or create_hotkey_backend()
        self.hotkey: Hotkey | None = None
        self.hotkey_error = ""
        # Whether the accelerator is really registered in this process, which is a
        # different fact from "this platform could register it".
        self.bound = False
        self._parse_hotkey(str(config.get("triggers.ask_hotkey", "") or ""))

    def _parse_hotkey(self, text: str) -> None:
        try:
            self.hotkey = parse(text)
        except HotkeyError as exc:
            self.hotkey = None
            self.hotkey_error = str(exc)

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
        """Bind the hotkey and arm continuous mode when the config asks for it."""
        notes = [self.bind_hotkey()]
        if self.config.get("triggers.continuous_enabled") and self.continuous.state == OFF:
            result = self.continuous.start("")
            notes.append(
                "continuous mode started"
                if result.accepted
                else f"continuous mode not started: {result.reason}"
            )
        return "; ".join(note for note in notes if note)

    def stop(self) -> None:
        """Stop every trigger and release the accelerator."""
        self.continuous.stop()
        self.unbind_hotkey()

    def close(self) -> None:
        """Release everything; safe to call twice."""
        self.stop()
        self.hotkey_backend.close()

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
        return {
            "ask": "Ask now button (always available)",
            "hotkey": hotkey,
            "continuous": self.continuous.describe(),
            "profile": f"{self.config.active_profile} ({context})",
            "interval": f"{self.continuous.interval_s}s, max {self.continuous.max_asks} asks",
        }

    def describe(self) -> str:
        """Return one line summarising the triggers, for ``--doctor``."""
        return describe_triggers(self.config)


def describe_triggers(config: Config, *, attached: Callable[[], bool] | None = None) -> str:
    """Return one printable line about the triggers, without binding anything."""
    context = str(config.profile().get("context", "singleplayer"))
    text = str(config.get("triggers.ask_hotkey", "") or "")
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

    enabled = bool(config.get("triggers.continuous_enabled"))
    continuous = "on (coaching loop)" if enabled else "off (switched off by the player)"
    if enabled and attached is not None and not attached():
        continuous += ", waits for an attached window"
    if context == "online":
        continuous += "; online profile warning shown"
    return (
        f"Ask now button; hotkey: {hotkey}; continuous: {continuous} "
        f"({config.get('triggers.continuous_interval_s')}s, max "
        f"{config.get('triggers.continuous_max_asks')} asks, profile {context})"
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
]
