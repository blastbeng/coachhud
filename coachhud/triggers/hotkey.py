"""The optional Ask now accelerator: one parser, one binding, no input synthesis.

A hotkey is an accelerator, never a requirement: *Ask now* is a button, and it
works with no hotkey configured. CoachHUD binds the combination with the
documented call of each platform — ``RegisterHotKey`` on Windows, ``XGrabKey``
on X11, the ``GlobalShortcuts`` portal on Wayland — the same user-mode mechanism
any overlay uses. Nothing else: no keyboard hook, no observation of what you
type, and no synthesised key press — see ``docs/fair-play.md``.
"""

from __future__ import annotations

import contextlib
import ctypes
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
PM_REMOVE = 0x0001

# One id per process: a second binding replaces the first, it never stacks.
HOTKEY_ID = 0xC0AC

MODIFIER_ALIASES = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "option": "alt",
    "shift": "shift",
    "win": "meta",
    "meta": "meta",
    "super": "meta",
    "cmd": "meta",
    "command": "meta",
}

MODIFIER_ORDER = ("ctrl", "alt", "shift", "meta")
MODIFIER_LABELS = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "meta": "Win"}
MODIFIER_FLAGS = {
    "ctrl": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "meta": MOD_WIN,
}

# Named keys, lower-case spelling accepted, canonical spelling returned.
NAMED_KEYS: dict[str, tuple[str, int]] = {
    "backspace": ("Backspace", 0x08),
    "tab": ("Tab", 0x09),
    "enter": ("Enter", 0x0D),
    "return": ("Enter", 0x0D),
    "escape": ("Escape", 0x1B),
    "esc": ("Escape", 0x1B),
    "space": ("Space", 0x20),
    "pageup": ("PageUp", 0x21),
    "page up": ("PageUp", 0x21),
    "pagedown": ("PageDown", 0x22),
    "page down": ("PageDown", 0x22),
    "end": ("End", 0x23),
    "home": ("Home", 0x24),
    "left": ("Left", 0x25),
    "up": ("Up", 0x26),
    "right": ("Right", 0x27),
    "down": ("Down", 0x28),
    "insert": ("Insert", 0x2D),
    "ins": ("Insert", 0x2D),
    "delete": ("Delete", 0x2E),
    "del": ("Delete", 0x2E),
}

FUNCTION_KEY = re.compile(r"f([1-9]|1[0-9]|2[0-4])")

#: The label the desktop shows for the two accelerators where the *system* owns the binding
#: (the GlobalShortcuts portal lists them in the desktop's own shortcut settings).
ASK_LABEL = "CoachHUD: Ask now"
STOP_LABEL = "CoachHUD: stop speaking"

KEY_HINT = "A-Z, 0-9, F1-F24 or one of: " + ", ".join(
    sorted({canonical for canonical, _ in NAMED_KEYS.values()})
)


class HotkeyError(ValueError):
    """An accelerator that cannot be parsed or bound; the message says how to fix it."""


@dataclass(frozen=True)
class Hotkey:
    """One parsed accelerator, e.g. ``Ctrl+Alt+H``."""

    key: str
    ctrl: bool = False
    alt: bool = False
    shift: bool = False
    meta: bool = False

    @property
    def text(self) -> str:
        """Return the canonical spelling, modifiers first."""
        parts = [MODIFIER_LABELS[name] for name in MODIFIER_ORDER if getattr(self, name)]
        parts.append(self.key)
        return "+".join(parts)

    @property
    def modifiers(self) -> tuple[str, ...]:
        """Return the modifiers in canonical order."""
        return tuple(name for name in MODIFIER_ORDER if getattr(self, name))

    @property
    def is_function_key(self) -> bool:
        """Return True for F1-F24, the only keys allowed without a modifier."""
        return FUNCTION_KEY.fullmatch(self.key.lower()) is not None

    def describe(self) -> str:
        """Return a human-readable, printable description."""
        return self.text


