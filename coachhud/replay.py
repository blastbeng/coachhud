"""Play a recorded frame sequence through the real coaching loop and log the advice.

This is the harness the product is judged with, not a second pipeline: it builds the same
:class:`~coachhud.pipeline.Pipeline`, the same :class:`~coachhud.triggers.ContinuousMode`
and the same prompt the window uses, and swaps only the inputs at the process boundary —
the grabber (a recording instead of a window), the clock (a counter instead of a timer) and
the provider (the offline echo, or the configured profile). No display, no portal, no game,
no network, and no image written anywhere.

Why it exists: fixtures prove the loop runs, they do not prove the advice is worth reading.
A replay of real footage — a gameplay video extracted with ``ffmpeg``, a screen recording, a
folder of stills — can be run in seconds and compared with the previous run of the same
recording after a change to the prompt, the coaching policy or the provider.

Two entry points, one driver:

* :func:`run_replay` plays a recording (``coachhud --replay <dir>``,
  ``scripts/coach-replay.py --frames <dir>``);
* :func:`run_coach` ticks the same loop against the synthetic ``fake`` grabber with a fake
  clock (``coachhud --coach --ticks N``), which is how the loop itself is exercised without
  footage.

The advice log, one JSON object per line, carries what the scoring rubric asks for: the
frame, the full prompt the model saw (so "did the second advice build on the first" is an
assertion, not an impression), the advice, its fingerprint, the fingerprint of the advice it
repeats when it repeats one, and the timings.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coachhud.capture import FakeGrabber, create_replay_grabber, frame_paths, frames_directory
from coachhud.capture.base import CaptureError, Grabber
from coachhud.capture.replay import FRAMES_FOLDER
from coachhud.config import Config
from coachhud.delivery.history import HistoryStore
from coachhud.pipeline import Pipeline
from coachhud.pipeline.log import RequestLog
from coachhud.triggers import COACH_QUESTION, TriggerController
from coachhud.triggers.policy import fingerprint

#: Where a run writes its log when the caller names no folder. It is inside ``artifacts/``,
#: which is gitignored and purged by the harness, never part of the product path.
ARTIFACTS_DIR = Path(__file__).resolve().parents[1] / "artifacts" / "replay"

ADVICE_LOG = "advice.jsonl"
REPORT_FILE = "report.json"


class ReplayUnavailable(RuntimeError):
    """The run cannot start, with one of the PENDING reasons the report quotes verbatim."""


#: What a corpus entry must declare before a run may quote it as evidence: the contract's
#: ``meta.json`` clause, one field per line. It is checked rather than trusted, because
#: provenance nobody verifies is a comment, and a hash that is never recomputed cannot tell
#: a recording from a half-extracted one.
CORPUS_FIELDS = (
    "title",
    "genre",
    "slug",
    "source_url",
    "source_licence",
    "captured",
    "resolution",
    "fps",
    "frame_count",
    "source_sha256",
    "sequence_sha256",
    "expected_notices",
)


class CorpusMetadataError(ValueError):
    """A corpus entry's ``meta.json`` is incomplete, or no longer matches its frames."""


