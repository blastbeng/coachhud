"""One ask, end to end: capture, render, ask the model, deliver, log.

The pipeline owns the whole request and stays honest at every hop: it sends the
pixels of the attached window only to the chosen provider, wraps every foreign
text in an untrusted block, delivers the answer through the configured channels
and writes one redacted JSONL line. One request is in flight at a time; a second
caller gets :class:`PipelineBusy` instead of a doubled bill.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from coachhud import __version__
from coachhud.capture import (
    CaptureError,
    Frame,
    Grabber,
    Identity,
    TargetNotAttached,
    attach,
    create_grabber,
    enumerate_windows,
)
from coachhud.config import Config
from coachhud.delivery import Answer, DeliveryReport, DeliveryRouter
from coachhud.delivery.history import HistoryStore
from coachhud.pipeline.context import ClipboardReader, build_context, notes_text
from coachhud.pipeline.log import RequestLog
from coachhud.pipeline.prompt import PromptError, language_name, render_prompt
from coachhud.pipeline.store import effective_prompt
from coachhud.providers import Completion, Provider, ProviderError
from coachhud.providers.registry import create as create_provider
from coachhud.security.untrusted import fence

DEFAULT_QUESTION = "What should I do now? Look at the screen and tell me the next move."
DEFAULT_LINE_LIMIT = 12
CHARS_PER_LINE = 120


class PipelineError(RuntimeError):
    """The ask cannot be completed; the message says what to change."""


class PipelineBusy(PipelineError):
    """A request is already in flight."""


@dataclass(frozen=True)
class AskOutcome:
    """One completed ask, with everything the UI and the log need."""

    answer: Answer
    completion: Completion
    report: DeliveryReport = field(default_factory=DeliveryReport)
    prompt: str = ""
    frame_size: tuple[int, int] | None = None
    notes: tuple[str, ...] = ()
    elapsed_ms: int = 0
    log_line: Mapping[str, object] | None = None

    @property
    def text(self) -> str:
        """Return the answer text, as the model wrote it."""
        return self.answer.text

    def describe(self) -> str:
        """Return a one-line summary for the CLI and the status bar."""
        frame = f"{self.frame_size[0]}x{self.frame_size[1]}" if self.frame_size else "text only"
        return (
            f"{self.answer.provider}/{self.answer.model} in {self.elapsed_ms} ms, "
            f"{self.completion.usage.total_tokens} tokens, {frame}, "
            f"delivery: {self.report.summary()}"
        )


def channel_line_limit(config: Config) -> tuple[str, int]:
    """Return the channel the answer is shaped for and its line limit."""
    channels = config.get("delivery.channels") or []
    names = [str(name) for name in channels] if isinstance(channels, list) else []
    name = names[0] if names else "panel"
    limits = {
        "panel": int(config.get("delivery.panel_max_lines", 6) or 0),
        "toast": int(config.get("delivery.toast_max_lines", 4) or 0),
        "tts": max(2, int(config.get("delivery.tts_max_chars", 600) or 0) // CHARS_PER_LINE),
    }
    return name, max(1, limits.get(name, DEFAULT_LINE_LIMIT))


def answer_language(config: Config) -> str:
    """Return the language name the answer must be written in."""
    code = str(config.get("app.answer_language") or config.get("app.language") or "en")
    return language_name(code)


class Pipeline:
    """The only object that runs an ask; the GUI, the CLI and the triggers share it."""

    def __init__(
        self,
        config: Config,
        *,
        provider: Provider | None = None,
        grabber: Grabber | None = None,
        router: DeliveryRouter | None = None,
        history: HistoryStore | None = None,
        request_log: RequestLog | None = None,
        clipboard: ClipboardReader | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self._provider = provider
        self._grabber = grabber
        self._router = router
        self._history = history
        self._request_log = request_log
        self._clipboard = clipboard
        self._clock = clock
        self._lock = threading.Lock()
        self._last: AskOutcome | None = None

    # -- lazily built collaborators -------------------------------------------

    @property
    def provider(self) -> Provider:
        """Return the configured provider, built on first use."""
        if self._provider is None:
            self._provider = create_provider(self.config)
        return self._provider

    @property
    def router(self) -> DeliveryRouter:
        """Return the delivery router, built on first use."""
        if self._router is None:
            self._router = DeliveryRouter(self.config)
        return self._router

    @property
    def last(self) -> AskOutcome | None:
        """Return the most recent outcome, for the status bar and the log viewer."""
        return self._last

    @property
    def busy(self) -> bool:
        """Return True while one ask is in flight."""
        return self._lock.locked()

    # -- the ask --------------------------------------------------------------

    def ask(
        self,
        question: str = "",
        *,
        include_frame: bool = True,
        include_clipboard: bool | None = None,
        deliver: bool = True,
        memory_text: str = "",
        search_text: str = "",
        tools_text: str = "",
    ) -> AskOutcome:
        """Answer one question about the attached window, or raise :class:`PipelineError`."""
        if not self._lock.acquire(blocking=False):
            raise PipelineBusy("a request is already in flight")
        try:
            outcome = self._run(
                question.strip() or DEFAULT_QUESTION,
                include_frame=include_frame,
                include_clipboard=include_clipboard,
                deliver=deliver,
                memory_text=memory_text,
                search_text=search_text,
                tools_text=tools_text,
            )
            self._last = outcome
            return outcome
        finally:
            self._lock.release()

    def _run(
        self,
        question: str,
        *,
        include_frame: bool,
        include_clipboard: bool | None,
        deliver: bool,
        memory_text: str,
        search_text: str,
        tools_text: str,
    ) -> AskOutcome:
        started = self._clock()
        notes: list[str] = []
        profile = self.config.profile()
        game = str(profile.get("game", "") or self.config.active_profile)
        channel, max_lines = channel_line_limit(self.config)

        values, context_notes = build_context(
            self.config,
            question=question,
            include_clipboard=include_clipboard,
            clipboard=self._clipboard,
            history=self._history,
        )
        notes.extend(context_notes)
        values.update(
            {
                "game": game,
                "profile": self.config.active_profile,
                "channel": channel,
                "max_lines": max_lines,
                "language": answer_language(self.config),
                "memory": self._fenced("memory", memory_text, "pipeline.memory_char_cap", 3000),
                "search": self._fenced("web", search_text, "pipeline.search_char_cap", 4000),
                "tools": self._fenced("tools", tools_text, "pipeline.context_char_cap", 8000),
            }
        )

        try:
            prompt = render_prompt(effective_prompt(self.config).text, values)
        except PromptError as exc:
            raise PipelineError(f"the system prompt is unusable: {exc}") from exc

        frame = self._grab_frame() if include_frame else None
        if include_frame and frame is None:
            notes.append("no window attached: the answer is text only")
        if frame is not None and self.provider_is_text_only():
            notes.append(f"{self.provider.id} cannot see images: the frame is not sent")

        messages: Sequence[Mapping[str, object]] = (
            {"role": "system", "content": prompt},
            {"role": "user", "content": question},
        )
        images = (
            [frame.to_jpeg(int(self.config.get("capture.jpeg_quality", 80)))] if frame else None
        )
        try:
            completion = self.provider.complete(messages, images=images)
        except ProviderError as exc:
            raise PipelineError(str(exc)) from exc

        answer = Answer(
            text=completion.text,
            question=question,
            game=game,
            profile=self.config.active_profile,
            provider=str(getattr(self.provider, "id", "")),
            model=completion.model or str(getattr(self.provider, "model", "")),
        )
        report, delivery_note = self._deliver(answer) if deliver else (DeliveryReport(), "")
        if delivery_note:
            notes.append(delivery_note)
        elapsed_ms = int((self._clock() - started) * 1000)
        record = self._log(answer, completion, prompt, frame, report, notes, elapsed_ms)
        return AskOutcome(
            answer=answer,
            completion=completion,
            report=report,
            prompt=prompt,
            frame_size=(frame.width, frame.height) if frame is not None else None,
            notes=tuple(notes),
            elapsed_ms=elapsed_ms,
            log_line=record,
        )

    # -- helpers --------------------------------------------------------------

    def provider_is_text_only(self) -> bool:
        """Return True when the selected model declares it cannot see images."""
        return bool(getattr(self.provider, "text_only", False))

    def _fenced(self, source: str, text: str, key: str, default: int) -> str:
        if not text.strip():
            return ""
        return fence(source, text, cap=int(self.config.get(key, default)))

    def _grab_frame(self) -> Frame | None:
        """Capture the attached window, or return None when nothing is attached."""
        if self._grabber is not None:
            try:
                return self._grabber.grab()
            except CaptureError as exc:
                raise PipelineError(f"cannot capture the attached window: {exc}") from exc
        if Identity.from_config(self.config).empty:
            return None
        try:
            target = attach(self.config, enumerate_windows(self.config))
            self._grabber = create_grabber(self.config, target=target)
            return self._grabber.grab()
        except TargetNotAttached as exc:
            raise PipelineError(str(exc)) from exc
        except CaptureError as exc:
            raise PipelineError(f"cannot capture the attached window: {exc}") from exc

    def _deliver(self, answer: Answer) -> tuple[DeliveryReport, str]:
        """Deliver the answer; a broken channel reports itself and loses nothing."""
        try:
            return self.router.deliver(answer), ""
        except Exception as exc:  # a channel failure must not lose the answer
            return DeliveryReport(), f"delivery failed: {type(exc).__name__}: {exc}"

    def _log(
        self,
        answer: Answer,
        completion: Completion,
        prompt: str,
        frame: Frame | None,
        report: DeliveryReport,
        notes: list[str],
        elapsed_ms: int,
    ) -> Mapping[str, object] | None:
        if not self.config.get("pipeline.log_requests", True):
            return None
        logger = self._request_log or RequestLog(
            max_entries=int(self.config.get("pipeline.log_max_entries", 1000))
        )
        record: dict[str, object] = {
            "time": answer.created_at,
            "version": __version__,
            "profile": answer.profile,
            "game": answer.game,
            "provider": answer.provider,
            "model": answer.model,
            "question": answer.question,
            "answer_chars": len(completion.text),
            "prompt_chars": len(prompt),
            "frame": f"{frame.width}x{frame.height}" if frame is not None else "none",
            "tokens": {
                "prompt": completion.usage.prompt_tokens,
                "completion": completion.usage.completion_tokens,
            },
            "latency_ms": completion.latency_ms,
            "elapsed_ms": elapsed_ms,
            "channels": report.summary(),
            "notes": notes_text(notes),
        }
        try:
            return logger.append(record)
        except OSError:
            return None


__all__ = [
    "DEFAULT_QUESTION",
    "AskOutcome",
    "Pipeline",
    "PipelineBusy",
    "PipelineError",
    "answer_language",
    "channel_line_limit",
]
