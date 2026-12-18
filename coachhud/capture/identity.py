"""Window identity: process name, title pattern, window class — and a cached handle.

Attachment is explicit: the user picks a window, the app stores what identifies it
(plus the native handle, as a cache), and later grabs only when that identity is
found again. Nothing is guessed, nothing falls back to the whole screen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from coachhud.capture.base import CaptureError, TargetNotAttached

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Iterable

    from coachhud.capture.targets import Target
    from coachhud.config import Config


#: Prefix of a native Win32 handle, so a cached handle never claims to be portable.
_HANDLE_PREFIX = "hwnd:"


class IdentityError(CaptureError):
    """The stored identity is not usable (for example an invalid title pattern)."""


def _normalise_process(name: str) -> str:
    """Compare process names without case or a trailing ``.exe``."""
    lowered = name.strip().casefold()
    return lowered[:-4] if lowered.endswith(".exe") else lowered


#: The name this application runs under, on every platform and in the packaged build.
OWN_PROCESS = "coachhud"


def is_own_window(target: Target) -> bool:
    """Return True for this application's own windows.

    Attaching one feeds the overlay back into the model: the coach then advises about its own
    advice and never sees the game. The picker, the ``--list-windows`` listing and the capture
    probe all call this one function, so a window the probe refuses can never be attached by
    hand either.
    """
    if _normalise_process(target.process or "") == OWN_PROCESS:
        return True
    return OWN_PROCESS in (target.title or "").casefold()


@dataclass(frozen=True)
class Identity:
    """What makes a window *that* window, as stored in the configuration."""

    process: str = ""
    title_regex: str = ""
    window_class: str = ""
    handle: str = ""
    _title: re.Pattern[str] | None = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.title_regex:
            return
        try:
            compiled = re.compile(self.title_regex, re.IGNORECASE)
        except re.error as exc:
            raise IdentityError(f"invalid title pattern {self.title_regex!r}: {exc}") from exc
        object.__setattr__(self, "_title", compiled)

    @property
    def has_constraints(self) -> bool:
        """Return True when at least one comparing rule was stored."""
        return bool(self.process or self.title_regex or self.window_class)

    @property
    def empty(self) -> bool:
        """Return True when nothing at all was stored."""
        return not self.has_constraints and not self.handle

    def matches(self, target: Target) -> bool:
        """Return True when every stored constraint matches the target."""
        if self.process and _normalise_process(self.process) != _normalise_process(target.process):
            return False
        if self.window_class and self.window_class.casefold() != target.window_class.casefold():
            return False
        return self._title is None or self._title.search(target.title) is not None

    def describe(self) -> str:
        """Return the identity in the form the doctor prints."""
        parts = []
        if self.process:
            parts.append(f"process {self.process}")
        if self.title_regex:
            parts.append(f"title /{self.title_regex}/")
        if self.window_class:
            parts.append(f"class {self.window_class}")
        if self.handle:
            parts.append(f"handle {self.handle} (cache)")
        return ", ".join(parts) or "nothing stored"

    @classmethod
    def from_config(cls, config: Config) -> Identity:
        """Build the identity stored in ``capture.target_*``."""
        hwnd = int(config.get("capture.target_hwnd", 0) or 0)
        stored = str(config.get("capture.target_handle", "") or "")
        return cls(
            process=str(config.get("capture.target_process", "") or ""),
            title_regex=str(config.get("capture.target_title_regex", "") or ""),
            window_class=str(config.get("capture.target_class", "") or ""),
            handle=stored or (f"hwnd:{hwnd}" if hwnd else ""),
        )

    @classmethod
    def from_target(cls, target: Target) -> Identity:
        """Build the identity the picker stores after an explicit choice."""
        return cls(
            process=target.process,
            window_class=target.window_class,
            handle=target.handle,
        )


def store_target(config: Config, target: Target) -> Identity:
    """Store a window the user picked explicitly, and return its identity.

    The picker and the first-run walkthrough both go through here, so "what is
    attached" is written in exactly one way: the process and the window class when
    they exist, a title pattern only for windows that have neither, and the native
    handle as a cache. Nothing is guessed and nothing falls back to the screen.
    """
    identity = Identity.from_target(target)
    config.set("capture.target_process", identity.process)
    config.set("capture.target_class", identity.window_class)
    config.set(
        "capture.target_title_regex",
        "" if identity.process or identity.window_class else re.escape(target.title),
    )
    handle = target.handle
    native = int(handle.split(":", 1)[1]) if handle.startswith(_HANDLE_PREFIX) else 0
    config.set("capture.target_hwnd", native)
    config.set("capture.target_handle", handle)
    return identity


def clear_target(config: Config) -> None:
    """Forget the stored window; nothing is attached until the user picks one again."""
    config.set("capture.target_process", "")
    config.set("capture.target_class", "")
    config.set("capture.target_title_regex", "")
    config.set("capture.target_hwnd", 0)
    config.set("capture.target_handle", "")


def resolve_target(candidates: Iterable[Target], identity: Identity) -> Target | None:
    """Find the attached window among the current candidates.

    The cached native handle is tried first because it is exact and cheap; when
    the window was recreated with a new handle, the stored process, title pattern
    and class decide, in that order of strictness.
    """
    windows = list(candidates)
    if identity.handle:
        for candidate in windows:
            if candidate.handle == identity.handle:
                return candidate
    if identity.has_constraints:
        for candidate in windows:
            if identity.matches(candidate):
                return candidate
    return None


def attach(config: Config, candidates: Iterable[Target]) -> Target:
    """Return the attached window or explain, actionably, that there is none."""
    identity = Identity.from_config(config)
    if identity.empty:
        raise TargetNotAttached(
            "no window is attached: pick one in the window picker, or store it with "
            "--set capture.target_process=... (see --list-windows)"
        )
    target = resolve_target(candidates, identity)
    if target is None:
        raise TargetNotAttached(
            f"no open window matches {identity.describe()}: open it again, run "
            "--list-windows, or re-attach it in the picker"
        )
    return target


__all__ = [
    "OWN_PROCESS",
    "Identity",
    "IdentityError",
    "attach",
    "clear_target",
    "is_own_window",
    "resolve_target",
]