def sequence_digest(frames: Any) -> str:
    """Return the digest of a recorded sequence, from its frame names and their bytes.

    Defined once, here, because the number is written into ``meta.json`` when a recording is
    acquired and re-computed on every run afterwards: a second implementation would drift
    and the check would start failing on a recording nobody touched.
    """
    digest = hashlib.sha256()
    for frame in frames:
        path = Path(frame)
        digest.update(path.name.encode("utf-8"))
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def read_corpus_meta(directory: str | Path) -> dict[str, Any] | None:
    """Return a corpus entry's metadata, verified against the frames it describes.

    ``None`` when the recording carries no ``meta.json``, which is the ordinary case for a
    folder of stills: a plain vision smoke test has nothing to declare. A ``meta.json`` that
    exists is held to the contract — every field present, ``frame_count`` equal to the frames
    actually in the folder, ``sequence_sha256`` equal to their digest. A recording whose hash
    no longer matches is not the recording that was scored, so the run stops instead of
    quoting it as evidence.
    """
    frames = frames_directory(directory)
    entry = frames.parent if frames.name == FRAMES_FOLDER else frames
    meta = entry / "meta.json"
    if not meta.is_file():
        return None
    try:
        payload = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CorpusMetadataError(f"{meta}: unreadable metadata: {exc}") from exc
    if not isinstance(payload, dict):
        raise CorpusMetadataError(f"{meta}: metadata is not an object")
    for name in CORPUS_FIELDS:
        value = payload.get(name)
        if value is None or (not isinstance(value, (list, tuple, dict)) and not str(value).strip()):
            raise CorpusMetadataError(f"{meta}: missing {name}")
    if not payload["expected_notices"]:
        raise CorpusMetadataError(f"{meta}: expected_notices is empty")
    pictures = frame_paths(frames) if frames.is_dir() else ()
    if not pictures:
        return payload
    if str(payload["frame_count"]).strip() != str(len(pictures)):
        raise CorpusMetadataError(
            f"{meta}: frame_count {payload['frame_count']} but {len(pictures)} frame(s) present"
        )
    digest = sequence_digest(pictures)
    if str(payload["sequence_sha256"]).strip() != digest:
        raise CorpusMetadataError(
            f"{meta}: sequence_sha256 does not match the frames (found {digest})"
        )
    return payload


@dataclass(frozen=True)
class ReplayAdvice:
    """One advisory the loop produced, with everything the rubric scores."""

    index: int
    at_s: float
    frame: str
    advice: str
    fingerprint: str
    prompt: str
    latency_ms: int
    model: str = ""
    repeat_of: int = 0
    notes: tuple[str, ...] = ()

    @property
    def duplicated(self) -> bool:
        """Return True when this advice repeats an earlier one."""
        return self.repeat_of > 0

    def to_record(self) -> dict[str, Any]:
        """Return the JSON line written to ``advice.jsonl``."""
        return {
            "index": self.index,
            "at_s": round(self.at_s, 3),
            "frame": self.frame,
            "advice": self.advice,
            "fingerprint": self.fingerprint,
            "repeat_of": self.repeat_of,
            "latency_ms": self.latency_ms,
            "model": self.model,
            "notes": list(self.notes),
            "prompt": self.prompt,
        }


@dataclass
class ReplayReport:
    """What one run of the loop produced, printed by the CLI and written as JSON."""

    provider: str
    model: str
    frames: int
    fps: float
    duration_s: float
    ticks: int
    source: str = ""
    advisories: list[ReplayAdvice] = field(default_factory=list)
    out: Path | None = None
    state: str = ""
    reason: str = ""
    elapsed_s: float = 0.0
    suppressed: int = 0
    silent: int = 0
    #: What fed the loop: ``replay`` for a recorded frame directory, ``coach`` for the
    #: synthetic grabber. It decides the first summary line, because "0 frames at 1 fps
    #: (0.0s of footage)" is a lie when there is no footage: ``--coach`` has a tick count.
    source_kind: str = "replay"

    @property
    def repeats(self) -> int:
        """Return how many advisories repeated an earlier one verbatim."""
        return sum(1 for advice in self.advisories if advice.duplicated)

    @property
    def continuity(self) -> int:
        """Return how many advisories carried an earlier one in their prompt.

        This is the continuity assert in numbers: the second advisory on a sequence can only
        build on the first if the first was in the prompt it was rendered from.
        """
        count = 0
        seen: list[str] = []
        for advice in self.advisories:
            if any(earlier in advice.prompt for earlier in seen if earlier.strip()):
                count += 1
            seen.append(advice.advice)
        return count

    def summary(self) -> str:
        """Return the multi-line summary the CLI prints after a run."""
        prefix = self.source_kind
        if self.source_kind == "coach":
            # The synthetic run has no recording behind it: a frame count of zero would read
            # as "the grabber returned nothing", which is the opposite of what happened.
            head = f"{prefix}: {self.ticks} tick(s) on the synthetic grabber"
        else:
            head = (
                f"{prefix}: {self.frames} frame(s) at {self.fps:g} fps "
                f"({self.duration_s:.1f}s of footage), {self.ticks} tick(s)"
            )
        lines = [
            head,
            f"{prefix}: provider {self.provider}"
            + (f"/{self.model}" if self.model else "")
            + f", {len(self.advisories)} advisory(ies), {self.continuity} referencing an "
            "earlier one, "
            f"{self.repeats} repeat(s), {self.suppressed} duplicate(s) suppressed, "
            f"{self.silent} silent tick(s)",
        ]
        if self.state:
            lines.append(
                f"{prefix}: loop state {self.state}" + (f" ({self.reason})" if self.reason else "")
            )
        if self.out is not None:
            lines.append(f"{prefix}: log written to {self.out}")
        return "\n".join(lines)


