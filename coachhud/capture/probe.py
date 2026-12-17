"""The opportunistic live capture probe: prove real pixels, on a window you confirm.

This is not a gate. Every automated check runs on the ``fake`` backend and on
fixture frames, so nothing in CI depends on a game being open or a display being
attached. The probe is the other half: it takes a *real* window that already
exists on screen, reads one frame through the documented capture API, asserts on
it and throws it away.

What it never does, by construction rather than by intention:

* it never launches, resumes or foregrounds anything — there is no launcher code
  in this package, and the hygiene gate fails the build if one appears;
* it never captures without confirmation: a window is selected by the user, from
  the candidate list, either through ``--probe-window`` on the command line or
  through the Window page, and a run with no explicit choice captures nothing;
* it never sends the frame anywhere: the request it makes runs with the ``echo``
  provider against a copy of the configuration with search, memory, MCP and
  delivery switched off, so the answer is produced locally and nothing leaves the
  machine;
* it never keeps the frame, unless ``--debug-capture`` asked for it, and then only
  inside ``artifacts/capture-probe/``, which is gitignored and purged at the start
  of every run.

Windows of processes known to be kernel anti-cheat are dropped from the candidate
list with one log line and no drama: the app does not interact with an anti-cheat,
and a probe must never be the reason someone is looking at a ban appeal. Windows of an
``online`` profile are never offered either: that profile is excluded from every
automated validation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import ImageStat

from coachhud.capture.base import CaptureError, Frame, Grabber, now
from coachhud.capture.grabbers import DEFAULT_MAX_WIDTH
from coachhud.capture.identity import _normalise_process, is_own_window
from coachhud.capture.targets import Target, filter_targets, is_portal_target

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Iterable, Sequence

    from coachhud.config import Config

_LOGGER = logging.getLogger(__name__)

#: Below this standard deviation a frame is uniform enough to be called blank.
BLANK_STDDEV = 1.0

#: Aspect-ratio slack between the window rectangle and the frame we received.
ASPECT_TOLERANCE = 0.03

#: Slack on the width between the window rectangle and the frame we received. The client
#: rectangle is reported in physical pixels while the capture API returns the surface the
#: compositor produced, and rounding at a non-100% DPI factor adds a pixel at each edge: a
#: 1908px window on a 125% desktop came back 1910px wide, which is rounding, not a capture of
#: the frame. A real mismatch — the window frame included, a region off by a strip — is an
#: order of magnitude larger, so 0.2% with a 2px floor still catches it.
WIDTH_TOLERANCE_PX = 2
WIDTH_TOLERANCE_RATIO = 0.002

#: Desktop and shell processes: their windows are never a game.
SYSTEM_PROCESSES = frozenset(
    {
        "explorer",
        "gnome-shell",
        "gnome-software",
        "plasmashell",
        "kwin_x11",
        "kwin_wayland",
        "xfdesktop",
        "xfce4-panel",
        "mate-panel",
        "cinnamon",
        "lxsession",
        "lxpanel",
        "polybar",
        "waybar",
        "conky",
        "openbox",
        "i3",
        "sway",
        "dwm",
        "awesome",
        "systemsettings",
        "gnome-control-center",
        "xdg-desktop-portal-gnome",
        "xdg-desktop-portal-kde",
    }
)

#: Processes and window classes shipped by kernel-level anti-cheat products.
#: A candidate owned by one of them is dropped without comment beyond a log line.
ANTI_CHEAT_PROCESSES = frozenset(
    {
        "easyanticheat",
        "easyanticheat_eos",
        "easyanticheat_epicgames",
        "beservice",
        "battleye",
        "vgc",
        "vgtray",
        "gameguard",
        "gamemon",
        "gamemon64",
        "npggnt",
        "xigncode",
        "xhunter1",
        "faceitclient",
        "faceitac",
        "eseaclient",
        "pnkbstrb",
        "pnkbstrk",
        "mhyprot",
        "mhyprot2",
        "ricochet",
    }
)

DEFAULT_QUESTION = "Does the frame reach the pipeline? Answer in one short sentence."


class ProbeError(RuntimeError):
    """The probe itself is misconfigured (not a capture failure)."""


@dataclass(frozen=True)
class Candidate:
    """One window the probe would be allowed to look at, with why it is one."""

    target: Target
    reason: str = "ordinary application window"

    def describe(self) -> str:
        """Return the line offered to the user for confirmation."""
        return f"{self.target.describe()} — {self.reason}"


@dataclass(frozen=True)
class ProbeResult:
    """The outcome of one probe: a status, the checks that ran and one reason."""

    status: str
    reason: str = ""
    target: Target | None = None
    frame: Frame | None = None
    window: str = ""
    checks: tuple[str, ...] = ()
    notes: tuple[str, ...] = field(default_factory=tuple)
    saved_to: str = ""

    @property
    def passed(self) -> bool:
        """Return True when the probe captured and validated a real frame."""
        return self.status == "PASS"

    def line(self) -> str:
        """Return the single report line the contract asks for."""
        if self.passed:
            return f"capture-probe: PASS (window: {self.window})"
        return f"capture-probe: PENDING ({self.reason})"


def _process_of(target: Target) -> str:
    """Return the target's process name, normalised for comparison."""
    return _normalise_process(target.process or "")


