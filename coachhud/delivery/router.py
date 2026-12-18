"""The delivery router: one answer, the active channels, one report.

The router enforces the cross-cutting rules in one place: an answer is rendered
per channel (its own template and brevity cap), nothing is shown when no window is
attached, and a failing channel never stops the others. Qt channels are created
on demand, so a headless run reports why a panel is unavailable instead of opening
a window.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Protocol

from coachhud.capture.identity import Identity
from coachhud.delivery.base import (
    ERROR,
    SENT,
    SKIPPED,
    Answer,
    ChannelResult,
    DeliveryError,
    DeliveryReport,
)
from coachhud.delivery.clipboard import ClipboardBackend, create_clipboard
from coachhud.delivery.history import HistoryStore
from coachhud.delivery.spoken import DEFAULT_SENTENCES, spoken_sentences
from coachhud.delivery.templates import TemplateError, prepare
from coachhud.delivery.tts import (
    Speaker,
    VoiceChoice,
    create_speaker,
    rate_for_config,
    voice_for_locale,
)
from coachhud.prompts import MODE_COACH
from coachhud.theme import Theme

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.config import Config

CHANNEL_ORDER: tuple[str, ...] = ("panel", "toast", "tts", "history", "clipboard")

_TEMPLATE_KEYS: dict[str, str] = {
    "panel": "delivery.panel_template",
    "toast": "delivery.toast_template",
    "tts": "delivery.tts_template",
    "history": "delivery.history_template",
    "clipboard": "delivery.clipboard_template",
}


class Channel(Protocol):
    """How one delivery channel renders and shows an answer."""

    name: str

    def deliver(self, text: str, answer: Answer, config: Config) -> ChannelResult: ...


def identity_attached(config: Config) -> bool:
    """Return True when a window was chosen with the picker."""
    try:
        return not Identity.from_config(config).empty
    except Exception:
        return False


class PanelChannel:
    """The overlay panel, created on first use."""

    name = "panel"

    def __init__(
        self, config: Config, *, theme: Theme | None = None, widget: object = None
    ) -> None:
        self.config = config
        self.theme = theme
        self._widget = widget
        self._reason = ""

    def widget(self) -> object | None:
        """Return the panel widget, or None with the reason it cannot exist.

        On Wayland with the optional ``[layer-shell]`` binding and a compositor that
        advertises ``zwlr_layer_shell_v1``, the anchored surface is preferred; if it
        cannot start, the frameless Qt window below is used and the doctor still names
        the path in force.
        """
        if self._widget is not None:
            return self._widget
        layer_shell_reason = ""
        from coachhud.delivery.transport import overlay_backend

        if overlay_backend() == "layer-shell":
            try:
                from coachhud.delivery.layer_shell import LayerShellPresenter

                self._widget = LayerShellPresenter(self.config, theme=self.theme)
                return self._widget
            except Exception as exc:
                layer_shell_reason = f"layer-shell overlay unavailable: {exc}; "
        from coachhud.delivery.qtapp import ensure_app

        application, reason = ensure_app()
        if application is None:
            self._reason = layer_shell_reason + reason
            return None
        from coachhud.delivery.panel import AnswerPanel

        try:
            self._widget = AnswerPanel(self.config, theme=self.theme)
        except Exception as exc:
            self._reason = f"cannot create the overlay panel: {exc}"
            return None
        return self._widget

    def deliver(self, text: str, answer: Answer, config: Config) -> ChannelResult:
        """Show the answer in the overlay panel."""
        widget = self.widget()
        if widget is None:
            return ChannelResult(self.name, SKIPPED, self._reason or "the panel is unavailable")
        widget.show_text(text)  # type: ignore[attr-defined]
        anchor = config.get("delivery.panel_anchor", "top-right")
        monitor = config.get("delivery.panel_monitor", 0)
        return ChannelResult(self.name, SENT, f"{anchor} on monitor {monitor}")

    def hide(self) -> None:
        """Hide the panel when the target window goes away."""
        if self._widget is not None:
            self._widget.hide_answer()  # type: ignore[attr-defined]

    def close(self) -> None:
        """Destroy the panel."""
        if self._widget is not None:
            self._widget.close()  # type: ignore[attr-defined]
            self._widget = None


class ToastChannel:
    """Transient popups, created on first use."""

    name = "toast"

    def __init__(
        self, config: Config, *, theme: Theme | None = None, manager: object = None
    ) -> None:
        self.config = config
        self.theme = theme
        self._manager = manager
        self._reason = ""

    def manager(self) -> object | None:
        """Return the toast manager, or None with the reason it cannot exist."""
        if self._manager is not None:
            return self._manager
        from coachhud.delivery.qtapp import ensure_app

        application, reason = ensure_app()
        if application is None:
            self._reason = reason
            return None
        from coachhud.delivery.toast import ToastManager

        try:
            self._manager = ToastManager(self.config, theme=self.theme)
        except Exception as exc:
            self._reason = f"cannot create toast popups: {exc}"
            return None
        return self._manager

    def deliver(self, text: str, answer: Answer, config: Config) -> ChannelResult:
        """Queue the answer as a toast."""
        manager = self.manager()
        if manager is None:
            return ChannelResult(self.name, SKIPPED, self._reason or "toasts are unavailable")
        manager.show_text(text)  # type: ignore[attr-defined]
        corner = config.get("delivery.toast_corner", "bottom-right")
        return ChannelResult(
            self.name, SENT, f"{corner}, {config.get('delivery.toast_duration_ms')} ms"
        )

    def hide(self) -> None:
        """Close every toast."""
        if self._manager is not None:
            self._manager.clear()  # type: ignore[attr-defined]

    def close(self) -> None:
        """Close and forget the toast manager."""
        self.hide()
        self._manager = None


class TtsChannel:
    """Spoken answers, queued on one worker so the caller is never blocked."""

    name = "tts"

    def __init__(self, config: Config, *, speaker: Speaker | None = None) -> None:
        self.config = config
        self._injected = speaker
        self._speaker: Speaker = speaker or create_speaker(config, self.locale())
        self._speaker_signature = self._current_speaker_signature()
        self.last_error = ""
        #: The one-line notice a locale without a voice produces, shown once in the window.
        self.notice = ""
        #: One item per answer: ``(generation, sentences)``. Bumping the generation is
        #: what makes a new answer, a stop or a mute abandon the rest of an old one
        #: between two sentences instead of talking over it.
        self._queue: queue.Queue[tuple[int, tuple[str, ...]] | None] = queue.Queue()
        self._generation = 0
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._idle = threading.Event()
        self._idle.set()
        self._muted = False

    def locale(self) -> str:
        """Return the language the voice speaks: the answer language, then the interface one."""
        answer = str(self.config.get("app.answer_language", "") or "").strip()
        return answer or str(self.config.get("app.language", "en"))

    @property
    def voice(self) -> VoiceChoice:
        """Return the voice this channel resolved for the current answer language."""
        return voice_for_locale(self.config, self.locale())

    def _current_speaker_signature(self) -> tuple[object, ...]:
        """Return the settings that decide which speaker the channel needs.

        A voice, rate, volume or backend edited in the *Voice* page has to reach the next
        utterance without a restart, so the speaker is rebuilt whenever any of these values
        changes, not only when the answer language or the profile does.
        """
        choice = self.voice
        return (
            self.locale(),
            str(getattr(self.config, "active_profile", "default")),
            str(self.config.get("delivery.tts_backend", "system")),
            choice.voice,
            choice.locale,
            round(rate_for_config(self.config), 4),
            round(float(self.config.get("delivery.tts_volume", 1.0)), 4),
            str(self.config.get("delivery.tts_model", "tts-1")),
            int(self.config.get("delivery.tts_max_chars", 600)),
        )

    @property
    def speaker(self) -> Speaker:
        """Return the speaker for the current settings, rebuilt when any of them changes."""
        if self._injected is not None:
            return self._injected
        signature = self._current_speaker_signature()
        if signature != self._speaker_signature:
            self._speaker = create_speaker(self.config, self.locale())
            self._speaker_signature = signature
        return self._speaker

    @property
    def muted(self) -> bool:
        """Return True when the channel is muted."""
        return self._muted

    @property
    def speaking(self) -> bool:
        """Return True while an utterance is queued, being synthesized or played.

        This is what the window paints its speaking indicator from, so it is answered
        from what the channel really knows: something waiting in the queue, the worker
        inside ``speak()``, or a backend that reports its own process still running.
        A backend that cannot know — a fire-and-forget player with no handle — says no
        instead of guessing, and the indicator drops when the hand-off ends.
        """
        if self._muted:
            return False
        if not self._idle.is_set() or not self._queue.empty():
            return True
        busy = getattr(self.speaker, "busy", None)
        return bool(busy()) if callable(busy) else False

    def stop_speaking(self) -> bool:
        """Stop this utterance and empty the queue; return whether the voice was running.

        Unlike :meth:`mute` this is not sticky: the next answer speaks again, because a
        user silencing one long answer is not asking for a silent app.
        """
        was_speaking = self.speaking
        self._drop_pending()
        self._idle.set()
        return was_speaking

    def deliver(self, text: str, answer: Answer, config: Config) -> ChannelResult:
        """Speak the spoken form of the answer, replacing whatever was being spoken."""
        if not config.get("delivery.tts_enabled"):
            return ChannelResult(self.name, SKIPPED, "delivery.tts_enabled is off")
        if self._muted:
            return ChannelResult(self.name, SKIPPED, "muted")
        utterances = self.uttered(text, config)
        if not utterances:
            return ChannelResult(self.name, SKIPPED, "there is nothing to speak")
        choice = self.voice
        if self._injected is None and not choice.speaks:
            # Nothing to speak with: the answer is still produced everywhere else, and the
            # reason is one line the window can show instead of a voice that never starts.
            self.notice = choice.describe()
            return ChannelResult(self.name, SKIPPED, self.notice)
        self._enqueue(utterances)
        detail = f"queued on {self.speaker.describe()}"
        if self._injected is None:
            detail = f"queued on {choice.describe()}; {detail}"
        return ChannelResult(self.name, SENT, detail)

    def say(self, text: str, config: Config | None = None) -> ChannelResult:
        """Speak one sentence that is not an answer — the Voice tab's audition.

        It goes through this channel's own queue and speaker, so the stop control in the
        window silences it exactly like an answer and a new answer replaces it. The gates
        are the answer path's gates: a muted channel or the voice switched off says why
        instead of speaking, which is what makes the button honest.
        """
        live = config or self.config
        if not live.get("delivery.tts_enabled"):
            return ChannelResult(self.name, SKIPPED, "delivery.tts_enabled is off")
        if self._muted:
            return ChannelResult(self.name, SKIPPED, "muted")
        utterances = self.uttered(text, live)
        if not utterances:
            return ChannelResult(self.name, SKIPPED, "there is nothing to speak")
        choice = self.voice
        if self._injected is None and not choice.speaks:
            self.notice = choice.describe()
            return ChannelResult(self.name, SKIPPED, self.notice)
        self._enqueue(utterances)
        return ChannelResult(self.name, SENT, f"queued on {self.speaker.describe()}")

    def _enqueue(self, spoken: tuple[str, ...]) -> None:
        """Replace what is pending with one utterance, on this channel's own worker."""
        with self._lock:
            # A new answer replaces the one being spoken: the panel already shows the new
            # advice, and a queue of old utterances would talk over the game for a minute.
            self._drop_pending()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="coachhud-tts", daemon=True)
                self._thread.start()
            self._idle.clear()
            self._queue.put((self._generation, spoken))

    def spoken(self, text: str, config: Config) -> str:
        """Return the spoken form of one channel render: flat, expanded and capped."""
        return " ".join(self.uttered(text, config))

    def uttered(self, text: str, config: Config) -> tuple[str, ...]:
        """Return the spoken form one sentence at a time, which is what the voice gets.

        The whole answer is prepared here, but it is handed to the backend one utterance at
        a time: the first sentence starts as soon as it is ready instead of after the last
        one, and a new answer abandons the rest of the old one where it stands.

        """
        sentences = int(
            config.get("delivery.tts_sentences", DEFAULT_SENTENCES) or DEFAULT_SENTENCES
        )
        return spoken_sentences(
            text,
            locale=self.locale(),
            sentences=sentences,
            spell_numbers=bool(config.get("delivery.tts_spell_numbers")),
        )

    def _drop_pending(self) -> None:
        """Stop the voice and empty the queue, so at most one utterance is ever pending."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        # Between two sentences of a long answer the worker looks at this number: a stop, a
        # mute or a new answer moves it on, and the rest of the old text is never spoken.
        self._generation += 1
        self.speaker.stop()

    def mute(self) -> None:
        """Instant mute: drop what is queued and stop the voice."""
        self._muted = True
        self._drop_pending()
        self._idle.set()

    def unmute(self) -> None:
        """Allow speech again."""
        self._muted = False

    def sync_enabled(self, config: Config | None = None) -> bool:
        """Apply ``delivery.tts_enabled`` now: switching it off silences the voice at once.

        The Voice page's switch is the persisted mute: it survives restarts, and turning
        it off while an answer is being read stops that answer instead of letting the
        sentence finish. Turning it back on leaves the next answer free to speak.
        """
        live = config or self.config
        enabled = bool(live.get("delivery.tts_enabled", False))
        if not enabled:
            self._drop_pending()
            self._idle.set()
        return enabled

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Wait until the worker has spoken everything queued (used by tests)."""
        return self._idle.wait(timeout)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            generation, sentences = item
            try:
                for sentence in sentences:
                    if generation != self._generation:
                        # A new answer, a stop or a mute moved on: the rest of this one is
                        # dropped between two sentences instead of talking over the new one.
                        break
                    self.speaker.speak(sentence)
            except DeliveryError as exc:
                self.last_error = str(exc)
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
            finally:
                if self._queue.empty():
                    self._idle.set()

    def hide(self) -> None:
        """Stop speaking at once."""
        self.speaker.stop()

    def close(self) -> None:
        """Stop the worker."""
        self.speaker.stop()
        self._queue.put(None)
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None