def _echo_provider(config: Config) -> Any:
    """Return the offline provider the harness defaults to."""
    from coachhud.providers.echo import EchoProvider

    return EchoProvider(config)


def _provider_of(pipeline: Pipeline) -> tuple[str, str]:
    """Return the provider id and model actually used, without failing the run."""
    try:
        provider = pipeline.provider
    except Exception as exc:  # a provider that cannot be built is a PENDING, reported
        raise ReplayUnavailable(f"no model installed: {exc}") from exc
    return str(getattr(provider, "id", "echo")), str(getattr(provider, "model", ""))


def _drive(
    config: Config,
    grabber: Grabber,
    *,
    fps: float,
    provider: Any,
    out: Path | None,
    limit: int = 0,
    step_s: float | None = None,
    source_kind: str = "replay",
) -> ReplayReport:
    """Run the coaching loop over ``grabber`` with a fake clock; return what it advised."""
    clock_now = [0.0]

    def clock() -> float:
        return clock_now[0]

    # The run owns its continuity store and its request log: a replay started twice on the
    # same machine must produce the same log, so it never reads the advice of the previous
    # run out of the user's real history file.
    work = Path(out) if out is not None else Path(tempfile.mkdtemp(prefix="coachhud-replay-"))
    work.mkdir(parents=True, exist_ok=True)
    history = HistoryStore(path=work / "history.jsonl")
    history.clear()
    pipeline = Pipeline(
        config,
        provider=provider,
        grabber=grabber,
        history=history,
        request_log=RequestLog(work / "requests.jsonl", max_entries=1000),
    )
    provider_id, model = _provider_of(pipeline)

    def ask(question: str, **options: Any) -> Any:
        """One ask through the real pipeline, with the tools a replay must never touch off."""
        return pipeline.ask(
            question,
            # A replay must be reproducible and offline: the tools that reach the network or
            # the user's memory store are off, and the JSONL log stays the harness's own.
            search=False,
            memory=False,
            tools=False,
            deliver=False,
            **options,
        )

    controller = TriggerController(
        config,
        ask,
        attached=lambda: True,
        clock=clock,
        threaded=False,
        # The policy observes the frame at the current position and the ask consumes the very
        # same image, so a tick captures once and the model sees what the detector judged.
        probe=getattr(grabber, "peek", None),
        # A replay learns what it sees exactly like the app does, into the run's own store:
        # the same path, so the harness cannot drift away from the product.
        observer=pipeline.note_observed,
    )
    mode = controller.continuous
    mode.start()
    if mode.state != "running":
        raise ReplayUnavailable(f"the coaching loop could not start: {mode.reason}")

    advisories: list[ReplayAdvice] = []
    fingerprints: dict[str, int] = {}
    suppressed = 0
    silent = 0
    ticks = 0
    started = time.monotonic()
    steps = _steps(
        grabber,
        fps=fps,
        interval=float(mode.interval_s),
        limit=limit,
        step_s=step_s,
    )
    for at_s, frame_index in steps:
        if limit and len(advisories) >= limit:
            break
        clock_now[0] = at_s
        if frame_index is not None:
            _seek(grabber, frame_index)
        ticks += 1
        result = mode.tick()
        if not result.accepted:
            if mode.state != "running":
                break
            continue
        controller.coordinator.wait_idle(timeout=120.0)
        outcome = pipeline.last
        if outcome is None:  # pragma: no cover - accepted asks always leave an outcome
            continue
        if getattr(outcome, "silent", False):
            # The model found nothing to act on and said so: no advice, no channel, no log
            # entry. It is the quiet the product promises, counted apart from a duplicate.
            silent += 1
            continue
        if getattr(outcome, "suppressed", False):
            # The advice repeated one already given inside the TTL: the loop said nothing.
            suppressed += 1
            continue
        advice = _advice_from(outcome, len(advisories) + 1, at_s, fingerprints)
        fingerprints.setdefault(advice.fingerprint, advice.index)
        advisories.append(advice)
    elapsed = time.monotonic() - started
    final_state, final_reason = mode.state, mode.reason
    mode.stop("the recording ended")

    report = ReplayReport(
        provider=provider_id,
        model=model,
        frames=_frame_count(grabber),
        fps=fps,
        duration_s=_frame_count(grabber) / fps if fps else 0.0,
        ticks=ticks,
        source=str(getattr(grabber, "directory", "")),
        advisories=advisories,
        out=out,
        state=final_state,
        reason=final_reason,
        elapsed_s=elapsed,
        suppressed=suppressed,
        silent=silent,
        source_kind=source_kind,
    )
    _write(work, report)
    return report