def is_anti_cheat(target: Target) -> bool:
    """Return True when the window belongs to a known kernel anti-cheat."""
    return _process_of(target) in ANTI_CHEAT_PROCESSES


def is_system_window(target: Target) -> bool:
    """Return True for desktop, shell and panel windows."""
    return _process_of(target) in SYSTEM_PROCESSES


def synthetic_reason(target: Target, declared: Sequence[str]) -> str:
    """Return why this window is one of the declared synthetic test targets, empty if not.

    The synthetic targets exist because a real game is not required to validate capture: the
    harness may open exactly one ordinary window — ``notepad`` on Windows, ``xterm`` on Linux —
    and the probe must be able to offer it. Matching is on the **process name**, whole or as a
    prefix (``notepad`` reaches ``notepad.exe``), and never on the title: a substring match over
    the title would turn one short entry into an offer for every window on the desktop, which is
    the direction a probe must never widen itself. The safety filters still own the answer: an
    anti-cheat window, a window of an ``online`` profile, this app's own window and a desktop or
    shell window are never offered, synthetic or not, and a window the compositor does not show
    never reaches this function.
    """
    process = _process_of(target)
    if not process or is_own_window(target) or is_system_window(target):
        return ""
    for entry in declared:
        name = _normalise_process(str(entry).strip())
        if not name or "/" in name or "\\" in name:
            continue
        if process == name or process.startswith(name):
            return f"a declared synthetic test target ({entry})"
    return ""


def looks_like_game(target: Target) -> bool:
    """Return True for an ordinary application window that could be a game.

    The probe has no list of games and refuses to guess one: what it can say is
    that a window is not the desktop, not a shell panel, not this app and not an
    anti-cheat. The user's confirmation is what makes the rest explicit.
    """
    if is_portal_target(target):
        return True
    if not (target.title or target.process):
        return False
    if is_system_window(target) or is_own_window(target) or is_anti_cheat(target):
        return False
    return target.width >= 320 and target.height >= 200


def clean_allowlist_entry(text: str) -> tuple[str, str]:
    """Return one allowlist entry in its stored form, and the rule it breaks.

    The allowlist holds process names and title substrings, matched case-insensitively
    against the window. It is not a path and not a glob: an entry with a separator or a
    wildcard would be stored and then match nothing for the rest of the profile's life,
    which is a silence nobody can debug. So it is refused, with the reason the page turns
    into a sentence, and the same rule filters a hand-written ``config.toml``.
    """
    value = text.strip().strip("\"'").strip()
    if not value:
        return "", "empty"
    if "/" in value or "\\" in value:
        return "", "path"
    if any(token in value for token in ("*", "?", "[")):
        return "", "wildcard"
    return value, ""


def online_guard(
    config: Config,
) -> tuple[tuple[tuple[str, str], ...], tuple[object, str] | None]:
    """Return the filters that keep every window of an ``online`` profile out of the probe.

    A profile stores the human game name and its play context, never a process, so a
    window is matched by the profile's ``game`` name against its title, process, class
    and handle. The active profile also owns the stored capture identity — the window the
    picker attached for it — and while that profile is ``online`` the identity is a marker
    too. An ``online`` profile is excluded from every automated validation, so no window
    matched here is ever offered by the probe.
    """
    from coachhud.capture.identity import Identity
    from coachhud.config.model import ConfigError
    from coachhud.profiles import summaries

    markers: list[tuple[str, str]] = []
    for profile in summaries(config):
        if not profile.online:
            continue
        game = profile.game.strip().casefold()
        if game:
            markers.append((game, profile.name))
    identity: tuple[object, str] | None = None
    try:
        active = config.profile()
    except ConfigError:
        active = {}
    if str(active.get("context", "singleplayer") or "singleplayer") == "online":
        stored = Identity.from_config(config)
        if not stored.empty:
            identity = (stored, config.active_profile)
    return tuple(dict.fromkeys(markers)), identity