class ClipboardChannel:
    """The last answer on the clipboard, never a background reader."""

    name = "clipboard"

    def __init__(self, config: Config, *, backend: ClipboardBackend | None = None) -> None:
        self.config = config
        self._backend = backend

    def deliver(self, text: str, answer: Answer, config: Config) -> ChannelResult:
        """Copy the answer, when the clipboard channel is allowed to."""
        if not config.get("delivery.clipboard_copy"):
            return ChannelResult(self.name, SKIPPED, "delivery.clipboard_copy is off")
        backend = self._backend or create_clipboard()
        try:
            backend.copy(text)
        except DeliveryError as exc:
            return ChannelResult(self.name, ERROR, str(exc))
        return ChannelResult(self.name, SENT, f"copied via {backend.name}")


class HistoryChannel:
    """Every answer in the local, searchable history file."""

    name = "history"

    def __init__(self, config: Config, *, store: HistoryStore | None = None) -> None:
        self.config = config
        self.store = store or HistoryStore(
            max_entries=int(config.get("delivery.history_max_entries", 500))
        )

    def deliver(self, text: str, answer: Answer, config: Config) -> ChannelResult:
        """Append the answer to the history."""
        try:
            self.store.append(answer, text)
        except OSError as exc:
            return ChannelResult(self.name, ERROR, f"cannot write the history: {exc}")
        return ChannelResult(self.name, SENT, f"{len(self.store.entries(limit=1))} record(s)")