def _canonical_key(token: str, text: str) -> str:
    cleaned = token.strip()
    lowered = cleaned.lower()
    if lowered in NAMED_KEYS:
        return NAMED_KEYS[lowered][0]
    if len(cleaned) == 1 and cleaned.isalnum():
        return cleaned.upper()
    function = FUNCTION_KEY.fullmatch(lowered)
    if function:
        return f"F{function.group(1)}"
    raise HotkeyError(f"{text!r}: unknown key {token!r}; use {KEY_HINT}")


def parse(text: str) -> Hotkey | None:
    """Parse an accelerator such as ``Ctrl+Alt+H``; empty text means no hotkey.

    A plain letter or digit is refused on purpose: it would be captured
    system-wide while the app runs and the game would stop receiving it. Add a
    modifier, or use a function key.
    """
    raw = (text or "").strip()
    if not raw:
        return None

    parts = [part.strip() for part in raw.split("+")]
    if any(not part for part in parts):
        raise HotkeyError(f"{text!r}: empty part around '+'; write it as Ctrl+Alt+H")

    *modifier_parts, key_part = parts
    flags: dict[str, bool] = {}
    for part in modifier_parts:
        name = MODIFIER_ALIASES.get(part.lower())
        if name is None:
            raise HotkeyError(f"{text!r}: unknown modifier {part!r}; use Ctrl, Alt, Shift or Win")
        if name in flags:
            raise HotkeyError(f"{text!r}: {MODIFIER_LABELS[name]} is listed twice")
        flags[name] = True

    key = _canonical_key(key_part, text)
    hotkey = Hotkey(
        key=key,
        ctrl=flags.get("ctrl", False),
        alt=flags.get("alt", False),
        shift=flags.get("shift", False),
        meta=flags.get("meta", False),
    )
    if not hotkey.modifiers and not hotkey.is_function_key:
        raise HotkeyError(
            f"{text!r}: a plain key would be captured system-wide while the app runs; "
            "add Ctrl, Alt, Shift or Win, or use F1-F24"
        )
    return hotkey


def virtual_key(hotkey: Hotkey) -> int:
    """Return the Win32 virtual-key code for a parsed hotkey."""
    key = hotkey.key
    lowered = key.lower()
    if lowered in NAMED_KEYS:
        return NAMED_KEYS[lowered][1]
    function = FUNCTION_KEY.fullmatch(lowered)
    if function:
        return 0x70 + int(function.group(1)) - 1
    return ord(key.upper())


def windows_binding(hotkey: Hotkey) -> tuple[int, int]:
    """Return the ``(modifiers, virtual key)`` pair for ``RegisterHotKey``."""
    modifiers = MOD_NOREPEAT
    for name in hotkey.modifiers:
        modifiers |= MODIFIER_FLAGS[name]
    return modifiers, virtual_key(hotkey)


class HotkeyBackend(Protocol):
    """How an accelerator is bound to a callback."""

    name: str

    def available(self) -> bool:
        """Return True when this platform can bind a system-wide hotkey."""

    def bind(self, hotkey: Hotkey, callback: Callable[[], None]) -> None:
        """Bind one accelerator; raise :class:`HotkeyError` when it is refused."""

    def unbind(self) -> None:
        """Release the accelerator; safe to call when nothing is bound."""

    def describe(self) -> str:
        """Return the backend and its binding state, printable in a report."""

    def close(self) -> None:
        """Release everything this backend holds."""


class NullHotkeyBackend:
    """A backend that binds nothing and says why, instead of failing silently."""

    name = "none"

    def __init__(self, reason: str = "") -> None:
        self.reason = reason or "no system-wide hotkey backend on this platform"

    def available(self) -> bool:
        """Return False: this backend never binds."""
        return False

    def bind(self, hotkey: Hotkey, callback: Callable[[], None]) -> None:
        """Refuse the binding with an actionable message."""
        raise HotkeyError(self.reason)

    def unbind(self) -> None:
        """Nothing is bound, so there is nothing to release."""

    def describe(self) -> str:
        """Return the reason this platform cannot bind."""
        return self.reason

    def close(self) -> None:
        """Nothing to close."""