def _online_profile_of(
    target: Target,
    online: Sequence[tuple[str, str]],
    identity: object,
    identity_profile: str,
) -> str:
    """Return the online profile a window belongs to, or an empty string."""
    haystack = f"{target.handle} {target.process} {target.title} {target.window_class}".casefold()
    for needle, profile in online:
        if needle and needle in haystack:
            return profile
    matches = getattr(identity, "matches", None)
    if callable(matches) and matches(target):
        return identity_profile
    return ""


def candidates_of(
    targets: Iterable[Target],
    *,
    allowlist: Sequence[str] = (),
    synthetic: Sequence[str] = (),
    online: Sequence[tuple[str, str]] = (),
    online_identity: tuple[object, str] | None = None,
) -> tuple[list[Candidate], list[str]]:
    """Return the confirmable candidates and the notes about what was dropped.

    ``allowlist`` holds process names or title substrings the user added on
    purpose; when it is not empty, only matching windows survive. ``synthetic``
    holds the declared synthetic test targets (``probe.synthetic_targets``): a
    window owned by one of them is offered whatever the allowlist says, because
    the harness must be able to validate capture with no game open. Anti-cheat
    windows are dropped first and reported as one quiet note. A window that
    belongs to an ``online`` profile (``online`` markers and the active online
    profile's stored identity) is never a candidate, allowlist or synthetic or not.
    """
    wanted = [
        cleaned.casefold()
        for cleaned in (clean_allowlist_entry(item)[0] for item in allowlist)
        if cleaned
    ]
    # An allowlist the user wrote stays a filter even when every entry is junk: widening
    # the list to every window because a typo was dropped would offer more than was asked
    # for, which is the one direction a probe must never move in by itself.
    restricting = bool(wanted) or any(str(item).strip() for item in allowlist)
    usable = filter_targets(targets, include_minimized=False)
    identity, identity_profile = online_identity if online_identity is not None else (None, "")
    kept: list[Candidate] = []
    notes: list[str] = []
    for target in usable:
        if is_anti_cheat(target):
            process = target.process or target.handle
            notes.append(f"skipped {process}: a kernel anti-cheat owns that window")
            _LOGGER.info("capture-probe: skipping anti-cheat window %s", process)
            continue
        blocked = _online_profile_of(target, online, identity, identity_profile)
        if blocked:
            process = target.process or target.handle
            notes.append(
                f"excluded {process}: its window belongs to the online profile "
                f"{blocked!r}; automated capture validation never reads it"
            )
            _LOGGER.info("capture-probe: excluding window of online profile %s", blocked)
            continue
        if restricting:
            declared = synthetic_reason(target, synthetic)
            if declared:
                kept.append(Candidate(target, declared))
                continue
            haystack = f"{target.process} {target.title} {target.window_class}".casefold()
            if not any(item in haystack for item in wanted):
                continue
            kept.append(Candidate(target, "on your probe allowlist"))
            continue
        declared = synthetic_reason(target, synthetic)
        if declared:
            kept.append(Candidate(target, declared))
            continue
        if looks_like_game(target):
            kept.append(Candidate(target))
    return kept, notes


def pick_candidate(candidates: Iterable[Candidate], window: str) -> Candidate | None:
    """Return the candidate the user named, by handle first and then by substring."""
    name = (window or "").strip()
    if not name:
        return None
    for candidate in candidates:
        if candidate.target.handle == name:
            return candidate
    lowered = name.casefold()
    for candidate in candidates:
        target = candidate.target
        haystack = f"{target.title} {target.process} {target.window_class}".casefold()
        if lowered in haystack:
            return candidate
    return None


def _aspect(size: tuple[int, int]) -> float:
    """Return width divided by height, guarding against a zero height."""
    return size[0] / size[1] if size[1] else 0.0


