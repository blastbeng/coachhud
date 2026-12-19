"""The coaching policy: when the coach speaks, when it stays quiet, and why it waits.

This is the part that makes continuous coaching a coach instead of a timer. Every tick
hands the policy one frame; the policy answers a single question — *is there anything worth
saying now?* — and the loop only asks the model when the answer is yes.

The rules, in the order they are applied:

* **Warm-up** — a loading screen, a cutscene fade or the instant the window appears is not a
  moment to coach: the first frames are observed and nothing is said until the screen has
  produced at least one meaningful change.
* **Change** — a downscaled grayscale thumbnail of the frame is compared with the previous
  one, and the local OCR reading of the visible text is compared with the previous reading.
  Under ``coach.change_threshold`` with no change in the extracted text the screen is
  considered static and the coach is silent; a static screen for long enough is reported as
  *stuck*, which is information, not an excuse to talk.
* **Debounce** — a change must persist for ``coach.debounce_ticks`` observations before the
  coach may speak, so a single-frame flicker that returns to the previous screen produces
  no advice.
* **Cooldown** — a floor on how often the coach speaks (``coach.advice_min_gap_s``) plus a
  per-minute and per-hour ceiling, so a fast-changing scene cannot turn the coach into a
  commentator.
* **Dedupe** — every advice is fingerprinted; the same advice inside
  ``coach.fingerprint_ttl_s`` is suppressed before it reaches any channel.
* **Typed pauses** — paused is a state with a reason the UI shows, never a stale "thinking".
  The reasons are the ones the product promises: user, target lost, exclusive fullscreen,
  provider unreachable (with a retry delay), budget exhausted, safe-mode, model unloaded and
  needs setup.

Nothing here captures, sends or draws: the policy reads one already-captured frame and never
keeps an image on disk. Its observation window is bounded by count and age and lives in
memory only.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from PIL import Image

from coachhud.triggers.ocr import Reading
from coachhud.triggers.tracker import FrameTracker, Tracked

#: The state machine the indicator paints.
ARMED = "armed"
OBSERVING = "observing"
THINKING = "thinking"
ADVISING = "advising"
PAUSED = "paused"

#: Typed pause reasons. A pause always names one of these, and the UI shows it verbatim.
PAUSE_USER = "user paused"
PAUSE_TARGET_LOST = "target lost or minimised"
PAUSE_FULLSCREEN = "exclusive fullscreen"
PAUSE_PROVIDER = "provider unreachable"
PAUSE_BUDGET = "budget exhausted"
PAUSE_SAFE_MODE = "safe-mode"
PAUSE_MODEL_UNLOADED = "model unloaded"
PAUSE_NEEDS_SETUP = "needs setup"

PAUSE_REASONS = (
    PAUSE_USER,
    PAUSE_TARGET_LOST,
    PAUSE_FULLSCREEN,
    PAUSE_PROVIDER,
    PAUSE_BUDGET,
    PAUSE_SAFE_MODE,
    PAUSE_MODEL_UNLOADED,
    PAUSE_NEEDS_SETUP,
)

#: What the policy decided for one tick.
ADVISE = "advise"
WAIT = "wait"

#: The thumbnail is small on purpose: the change signal is about *whether* the screen moved,
#: not about reading it. 32x32 is 1024 bytes per observation, so a bounded window costs nothing.
THUMB_SIZE = (32, 32)
#: Per-channel difference under which a pixel is considered unchanged. Compression noise and
#: a blinking cursor must not look like a new scene.
PIXEL_DELTA = 16

#: Scene labels that mean the player is not in gameplay: menus, tutorial and pause screens
#: (and loading or cutscene screens reported as scenes). They do not silence the coach — a
#: level-up screen still deserves help — they lower the cadence: the floor between two
#: advices becomes :meth:`CoachingPolicy.passive_gap_s`, three times the configured gap with
#: a two-minute floor, so a blinking cursor or a scrolling menu cannot turn the coach into a
#: narrator.
PASSIVE_SCENE_WORDS = ("pause", "menu", "tutorial", "settings", "options", "loading", "cutscene")
PASSIVE_GAP_FACTOR = 3.0
PASSIVE_GAP_FLOOR_S = 120.0


def is_passive_scene(scene: str) -> bool:
    """Return True when a scene label describes a menu, tutorial, pause or loading screen."""
    collapsed = " ".join(str(scene or "").lower().split())
    if not collapsed:
        return False
    return any(word in collapsed for word in PASSIVE_SCENE_WORDS)


#: One advice kept short in the prompt: the continuity is the point, not the full text.
ADVICE_CHARS = 240
#: How much of a frame's extracted text a single entry of the window carries. The visible text
#: is what the coach recognises a screen by ("quest log open: find the smith"), not a transcript.
OBSERVATION_TEXT_CHARS = 160

_WORDS = re.compile(r"[^0-9a-z\u00c0-\u024f ]+")


def _elapsed(seconds: float) -> str:
    """Return a compact, clock-free duration: ``0.4s``, ``12s``, ``3min``."""
    value = max(0.0, float(seconds))
    if value < 1:
        return f"{value:.1f}s"
    if value < 120:
        return f"{int(value)}s"
    return f"{value / 60:.0f}min"


def fingerprint(text: str) -> str:
    """Return the stable fingerprint of one piece of advice.

    Case, punctuation and spacing are normalised first: "Turn left at the arch." said twice is
    a repeat, and two different sentences must not collide.
    """
    normalised = " ".join(_WORDS.sub(" ", text.lower()).split())
    return hashlib.sha1(normalised.encode("utf-8")).hexdigest()[:16]


def thumbnail(image: Image.Image) -> bytes:
    """Return the downscaled grayscale signature of one frame."""
    small = image.convert("L").resize(THUMB_SIZE, Image.Resampling.BILINEAR)
    return small.tobytes()


def change_ratio(previous: bytes | None, current: bytes) -> float:
    """Return the share of pixels that changed beyond :data:`PIXEL_DELTA`.

    1.0 when there is no previous frame: the first observation is, by definition, new.
    """
    if previous is None or len(previous) != len(current):
        return 1.0
    changed = sum(
        1
        for before, after in zip(previous, current, strict=False)
        if abs(before - after) >= PIXEL_DELTA
    )
    return changed / len(current) if current else 0.0


def difference_ratio(before: Image.Image, after: Image.Image) -> float:
    """Return the same signal from two images, for callers that keep the frames."""
    first = thumbnail(before)
    second = thumbnail(after)
    return change_ratio(first, second)


@dataclass(frozen=True)
class Decision:
    """What one observation means: speak now, or wait with a reason."""

    action: str
    reason: str = ""
    change: float = 0.0
    changed: bool = False

    @property
    def advise(self) -> bool:
        """Return True when the coach should ask the model."""
        return self.action == ADVISE


@dataclass(frozen=True)
class Observation:
    """One frame as the continuity window remembers it (never the pixels, only the signal).

    ``thumb`` is the change signature: it is kept so the comparison needs no second capture,
    and it is a 32x32 grayscale signature, never the screenshot. ``scene`` and ``text`` are
    what the model read on that frame in its own reply — a short scene label and the visible
    text (HUD, quest log, subtitles, menus, numbers, item and ability names). They are filled
    a moment after the observation, once the advice for that frame exists, and they are what
    makes the window say "the same quest log entry is still open" instead of only "12% of the
    pixels moved".
    """

    at: float
    change: float
    changed: bool
    size: tuple[int, int]
    thumb: bytes = b""
    scene: str = ""
    text: str = ""
    #: True when ``scene`` and ``text`` came from the optional local OCR pass on this
    #: frame, rather than from the model's reply on the frame before it. The model's
    #: reading replaces the local one when it arrives, so a disagreement is never hidden.
    ocr: bool = False


@dataclass(frozen=True)
class AdviceRecord:
    """One advice the coach gave, kept for dedupe and continuity."""

    at: float
    text: str
    fingerprint: str


@dataclass(frozen=True)
class PolicyStatus:
    """Everything the indicator and the log need to describe the coach in one shot."""

    state: str
    reason: str = ""
    change: float = 0.0
    advisories: int = 0
    suppressed: int = 0
    dropped: int = 0
    last_advice: str = ""
    window: int = 0

    @property
    def paused(self) -> bool:
        """Return True while the coach is in a typed pause."""
        return self.state == PAUSED


@dataclass
class CoachingPolicy:
    """Decide whether a tick deserves advice, and remember what was already said."""

    # Cadence (seconds). The tick interval is also the policy's clock granularity.
    tick_interval_s: float = 4.0
    change_threshold: float = 0.02
    debounce_ticks: int = 2
    min_gap_s: float = 45.0
    per_minute: int = 6
    per_hour: int = 60
    fingerprint_ttl_s: float = 900.0
    warmup_frames: int = 2
    stuck_after_s: float = 90.0
    frames_per_minute: int = 6
    # Bounds of the rolling window: count and age, never an image on disk.
    window_size: int = 60
    window_ttl_s: float = 600.0
    clock: Callable[[], float] = time.monotonic
    #: Identity and geometry of the moving regions, kept across ticks. It never labels
    #: anything: the model does that, and the tracker is what makes "the same object"
    #: mean the same thing on the next tick.
    tracker: FrameTracker = field(default_factory=FrameTracker, repr=False)

    observations: deque[Observation] = field(default_factory=lambda: deque(maxlen=60))
    advice: deque[AdviceRecord] = field(default_factory=lambda: deque(maxlen=60))
    _previous: bytes | None = field(default=None, init=False)
    _previous_reading: tuple[str, str] | None = field(default=None, init=False)
    _anchor_signature: bytes | None = field(default=None, init=False)
    _anchor_reading: tuple[str, str] | None = field(default=None, init=False)
    _pending_ticks: int = field(default=0, init=False)
    _stable_since: float | None = field(default=None, init=False)
    # `None` is "never advised", not `0.0`: the loop is driven by a fake clock that
    # starts at zero in `--coach`, in the replay harness and in every test, and a zero
    # sentinel would make the first advice indistinguishable from no advice at all —
    # which silently switched the cooldown off for the whole run.
    #: When a frame was handed to the model, newest last. The cost ceiling is a rate over
    #: this, because a screenshot that the model answers with the same sentence again still
    #: cost a request.
    _sends: deque[float] = field(default_factory=lambda: deque(maxlen=240), init=False)
    _last_advice_at: float | None = field(default=None, init=False)
    _last_advice_text: str = field(default="", init=False)
    _pause_reason: str = field(default="", init=False)
    _resume_at: float = field(default=0.0, init=False)
    _thinking: bool = field(default=False, init=False)
    _suppressed: int = field(default=0, init=False)
    _dropped: int = field(default=0, init=False)
    _advisories: int = field(default=0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def passive_gap_s(self) -> float:
        """Return the lowered cadence used while a menu/tutorial/pause scene is on screen."""
        return max(PASSIVE_GAP_FLOOR_S, self.min_gap_s * PASSIVE_GAP_FACTOR)

    @classmethod
    def from_config(
        cls, config: object, clock: Callable[[], float] = time.monotonic
    ) -> CoachingPolicy:
        """Build the policy from the ``coach`` section, with the shipped defaults."""

        def value(key: str, default: object) -> object:
            reader = getattr(config, "coach_value", None)
            if callable(reader):
                return reader(key, default)
            getter = getattr(config, "get", None)
            return getter(f"coach.{key}", default) if callable(getter) else default

        policy = cls(
            tick_interval_s=float(value("tick_interval_s", 4)),
            change_threshold=float(value("change_threshold", 0.02)),
            debounce_ticks=int(value("debounce_ticks", 2)),
            min_gap_s=float(value("advice_min_gap_s", 45)),
            per_minute=int(value("advice_per_minute", 6)),
            per_hour=int(value("advice_per_hour", 60)),
            fingerprint_ttl_s=float(value("fingerprint_ttl_s", 900)),
            warmup_frames=int(value("warmup_frames", 2)),
            stuck_after_s=float(value("stuck_after_s", 90)),
            frames_per_minute=int(value("frames_per_minute", 6)),
            clock=clock,
        )
        policy.observations = deque(maxlen=max(1, int(value("observation_window", 60))))
        return policy

    # -- observation ----------------------------------------------------------

    def observe(
        self,
        image: Image.Image,
        now: float | None = None,
        ocr: Reading | None = None,
    ) -> Decision:
        """Read one frame and decide whether the coach should speak now.

        ``ocr`` is the optional local pass's reading of *this* frame. It is stored on the
        observation so ``{{observation}}`` can carry the visible text before the model
        answers, and a change in that visible text or scene label counts as a change even
        when the pixel ratio is under ``change_threshold``. A change must then persist for
        ``debounce_ticks`` observations before the coach may speak, so a single-frame
        flicker that returns to the previous screen produces no advice.
        """
        at = self.clock() if now is None else now
        signature = thumbnail(image)
        reading = ocr if ocr is not None else Reading()
        scene = " ".join(str(reading.scene or "").split())[:80]
        text = " ".join(str(reading.text or "").split())[:400]
        local = bool(scene or text)
        has_reading = ocr is not None
        current_reading = (scene, text) if has_reading else None
        with self._lock:
            previous_signature = self._previous
            previous_reading = self._previous_reading
            change = change_ratio(previous_signature, signature)
            self._previous = signature
            text_changed = bool(
                has_reading and previous_reading is not None and current_reading != previous_reading
            )
            if has_reading:
                self._previous_reading = current_reading
            changed = change >= self.change_threshold or text_changed
            self.observations.append(
                Observation(
                    at,
                    change,
                    changed,
                    (image.width, image.height),
                    signature,
                    scene,
                    text,
                    local,
                )
            )
            # Identity and geometry of what moved, for the prompt and for the learner. It
            # runs on every frame, including the paused and warm-up ones: a track that
            # existed before a pause is still the same object when the coach resumes.
            self.tracker.update(image, at)
            self._prune(at)
            if self._pause_reason:
                self._settle(signature, current_reading, has_reading)
                return Decision(WAIT, self._pause_reason, change, changed)
            if len(self.observations) <= self.warmup_frames:
                self._settle(signature, current_reading, has_reading)
                return Decision(
                    WAIT,
                    f"warming up: {len(self.observations)} of {self.warmup_frames} frames",
                    change,
                    changed,
                )
            if changed or self._pending_ticks:
                held = self._debounce(
                    signature,
                    previous_signature,
                    previous_reading,
                    current_reading,
                    has_reading,
                    changed,
                    change,
                )
                if held is not None:
                    return held
            else:
                self._settle(signature, current_reading, has_reading)
                if self._stable_since is None:
                    self._stable_since = at
                stable_for = at - self._stable_since
                if stable_for >= self.stuck_after_s:
                    return Decision(
                        WAIT,
                        f"the screen has not changed for {int(stable_for)}s",
                        change,
                        changed,
                    )
                return Decision(WAIT, "the screen has not changed", change, changed)
            self._stable_since = None
            if self._last_advice_at is not None:
                prior_scene = self.observations[-2].scene if len(self.observations) >= 2 else ""
                # This frame's local reading wins when it exists; without one, the previous
                # frame's scene (model reply or local pass) is the best available signal.
                current_scene = scene if (scene or local) else prior_scene
                passive = is_passive_scene(current_scene)
                gap = self.passive_gap_s() if passive else self.min_gap_s
                if at - self._last_advice_at < gap:
                    remaining = int(gap - (at - self._last_advice_at))
                    if passive:
                        return Decision(
                            WAIT,
                            f"menu, tutorial or pause scene: cadence lowered, "
                            f"cooling down: {remaining}s",
                            change,
                            changed,
                        )
                    return Decision(WAIT, f"cooling down: {remaining}s", change, changed)
            if self._count(self.advice, at, 60) >= self.per_minute:
                return Decision(WAIT, "per-minute advice cap reached", change, changed)
            if self._count(self.advice, at, 3600) >= self.per_hour:
                return Decision(WAIT, "per-hour advice cap reached", change, changed)
            # Counted on what was *sent*, not on what was said: a duplicate is only caught
            # after the model answered it, so a cap read from the advice would let a screen
            # that never settles spend the whole budget on answers nobody hears.
            if self._sends_inside(at) >= self.frames_per_minute:
                return Decision(WAIT, "frames-per-minute cap reached", change, changed)
            return Decision(ADVISE, "", change, True)

    def _settle(
        self,
        signature: bytes,
        current_reading: tuple[str, str] | None,
        has_reading: bool,
    ) -> None:
        """Make the current frame the settled anchor the next flicker is compared with."""
        self._pending_ticks = 0
        self._anchor_signature = signature
        self._anchor_reading = current_reading if has_reading else None

    def _differs_from_anchor(
        self,
        signature: bytes,
        current_reading: tuple[str, str] | None,
        has_reading: bool,
    ) -> bool:
        """Return True when the current frame still differs from the settled anchor."""
        if (
            self._anchor_signature is not None
            and change_ratio(self._anchor_signature, signature) >= self.change_threshold
        ):
            return True
        return bool(
            has_reading
            and self._anchor_reading is not None
            and current_reading != self._anchor_reading
        )

    def _debounce(
        self,
        signature: bytes,
        previous_signature: bytes | None,
        previous_reading: tuple[str, str] | None,
        current_reading: tuple[str, str] | None,
        has_reading: bool,
        changed: bool,
        change: float,
    ) -> Decision | None:
        """Hold a change until it persists for ``debounce_ticks`` observations.

        Returns ``None`` when the change is confirmed and the caller may apply the cooldown
        and cap guards, or the WAIT decision that keeps the coach quiet. The anchor is the
        frame before the change: a flicker returns to it and cancels, while a screen that
        stays at the new state (or keeps moving away from it) confirms after N frames.
        """
        ticks = max(1, int(self.debounce_ticks))
        if ticks <= 1 or previous_signature is None:
            # One changed tick is enough, or there is no earlier frame to return to.
            self._settle(signature, current_reading, has_reading)
            return None
        if self._pending_ticks == 0:
            self._anchor_signature = previous_signature
            self._anchor_reading = previous_reading
            self._pending_ticks = 1
            return Decision(
                WAIT,
                f"waiting for the change to settle (debounce): 1 of {ticks} frames",
                change,
                changed,
            )
        if not self._differs_from_anchor(signature, current_reading, has_reading):
            self._pending_ticks = 0
            return Decision(WAIT, "the change did not persist (debounce)", change, False)
        self._pending_ticks += 1
        if self._pending_ticks < ticks:
            return Decision(
                WAIT,
                f"waiting for the change to settle (debounce): "
                f"{self._pending_ticks} of {ticks} frames",
                change,
                changed,
            )
        self._settle(signature, current_reading, has_reading)
        return None

    # -- advice ---------------------------------------------------------------

    def note_seen(self, scene: str, text: str, now: float | None = None) -> None:
        """Attach what the model read on the last frame to its slot in the window.

        The observation is appended when the frame is judged; the model's reading of it exists
        only when its reply arrives, which is a moment later (and on a slow model, seconds
        later). Attaching it here rather than rewriting :meth:`observe` keeps the change signal
        untouched and still gives the next tick "now" and "before": the scene label and the
        visible text of every frame already seen, with the advice given for it.
        """
        scene = " ".join(str(scene or "").split())[:80]
        text = " ".join(str(text or "").split())[:400]
        if not scene and not text:
            return
        with self._lock:
            if not self.observations:
                return
            last = self.observations[-1]
            # The model's reading wins over the local OCR pass: the frame is authoritative
            # and the pass is only a hint. Once a reply exists for the frame, its source
            # is the model and the local marker is cleared.
            self.observations[-1] = replace(last, scene=scene or last.scene, text=text, ocr=False)

    def allow_advice(self, text: str, now: float | None = None) -> bool:
        """Record one advice and return False when it repeats a recent one.

        The pipeline calls this immediately before delivering, so a duplicate never reaches
        the overlay, the voice or the history; it is counted instead and reported.
        """
        at = self.clock() if now is None else now
        digest = fingerprint(text)
        with self._lock:
            self._thinking = False
            for record in self.advice:
                # A TTL of zero is the documented way to switch dedupe off.
                if (
                    self.fingerprint_ttl_s > 0
                    and record.fingerprint == digest
                    and at - record.at <= self.fingerprint_ttl_s
                ):
                    self._suppressed += 1
                    return False
            self.advice.append(AdviceRecord(at, text, digest))
            self._last_advice_at = at
            self._last_advice_text = text
            self._advisories += 1
            self._prune(at)
            return True

    def note_advice(self, text: str) -> None:
        """Record an advice that was delivered outside :meth:`allow_advice` (the ask path)."""
        self.allow_advice(text)

    def begin_thinking(self, now: float | None = None) -> None:
        """Mark that one request is now in flight, and record it as a frame sent."""
        at = self.clock() if now is None else now
        with self._lock:
            self._thinking = True
            self._sends.append(at)

    def _sends_inside(self, now: float, window_s: float = 60.0) -> int:
        """Return how many frames went to the model in the last ``window_s`` seconds."""
        return sum(1 for at in self._sends if now - at <= window_s)

    def finished_thinking(self) -> None:
        """Mark that the in-flight request ended, delivered or refused."""
        with self._lock:
            self._thinking = False

    def note_dropped(self) -> int:
        """Count a tick dropped because one request was still in flight; return the total."""
        with self._lock:
            self._dropped += 1
            return self._dropped

    # -- pause state ----------------------------------------------------------

    def pause(self, reason: str, *, retry_in_s: float = 0.0) -> str:
        """Enter a typed pause; return the reason the indicator shows."""
        text = reason if reason in PAUSE_REASONS else reason.strip() or PAUSE_USER
        with self._lock:
            self._pause_reason = text
            self._thinking = False
            self._resume_at = self.clock() + retry_in_s if retry_in_s > 0 else 0.0
        return text

    def resume(self) -> None:
        """Leave a typed pause; the previous observing state comes back on its own."""
        with self._lock:
            self._pause_reason = ""
            self._resume_at = 0.0
            self._stable_since = None
            self._pending_ticks = 0

    @property
    def paused(self) -> bool:
        """Return True while the coach is in a typed pause."""
        return bool(self._pause_reason)

    @property
    def pause_reason(self) -> str:
        """Return the typed pause reason, empty when the coach is running."""
        return self._pause_reason

    def due_for_resume(self, now: float | None = None) -> bool:
        """Return True when a provider backoff elapsed and the coach may retry alone."""
        at = self.clock() if now is None else now
        return bool(self._resume_at and at >= self._resume_at)

    @property
    def resume_at(self) -> float:
        """Return when the retry is due, zero when there is no retry pending."""
        return self._resume_at

    # -- window ---------------------------------------------------------------

    def recent(self, limit: int = 0) -> tuple[Observation, ...]:
        """Return the rolling window, oldest first, optionally only the last ``limit``."""
        items = tuple(self.observations)
        return items[-limit:] if limit and limit > 0 else items

    def recent_advice(self, limit: int = 0) -> tuple[AdviceRecord, ...]:
        """Return the advice already given, oldest first, optionally only the last ``limit``."""
        items = tuple(self.advice)
        return items[-limit:] if limit and limit > 0 else items

    # -- what the prompt sees -------------------------------------------------

    def observation_text(self, now: float | None = None) -> str:
        """Describe this frame for the prompt's ``{{observation}}`` block.

        The frame's measurements are always there: size, change signal, how long the screen has
        been still and how much advice this sitting already produced. What the model read on the
        frame is added from the previous tick's reply — the scene label and the visible text —
        so the block says which screen the coach is looking at instead of describing pixels the
        model can see for itself. When there is no reading yet (the first frame of a sitting, or
        a model that did not report one) the block says so plainly.
        """
        at = self.clock() if now is None else now
        with self._lock:
            if not self.observations:
                return ""
            last = self.observations[-1]
            stable_for = at - self._stable_since if self._stable_since is not None else 0.0
            lines = [
                f"frame: {last.size[0]}x{last.size[1]}, captured {_elapsed(at - last.at)} ago",
                f"change since the previous frame: {last.change:.0%} "
                f"(threshold {self.change_threshold:.0%})",
            ]
            if stable_for > 0:
                lines.append(f"the screen has not changed for {_elapsed(stable_for)}")
            if self._advisories:
                lines.append(f"advice already given in this sitting: {self._advisories}")
            scene_where = (
                "read locally on this frame" if last.ocr else "as read on the previous frame"
            )
            text_where = "locally on this frame" if last.ocr else "on the previous frame"
            if last.scene:
                lines.append(f"scene, {scene_where}: {last.scene}")
            if last.text:
                lines.append(f"text read {text_where}: {last.text}")
            else:
                lines.append(
                    "visible text: nothing was read on the previous frame — read what you can "
                    "on this screenshot and start the reply with the scene line"
                )
            tracks = self.track_lines(at)
            if tracks:
                # Identity and geometry only, and never a label: the tracker tells the coach
                # that this region is the same object it saw a moment ago, so "the same four
                # minions" and "the thing that just moved" are two different statements.
                lines.append("regions the tracker kept in view (they are not named):")
                lines.extend(tracks)
            return "\n".join(lines)

    def track_lines(self, now: float | None = None, limit: int = 3) -> list[str]:
        """Return the printable lines about the tracked regions, strongest first."""
        return self.tracker.lines(now, limit)

    def promotable_tracks(self, now: float | None = None) -> tuple[Tracked, ...]:
        """Return the tracks that earned a learned fact and have not had one yet."""
        return self.tracker.promotable(now)

    def recent_text(self, now: float | None = None, limit: int = 6) -> str:
        """Return the bounded window of earlier observations, oldest first, for ``{{recent}}``.

        Each entry is the change signal plus what the model read on that frame, so the coach can
        compare now with before: the same quest log entry still open, the same menu, the same
        enemy. The reading is the model's own summary of a frame, bounded by
        :func:`coachhud.pipeline.seen.split_seen`, and it enters the prompt fenced like every
        other block.
        """
        at = self.clock() if now is None else now
        with self._lock:
            earlier = list(self.observations)[:-1]
            if not earlier:
                return ""
            lines = []
            for observation in earlier[-max(1, limit) :]:
                label = "changed" if observation.changed else "static"
                line = (
                    f"{_elapsed(at - observation.at)} ago: "
                    f"{observation.change:.0%} of the screen changed ({label})"
                )
                if observation.scene:
                    line += f"; scene: {observation.scene}"
                if observation.text:
                    line += f"; text: {observation.text[:OBSERVATION_TEXT_CHARS]}"
                lines.append(line)
            return "\n".join(lines)

    def advice_text(self, now: float | None = None, limit: int = 5) -> str:
        """Return the advice already given, oldest first, for ``{{advice_history}}``.

        The fingerprint rides along: it is how a repeat is recognised, and the prompt tells
        the model to build on an entry rather than say it again.
        """
        at = self.clock() if now is None else now
        with self._lock:
            records = list(self.advice)[-max(1, limit) :]
        lines = [
            f"[{_elapsed(at - record.at)} ago · #{record.fingerprint}] "
            f"{' '.join(record.text.split())[:ADVICE_CHARS]}"
            for record in records
        ]
        return "\n".join(lines)

    def status(self, now: float | None = None) -> PolicyStatus:
        """Return the state the indicator paints, with the reason it is in it."""
        at = self.clock() if now is None else now
        with self._lock:
            if self._pause_reason:
                state = PAUSED
            elif self._thinking:
                state = THINKING
            elif (
                self._last_advice_at is not None
                and at - self._last_advice_at < self.tick_interval_s
            ):
                state = ADVISING
            elif self.observations:
                state = OBSERVING
            else:
                state = ARMED
            return PolicyStatus(
                state=state,
                reason=self._pause_reason,
                change=self.observations[-1].change if self.observations else 0.0,
                advisories=self._advisories,
                suppressed=self._suppressed,
                dropped=self._dropped,
                last_advice=self._last_advice_text,
                window=len(self.observations),
            )

    def reset(self) -> None:
        """Forget the window, the advice and the counters, as a new target requires."""
        with self._lock:
            self.observations.clear()
            self.advice.clear()
            self._sends.clear()
            self._previous = None
            self._previous_reading = None
            self._anchor_signature = None
            self._anchor_reading = None
            self._pending_ticks = 0
            self._stable_since = None
            self._last_advice_at = None
            self._last_advice_text = ""
            self._pause_reason = ""
            self._resume_at = 0.0
            self._thinking = False
            self._suppressed = 0
            self._dropped = 0
            self._advisories = 0
        # A new target is a new scene: nothing tracked before it is the same object now.
        self.tracker.reset()

    # -- internals ------------------------------------------------------------

    @staticmethod
    def _count(records: deque[AdviceRecord], now: float, window_s: float) -> int:
        """Return how many records fall inside the last ``window_s`` seconds."""
        return sum(1 for record in records if now - record.at <= window_s)

    def _prune(self, now: float) -> None:
        """Drop observations and advice older than their TTL, keeping both bounded."""
        while self.observations and now - self.observations[0].at > self.window_ttl_s:
            self.observations.popleft()
        while self.advice and now - self.advice[0].at > max(
            self.fingerprint_ttl_s, self.window_ttl_s
        ):
            self.advice.popleft()


def pause_reason_for_error(message: str) -> str:
    """Map a provider failure onto the typed pause reason the UI shows.

    A failure is never an exception in the loop: it becomes one of the states the product
    promises, and the caller decides when to retry.
    """
    text = (message or "").lower()
    if "budget" in text or "cap reached" in text or "spent" in text:
        return PAUSE_BUDGET
    if "none of the installed models" in text or "needs setup" in text or "no model" in text:
        return PAUSE_NEEDS_SETUP
    if "accept images" in text or "cannot see" in text or "vision model" in text:
        # Vision is required: a model that cannot see the screen is a setup problem, and
        # the fix is a vision model, not a retry.
        return PAUSE_NEEDS_SETUP
    if "model unloaded" in text or "unloaded" in text:
        return PAUSE_MODEL_UNLOADED
    if "fullscreen" in text:
        return PAUSE_FULLSCREEN
    if "not attached" in text or "no window" in text or "minimi" in text:
        return PAUSE_TARGET_LOST
    return PAUSE_PROVIDER


def pause_reason_for_exception(error: BaseException) -> str:
    """Map a raised failure onto the typed pause reason, by type first and text second.

    Two of the pauses the product promises are conditions the capture layer knows, not
    sentences it prints: a window in exclusive fullscreen and a window that went away. They
    are matched on the class, so the reason never depends on the wording of an error string,
    which changes with the platform and the language. Everything else falls back to the
    message mapping, because a provider error is only known by what it says.
    """
    from coachhud.capture.base import ExclusiveFullscreen, TargetNotAttached
    from coachhud.pipeline.runner import PipelineBudgetSpent
    from coachhud.providers.budget import BudgetExceeded

    if isinstance(error, ExclusiveFullscreen):
        return PAUSE_FULLSCREEN
    if isinstance(error, TargetNotAttached):
        return PAUSE_TARGET_LOST
    # The budget sentence is translated, so "budget" is not in it in every language: the
    # refused request is recognised by the exception, and by the one a wrapper keeps as its
    # cause, never by the words the user reads.
    cause: BaseException | None = error
    while cause is not None:
        if isinstance(cause, (BudgetExceeded, PipelineBudgetSpent)):
            return PAUSE_BUDGET
        cause = cause.__cause__
    return pause_reason_for_error(str(error))


__all__ = [
    "ADVISE",
    "ADVISING",
    "ARMED",
    "OBSERVING",
    "PAUSED",
    "PAUSE_BUDGET",
    "PAUSE_FULLSCREEN",
    "PAUSE_MODEL_UNLOADED",
    "PAUSE_NEEDS_SETUP",
    "PAUSE_PROVIDER",
    "PAUSE_REASONS",
    "PAUSE_SAFE_MODE",
    "PAUSE_TARGET_LOST",
    "PAUSE_USER",
    "THINKING",
    "WAIT",
    "AdviceRecord",
    "CoachingPolicy",
    "Decision",
    "Observation",
    "PolicyStatus",
    "change_ratio",
    "difference_ratio",
    "fingerprint",
    "pause_reason_for_error",
    "pause_reason_for_exception",
    "thumbnail",
]