class DeliveryRouter:
    """Deliver one answer through every active channel."""

    def __init__(
        self,
        config: Config,
        *,
        channels: Mapping[str, Channel] | None = None,
        attached: Callable[[], bool] | None = None,
        theme: Theme | None = None,
    ) -> None:
        self.config = config
        self.theme = theme
        self._injected = dict(channels or {})
        self._channels: dict[str, Channel] = {}
        self._attached = attached or (lambda: identity_attached(config))

    # -- channel registry -------------------------------------------------

    def active(self) -> list[str]:
        """Return the configured channels this build knows, de-duplicated."""
        configured = self.config.get("delivery.channels") or []
        if not isinstance(configured, list):
            return []
        names: list[str] = []
        for name in configured:
            if name in CHANNEL_ORDER and name not in names:
                names.append(name)
        return names

    def coach_muted(self) -> set[str]:
        """Return the channels the coach keeps quiet, whatever their active state."""
        configured = self.config.get("delivery.coach_muted") or []
        if not isinstance(configured, (list, tuple)):
            return set()
        return {str(name) for name in configured}

    def existing(self, name: str) -> Channel | None:
        """Return a channel that is already built, or None — never builds one.

        The window polls the speaking state of the voice every few hundred milliseconds;
        asking for a channel there must not create a speaker as a side effect.
        """
        return self._injected.get(name) or self._channels.get(name)

    def channel(self, name: str) -> Channel:
        """Return (and lazily create) one channel."""
        if name in self._injected:
            return self._injected[name]
        if name not in self._channels:
            self._channels[name] = self._create(name)
        return self._channels[name]

    def _create(self, name: str) -> Channel:
        if name == "panel":
            return PanelChannel(self.config, theme=self.theme)
        if name == "toast":
            return ToastChannel(self.config, theme=self.theme)
        if name == "tts":
            return TtsChannel(self.config)
        if name == "clipboard":
            return ClipboardChannel(self.config)
        if name == "history":
            return HistoryChannel(self.config)
        raise DeliveryError(
            f"unknown delivery channel {name!r} (known: {', '.join(CHANNEL_ORDER)})"
        )

    # -- delivery ---------------------------------------------------------

    def deliver(self, answer: Answer) -> DeliveryReport:
        """Deliver one answer on the thread that owns the overlay widgets."""
        from coachhud.delivery.qtutil import run_in_gui_thread

        # The ask runs on a worker thread and the channels own widgets, so the call is
        # marshalled here: building the panel in that worker would create the overlay in a
        # thread that ends with the request and hand it to the next one.
        return run_in_gui_thread(lambda: self._deliver_on_this_thread(answer))

    def _deliver_on_this_thread(self, answer: Answer) -> DeliveryReport:
        """Render and deliver one answer, returning one result per channel."""
        names = self.active()
        if not self._attached():
            self.hide()
            return DeliveryReport(
                tuple(
                    ChannelResult(
                        name,
                        SKIPPED,
                        "no window attached: pick one in the capture tab, then ask again",
                    )
                    for name in names
                )
            )

        results: list[ChannelResult] = []
        muted = self.coach_muted()
        for name in names:
            if answer.mode == MODE_COACH and name in muted:
                # The channel stays on for the player's own questions: muting the coach
                # is not switching the channel off, it is keeping it quiet on its own.
                results.append(
                    ChannelResult(name, SKIPPED, "muted for the coach: an ask still uses it")
                )
                continue
            max_lines = self._max_lines(name)
            max_chars = self._max_chars(name)
            try:
                text = prepare(
                    str(self.config.get(_TEMPLATE_KEYS[name], "{{answer}}")),
                    answer,
                    channel=name,
                    max_lines=max_lines,
                    max_chars=max_chars,
                )
            except TemplateError as exc:
                results.append(ChannelResult(name, ERROR, f"template: {exc}"))
                continue
            try:
                results.append(self.channel(name).deliver(text, answer, self.config))
            except DeliveryError as exc:
                results.append(ChannelResult(name, ERROR, str(exc)))
            except Exception as exc:
                results.append(ChannelResult(name, ERROR, f"{type(exc).__name__}: {exc}"))
        return DeliveryReport(tuple(results))

    def _max_lines(self, name: str) -> int | None:
        if name == "panel":
            return int(self.config.get("delivery.panel_max_lines", 6))
        if name == "toast":
            return int(self.config.get("delivery.toast_max_lines", 2))
        return None

    def _max_chars(self, name: str) -> int | None:
        if name == "tts":
            return int(self.config.get("delivery.tts_max_chars", 600))
        return None

    # -- lifecycle --------------------------------------------------------

    def hide(self) -> None:
        """Hide every channel that can be hidden, without closing it."""
        for channel in [*self._channels.values(), *self._injected.values()]:
            hide = getattr(channel, "hide", None)
            if callable(hide):
                hide()

    def close(self) -> None:
        """Close every channel and release its resources."""
        for channel in [*self._channels.values(), *self._injected.values()]:
            close = getattr(channel, "close", None)
            if callable(close):
                close()
        self._channels.clear()


__all__ = [
    "CHANNEL_ORDER",
    "Channel",
    "ClipboardChannel",
    "DeliveryRouter",
    "HistoryChannel",
    "PanelChannel",
    "ToastChannel",
    "TtsChannel",
    "identity_attached",
]