def _checks_for(target: Target, frame: Frame, max_width: int) -> list[str]:
    """Assert on the frame we received, returning a human line per check."""
    checks = [f"frame: {frame.width}x{frame.height} from {frame.source}"]
    deviation = ImageStat.Stat(frame.image.convert("L")).stddev[0]
    if deviation < BLANK_STDDEV:
        raise ProbeError(
            "blank frame: the window-capture API returned one flat colour — an "
            "exclusive-fullscreen or protected window looks like this; switch the "
            "game to borderless windowed"
        )
    checks.append(f"not blank: pixel deviation {deviation:.1f}")
    if frame.width > max_width:
        raise ProbeError(f"frame {frame.width}px wide exceeds the {max_width}px cap")
    checks.append(f"width {frame.width} <= {max_width} cap")
    if is_portal_target(target) or not target.width or not target.height:
        checks.append("region crop: the size check is the user's region")
        return checks
    expected = min(target.width, max_width)
    tolerance = max(WIDTH_TOLERANCE_PX, round(expected * WIDTH_TOLERANCE_RATIO))
    if abs(frame.width - expected) > tolerance:
        raise ProbeError(
            f"frame is {frame.width}px wide but the window is {target.width}px "
            f"wide and the cap is {max_width}px"
        )
    frame_aspect = _aspect((frame.width, frame.height))
    target_aspect = _aspect(target.size)
    if abs(frame_aspect - target_aspect) > ASPECT_TOLERANCE:
        raise ProbeError(
            f"frame aspect {frame_aspect:.3f} does not match the window "
            f"{target_aspect:.3f}: the capture is not the client area"
        )
    checks.append(f"client area matches the window ({target.width}x{target.height})")
    return checks


class _FrozenGrabber:
    """Hand one already-captured frame to the pipeline, without grabbing again."""

    name = "capture-probe"

    def __init__(self, frame: Frame) -> None:
        self.frame = frame

    def available(self) -> bool:
        """Always available: the frame is already in memory."""
        return True

    def describe(self) -> str:
        """Describe the frozen frame for a log line."""
        return f"one frozen probe frame {self.frame.width}x{self.frame.height}"

    def grab(self) -> Frame:
        """Return the captured frame and nothing else."""
        return self.frame


def _echo_config(config: Config) -> Config:
    """Return a copy of the config that cannot leave the machine or write anything."""
    from coachhud.config import Config

    local = Config.from_dict(config.to_dict())
    local.set("provider.id", "echo")
    local.set("provider.model", "")
    local.set("provider.base_url", "")
    local.set("delivery.channels", [])
    local.set("pipeline.log_requests", False)
    for key in ("search.enabled", "memory.enabled", "memory.autocapture", "mcp.enabled"):
        local.set(key, False)
    return local


def _ask_echo(config: Config, frame: Frame) -> str:
    """Push the frame through the local pipeline, answering with the echo provider."""
    from coachhud.pipeline import Pipeline

    pipeline = Pipeline(_echo_config(config), grabber=_FrozenGrabber(frame))
    outcome = pipeline.ask(DEFAULT_QUESTION, include_frame=True, deliver=False)
    return outcome.describe()


def _prepare_debug_dir(directory: Path) -> Path:
    """Purge and recreate the debug directory; it is the only place a frame is written."""
    directory.mkdir(parents=True, exist_ok=True)
    for stale in directory.glob("*.png"):
        stale.unlink(missing_ok=True)
    return directory


def save_debug_frame(frame: Frame, directory: Path, *, prefix: str = "probe") -> str:
    """Write the frame inside the debug directory and return the path.

    The directory is the bounded one the harness owns: it is purged first, so a run
    leaves one frame behind instead of a pile, and the containment check means a
    caller cannot aim the write somewhere else through the name. ``prefix`` separates
    the two producers, the probe and ``--capture``, inside their own folders.
    """
    _prepare_debug_dir(directory)
    path = (directory / f"{prefix}-{int(now())}.png").resolve()
    if not path.is_relative_to(directory.resolve()):
        raise ProbeError(f"refusing to write {path}: outside {directory}")
    frame.image.save(path)
    return str(path)