class Win32HotkeyBackend:
    """System-wide hotkey through ``RegisterHotKey`` and a message pump thread.

    ``RegisterHotKey`` is the documented, non-elevated Win32 call every overlay
    uses. The pump calls ``PeekMessageW`` on its own thread, so the binding never
    needs a window and never installs a keyboard hook.
    """

    name = "RegisterHotKey"

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._hotkey: Hotkey | None = None
        self._callback: Callable[[], None] | None = None
        self._error = ""

    def available(self) -> bool:
        """Return True on Windows, where ``RegisterHotKey`` exists."""
        return sys.platform == "win32"

    def bind(self, hotkey: Hotkey, callback: Callable[[], None]) -> None:
        """Bind the accelerator, or raise with the reason Windows refused it."""
        if not self.available():
            raise HotkeyError("system-wide hotkeys are Windows-only in this build")
        with self._lock:
            self._release_locked()
            self._hotkey = hotkey
            self._callback = callback
            self._error = ""
            self._ready.clear()
            self._stop.clear()
            self._thread = threading.Thread(target=self._pump, name="coachhud-hotkey", daemon=True)
            self._thread.start()
            self._ready.wait(2.0)
            error = self._error
        if error:
            with self._lock:
                self._release_locked()
            raise HotkeyError(error)

    def _pump(self) -> None:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        hotkey = self._hotkey
        assert hotkey is not None  # set by bind before the thread starts
        modifiers, key = windows_binding(hotkey)
        if not user32.RegisterHotKey(None, HOTKEY_ID, modifiers, key):
            self._error = (
                f"Windows refused {hotkey.text}: another program already owns that "
                "combination, choose a different one"
            )
            self._ready.set()
            return
        self._ready.set()
        try:
            while not self._stop.is_set():
                message = wintypes.MSG()
                if user32.PeekMessageW(ctypes.byref(message), None, 0, 0, PM_REMOVE):
                    if message.message == WM_HOTKEY and message.wParam == HOTKEY_ID:
                        callback = self._callback
                        if callback is not None:
                            with contextlib.suppress(Exception):
                                callback()
                else:
                    self._stop.wait(0.05)
        finally:
            user32.UnregisterHotKey(None, HOTKEY_ID)

    def _release_locked(self) -> None:
        thread = self._thread
        if thread is not None:
            self._stop.set()
            if thread is not threading.current_thread():
                thread.join(2.0)
            self._thread = None
        self._hotkey = None
        self._callback = None

    def unbind(self) -> None:
        """Release the accelerator and stop the pump thread."""
        with self._lock:
            self._release_locked()

    def describe(self) -> str:
        """Return the backend and the accelerator it holds, if any."""
        if self._hotkey is None:
            return f"{self.name}: not bound"
        return f"{self.name}: {self._hotkey.text}"

    def close(self) -> None:
        """Release the accelerator; alias of :meth:`unbind` for channel symmetry."""
        self.unbind()


def create_hotkey_backend(label: str = ASK_LABEL) -> HotkeyBackend:
    """Return the best backend this platform offers, or a backend that explains why not.

    ``label`` is what a desktop that owns the binding shows the user: it only matters for the
    Wayland portal, where the shortcut appears in the desktop's own settings list.
    """
    if sys.platform == "win32":
        return Win32HotkeyBackend()
    if sys.platform.startswith("linux"):
        # Imported here so libX11 and dbus-next stay off the import path until a backend is
        # actually chosen: --doctor, --self-test and every test that never binds a hotkey must
        # not load a system library.
        from coachhud.triggers.linux_hotkey import create_linux_backend

        return create_linux_backend(label)
    return NullHotkeyBackend(
        f"this platform has no system-wide accelerator in this build ({sys.platform}): "
        "Ask now is the trigger, and a hotkey is never required"
    )


__all__ = [
    "ASK_LABEL",
    "HOTKEY_ID",
    "STOP_LABEL",
    "Hotkey",
    "HotkeyBackend",
    "HotkeyError",
    "NullHotkeyBackend",
    "Win32HotkeyBackend",
    "create_hotkey_backend",
    "parse",
    "virtual_key",
    "windows_binding",
]