def _steps(
    grabber: Grabber,
    *,
    fps: float,
    interval: float,
    limit: int,
    step_s: float | None = None,
) -> list[tuple[float, int | None]]:
    """Return ``(seconds, frame index)`` for every observation the run performs.

    A recording defines the timeline: one step per frame, at ``1 / fps`` seconds apart, which
    is how a ten-minute clip produces the same number of observations whatever the cadence.
    The synthetic grabber has no timeline, so its clock advances by ``step_s`` — the cadence
    and the cooldown — and covers enough ticks for ``limit`` advisories.
    """
    frames = _frame_count(grabber)
    if frames:
        return [(index / fps, index) for index in range(frames)]
    wanted = max(1, limit or 1)
    advance = max(1.0, float(step_s or interval))
    horizon = int((interval + advance) * (wanted + 2)) + 2
    return [(index * advance, None) for index in range(horizon)]


def _seek(grabber: Grabber, index: int) -> None:
    """Move a replay grabber to one frame when it supports it."""
    seek = getattr(grabber, "seek", None)
    if callable(seek):
        seek(index)


def _advice_from(outcome: Any, index: int, at_s: float, seen: dict[str, int]) -> ReplayAdvice:
    """Turn one completed ask into the record the rubric scores."""
    text = str(getattr(outcome, "text", "") or "").strip()
    digest = fingerprint(text)
    return ReplayAdvice(
        index=index,
        at_s=at_s,
        frame=_frame_label(outcome),
        advice=text,
        fingerprint=digest,
        repeat_of=seen.get(digest, 0),
        prompt=str(getattr(outcome, "prompt", "") or ""),
        latency_ms=int(getattr(outcome, "elapsed_ms", 0) or 0),
        model=str(getattr(getattr(outcome, "answer", None), "model", "") or ""),
        notes=tuple(getattr(outcome, "notes", ()) or ()),
    )


def _frame_label(outcome: Any) -> str:
    """Return the frame of one ask as ``WxH``, or ``none`` for a text-only ask."""
    size = getattr(outcome, "frame_size", None)
    return f"{size[0]}x{size[1]}" if size else "none"


def _frame_count(grabber: Grabber) -> int:
    """Return how many frames a grabber can play, zero when it is unbounded."""
    return len(getattr(grabber, "frames", ()) or ())


def _exhausted(grabber: Grabber) -> bool:
    """Return True when the grabber has nothing left to give."""
    return bool(getattr(grabber, "exhausted", False))