def run_probe(
    config: Config,
    *,
    grabber: Grabber | None = None,
    targets: Iterable[Target] | None = None,
    window: str = "",
    consented: bool = False,
    allowlist: Sequence[str] | None = None,
    synthetic: Sequence[str] | None = None,
    debug_dir: Path | None = None,
    ask: bool = True,
) -> ProbeResult:
    """Probe one confirmed window; never raises for a missing window or a failed grab.

    ``window`` is a handle or a substring of the title, process or class. Both
    ``window`` and ``consented`` are required: the probe never picks a window by
    itself, and a run without an explicit choice captures nothing at all.
    ``synthetic`` defaults to ``probe.synthetic_targets``, the declared harness
    windows, so a probe run on a desktop with no game still has a candidate.
    """
    notes: list[str] = []
    allow = tuple(
        allowlist if allowlist is not None else (config.get("capture.probe_allowlist") or ())
    )
    declared_synthetic = tuple(
        synthetic if synthetic is not None else (config.get("probe.synthetic_targets") or ())
    )
    if not window.strip() and not consented:
        return ProbeResult(
            status="PENDING",
            reason=(
                "no window confirmed — pass --probe-window <title-substring> or use "
                "the probe button in the Window page; nothing was captured"
            ),
        )

    from coachhud.capture.factory import create_grabber, enumerate_windows

    if targets is None:
        try:
            targets = enumerate_windows(config)
        except CaptureError as exc:
            return ProbeResult(status="PENDING", reason=str(exc))

    online, online_identity = online_guard(config)
    candidates, excluded = candidates_of(
        targets,
        allowlist=allow,
        synthetic=declared_synthetic,
        online=online,
        online_identity=online_identity,
    )
    notes.extend(excluded)
    if not candidates:
        return ProbeResult(
            status="PENDING",
            reason="no candidate window (nothing visible matches; see --list-windows)",
            notes=tuple(notes),
        )

    if window.strip():
        chosen = pick_candidate(candidates, window)
        if chosen is None:
            described = "; ".join(candidate.describe() for candidate in candidates)
            return ProbeResult(
                status="PENDING",
                reason=f"no candidate matches {window!r} (candidates: {described})",
                notes=tuple(notes),
            )
    else:
        return ProbeResult(
            status="PENDING",
            reason="no window chosen from the candidate list",
            notes=tuple(notes),
        )

    target = chosen.target
    try:
        active = grabber or create_grabber(config, target=target)
        frame = active.grab()
    except CaptureError as exc:
        return ProbeResult(
            status="PENDING",
            reason=str(exc),
            target=target,
            window=target.process,
            notes=tuple(notes),
        )

    max_width = int(config.get("capture.max_width", DEFAULT_MAX_WIDTH) or DEFAULT_MAX_WIDTH)
    try:
        checks = _checks_for(target, frame, max_width)
    except ProbeError as exc:
        return ProbeResult(
            status="PENDING",
            reason=str(exc),
            target=target,
            frame=frame,
            window=target.process or target.label,
            notes=tuple(notes),
        )

    if ask:
        try:
            notes.append(f"request: {_ask_echo(config, frame)} (echo provider, nothing sent)")
            checks.append("pipeline: frame accepted, echo answer returned")
        except Exception as exc:  # a probe never fails the app
            return ProbeResult(
                status="PENDING",
                reason=f"the pipeline refused the frame: {type(exc).__name__}: {exc}",
                target=target,
                frame=frame,
                window=target.process or target.label,
                checks=tuple(checks),
                notes=tuple(notes),
            )

    saved = ""
    if debug_dir is not None:
        try:
            saved = save_debug_frame(frame, Path(debug_dir))
            notes.append(f"frame kept for debugging: {saved}")
        except (OSError, ProbeError) as exc:
            return ProbeResult(
                status="PENDING",
                reason=f"cannot keep the frame: {exc}",
                target=target,
                frame=frame,
                window=target.process or target.label,
                checks=tuple(checks),
                notes=tuple(notes),
            )

    return ProbeResult(
        status="PASS",
        target=target,
        frame=frame,
        window=target.process or target.label,
        checks=tuple(checks),
        notes=tuple(notes),
        saved_to=saved,
    )


__all__ = [
    "ANTI_CHEAT_PROCESSES",
    "BLANK_STDDEV",
    "DEFAULT_QUESTION",
    "SYSTEM_PROCESSES",
    "Candidate",
    "ProbeError",
    "ProbeResult",
    "candidates_of",
    "clean_allowlist_entry",
    "is_anti_cheat",
    "is_own_window",
    "is_system_window",
    "looks_like_game",
    "online_guard",
    "pick_candidate",
    "run_probe",
    "synthetic_reason",
]