def _write(out: Path, report: ReplayReport) -> None:
    """Write ``advice.jsonl`` and ``report.json``, redacted like everything else."""
    from coachhud.security.redaction import redact_value

    out.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(redact_value(item.to_record()), ensure_ascii=False) for item in report.advisories
    ]
    (out / ADVICE_LOG).write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    payload = {
        "provider": report.provider,
        "model": report.model,
        "frames": report.frames,
        "fps": report.fps,
        "duration_s": round(report.duration_s, 3),
        "ticks": report.ticks,
        "source": report.source,
        "advisories": len(report.advisories),
        "continuity_references": report.continuity,
        "repeats": report.repeats,
        "suppressed": report.suppressed,
        "silent": report.silent,
        "state": report.state,
        "reason": report.reason,
    }
    (out / REPORT_FILE).write_text(
        json.dumps(redact_value(payload), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def default_out(directory: str | Path) -> Path:
    """Return the default log folder for one recording, under ``artifacts/replay``."""
    name = Path(str(directory)).expanduser().resolve().name or "replay"
    return ARTIFACTS_DIR / name


def run_replay(
    config: Config,
    directory: str | Path,
    *,
    fps: float = 1.0,
    offline: bool = True,
    out: Path | None = None,
    limit: int = 0,
    provider: Any = None,
) -> ReplayReport:
    """Play one recording through the real coaching loop.

    ``offline`` keeps the run on the deterministic echo provider; ``offline=False`` uses the
    configured profile, which is how a real model is judged on real footage. ``provider``
    injects a scripted model for a test: the canned answers let continuity and duplicate
    suppression be asserted on distinct advice instead of one repeated sentence. A missing
    recording or a model that cannot be built raises :class:`ReplayUnavailable` carrying a
    PENDING reason from the report vocabulary, never a crash.
    """
    # A corpus entry declares its provenance; a declared one is verified before it is played,
    # so a recording whose frames were replaced cannot pass as the one that was scored.
    read_corpus_meta(directory)
    try:
        grabber = create_replay_grabber(directory, fps=fps, config=config)
    except CaptureError as exc:
        raise ReplayUnavailable(f"no footage available: {exc}") from exc
    if not grabber.available():
        raise ReplayUnavailable(f"no footage available: {directory} holds no frames")
    chosen = provider or (_echo_provider(config) if offline else None)
    return _drive(
        config,
        grabber,
        fps=fps,
        provider=chosen,
        out=default_out(directory) if out is None else out,
        limit=limit,
    )


def run_coach(
    config: Config,
    *,
    ticks: int = 3,
    offline: bool = True,
    out: Path | None = None,
    provider: Any = None,
) -> ReplayReport:
    """Tick the coaching loop against the synthetic grabber, with a fake clock.

    This is the loop a runner can always execute: no recording, no display, no provider
    account. It proves the scheduler, the debounce and the one-request-in-flight rule, and it
    prints what it advised, which a fixture-only test cannot.
    """
    grabber = FakeGrabber(animate=True)
    provider = provider or (_echo_provider(config) if offline else None)
    # The synthetic timeline advances by the shipped cooldown, so the run exercises the real
    # cadence instead of asking on consecutive seconds and proving nothing.
    reader = getattr(config, "coach_value", None)
    read = reader if callable(reader) else lambda key, default: config.get(f"coach.{key}", default)
    gap = float(read("advice_min_gap_s", 45) or 45)
    interval = float(read("tick_interval_s", 4) or 4)
    report = _drive(
        config,
        grabber,
        fps=1.0,
        provider=provider,
        out=out,
        limit=max(1, int(ticks)),
        step_s=max(interval, gap),
        source_kind="coach",
    )
    return report


__all__ = [
    "ADVICE_LOG",
    "ARTIFACTS_DIR",
    "COACH_QUESTION",
    "CORPUS_FIELDS",
    "REPORT_FILE",
    "CorpusMetadataError",
    "ReplayAdvice",
    "ReplayReport",
    "ReplayUnavailable",
    "default_out",
    "fingerprint",
    "read_corpus_meta",
    "run_coach",
    "run_replay",
    "sequence_digest",
]
