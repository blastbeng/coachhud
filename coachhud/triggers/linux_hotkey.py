"""The optional accelerator on Linux: ``XGrabKey`` on X11, the GlobalShortcuts portal on Wayland.

Both paths bind one combination and receive only that one. Neither observes typing, installs a
keyboard hook or synthesises a key press: ``XGrabKey`` is the documented X11 grab every hotkey
library uses, and ``org.freedesktop.portal.GlobalShortcuts`` is the desktop's own service for
exactly this — the compositor asks the user once and remembers the answer.

A Wayland session never falls back to X11. An ``XGrabKey`` grab on XWayland only sees keys while
an X11 client has focus, so calling it a *system-wide* accelerator would be a lie; when the
desktop exposes no GlobalShortcuts portal the app says so and the *Ask now* button stays the
trigger, which is why no feature ever needed a hotkey.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import ctypes.util
import os
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from coachhud.triggers.hotkey import ASK_LABEL, Hotkey, HotkeyBackend, HotkeyError

# --------------------------------------------------------------------------- X11 constants
GRAB_MODE_ASYNC = 1
X11_SHIFT_MASK = 0x01
X11_LOCK_MASK = 0x02  # CapsLock
X11_CONTROL_MASK = 0x04
X11_MOD1_MASK = 0x08  # Alt
X11_MOD2_MASK = 0x10  # NumLock on nearly every layout
X11_MOD4_MASK = 0x40  # Super / Win

#: CapsLock and NumLock change the modifier state, and a grab only matches the exact state it
#: was taken with: without these four variants the accelerator silently stops working the
#: moment either lock is on, which is the classic "my hotkey broke" report.
LOCK_VARIANTS = (0, X11_LOCK_MASK, X11_MOD2_MASK, X11_LOCK_MASK | X11_MOD2_MASK)

#: ``XPending`` is polled at this cadence, the same shape as the Win32 message pump.
PUMP_INTERVAL_S = 0.05

#: An ``XEvent`` is 192 bytes on 64-bit Xlib; only its arrival matters here.
XEVENT_SIZE = 192

#: Canonical key names (as :func:`coachhud.triggers.hotkey.parse` returns them) to X11 keysyms.
X11_KEYSYMS = {
    "Backspace": "BackSpace",
    "Tab": "Tab",
    "Enter": "Return",
    "Escape": "Escape",
    "Space": "space",
    "PageUp": "Prior",
    "PageDown": "Next",
    "End": "End",
    "Home": "Home",
    "Left": "Left",
    "Up": "Up",
    "Right": "Right",
    "Down": "Down",
    "Insert": "Insert",
    "Delete": "Delete",
}


class _XErrorEvent(ctypes.Structure):
    """The head of Xlib's ``XErrorEvent``: enough to read the error code."""

    _fields_ = [
        ("type", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("resourceid", ctypes.c_ulong),
        ("serial", ctypes.c_ulong),
        ("error_code", ctypes.c_ubyte),
        ("request_code", ctypes.c_ubyte),
        ("minor_code", ctypes.c_ubyte),
    ]


#: ``BadAccess``: the combination is already grabbed by another client.
BAD_ACCESS = 10


class X11Library:
    """The slice of libX11 CoachHUD uses, with signatures set once and errors trapped.

    Xlib reports ``XGrabKey`` failures asynchronously, through the process-wide error handler,
    and the *default* handler terminates the program. Installing ours turns "another program
    owns that combination" from a crash into a message, which is the whole reason this class
    exists.
    """

    def __init__(self, path: str | None = None) -> None:
        name = path or ctypes.util.find_library("X11") or "libX11.so.6"
        self.lib = ctypes.CDLL(name)
        self._errors: list[int] = []
        self._set_signatures()
        self._install_error_handler()

    def _set_signatures(self) -> None:
        lib = self.lib
        pointer = ctypes.c_void_p
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XOpenDisplay.restype = pointer
        lib.XCloseDisplay.argtypes = [pointer]
        lib.XCloseDisplay.restype = ctypes.c_int
        lib.XDefaultRootWindow.argtypes = [pointer]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XStringToKeysym.argtypes = [ctypes.c_char_p]
        lib.XStringToKeysym.restype = ctypes.c_ulong
        lib.XKeysymToKeycode.argtypes = [pointer, ctypes.c_ulong]
        lib.XKeysymToKeycode.restype = ctypes.c_ubyte
        lib.XGrabKey.argtypes = [
            pointer,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
        ]
        lib.XGrabKey.restype = ctypes.c_int
        lib.XUngrabKey.argtypes = [pointer, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong]
        lib.XSync.argtypes = [pointer, ctypes.c_int]
        lib.XPending.argtypes = [pointer]
        lib.XPending.restype = ctypes.c_int
        lib.XNextEvent.argtypes = [pointer, pointer]
        lib.XSetErrorHandler.argtypes = [pointer]

    def _install_error_handler(self) -> None:
        callback = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(
            self._record_error
        )
        self.lib.XSetErrorHandler(ctypes.cast(callback, ctypes.c_void_p))
        # Xlib calls into this later: the reference has to outlive the setup call.
        self._handler = callback

    def _record_error(self, display: Any, event: Any) -> int:
        code = 0
        if event:
            code = int(ctypes.cast(event, ctypes.POINTER(_XErrorEvent)).contents.error_code)
        self._errors.append(code)
        return 0

    # ---------------------------------------------------- the calls the backend makes
    def XOpenDisplay(self, name: bytes | None) -> Any:
        """Open a display connection, or return None when X cannot."""
        return self.lib.XOpenDisplay(name)

    def XCloseDisplay(self, display: Any) -> int:
        """Close a display connection."""
        return int(self.lib.XCloseDisplay(display))

    def XDefaultRootWindow(self, display: Any) -> int:
        """Return the root window a grab is taken on."""
        return int(self.lib.XDefaultRootWindow(display))

    def XStringToKeysym(self, name: bytes) -> int:
        """Return the keysym for a keysym name such as ``Return``."""
        return int(self.lib.XStringToKeysym(name))

    def XKeysymToKeycode(self, display: Any, symbol: int) -> int:
        """Return the keycode this keyboard uses for a keysym, or 0 when it has none."""
        return int(self.lib.XKeysymToKeycode(display, symbol))

    def XGrabKey(
        self,
        display: Any,
        keycode: int,
        modifiers: int,
        window: int,
        owner: bool,
        pointer: int,
        keyboard: int,
    ) -> int:
        """Grab one (keycode, modifier) pair on a window."""
        return int(
            self.lib.XGrabKey(display, keycode, modifiers, window, int(owner), pointer, keyboard)
        )

    def XUngrabKey(self, display: Any, keycode: int, modifiers: int, window: int) -> int:
        """Release a grab taken by :meth:`XGrabKey`."""
        return int(self.lib.XUngrabKey(display, keycode, modifiers, window))

    def XSync(self, display: Any, discard: bool) -> int:
        """Round-trip to the server so asynchronous errors are known to have arrived."""
        return int(self.lib.XSync(display, int(discard)))

    def XPending(self, display: Any) -> int:
        """Return how many events are waiting, without blocking."""
        return int(self.lib.XPending(display))

    def XNextEvent(self, display: Any, event: Any) -> int:
        """Read one event into ``event``."""
        return int(self.lib.XNextEvent(display, event))

    def take_errors(self) -> list[int]:
        """Return the X errors that arrived since the last call, and forget them."""
        errors, self._errors = self._errors, []
        return errors


def x11_keysym(hotkey: Hotkey) -> str:
    """Return the X11 keysym name for a parsed hotkey."""
    name = X11_KEYSYMS.get(hotkey.key)
    if name is not None:
        return name
    # Letters and digits are their own keysym names in lower case; F1-F24 keep their spelling.
    return hotkey.key.lower()


def x11_modifiers(hotkey: Hotkey) -> int:
    """Return the X11 modifier mask a grab for this hotkey is taken with."""
    modifiers = 0
    if hotkey.shift:
        modifiers |= X11_SHIFT_MASK
    if hotkey.ctrl:
        modifiers |= X11_CONTROL_MASK
    if hotkey.alt:
        modifiers |= X11_MOD1_MASK
    if hotkey.meta:
        modifiers |= X11_MOD4_MASK
    return modifiers


def x11_grab_masks(hotkey: Hotkey) -> tuple[int, ...]:
    """Return every modifier mask to grab, so CapsLock and NumLock do not disarm the hotkey."""
    base = x11_modifiers(hotkey)
    return tuple(base | extra for extra in LOCK_VARIANTS)


def x11_keycode(library: Any, display: Any, hotkey: Hotkey) -> int:
    """Return the keycode this keyboard assigns to the hotkey, or 0 when it has none."""
    symbol = library.XStringToKeysym(x11_keysym(hotkey).encode())
    if not symbol:
        return 0
    return int(library.XKeysymToKeycode(display, symbol))


class X11HotkeyBackend:
    """System-wide hotkey through ``XGrabKey`` on the root window of an X11 display.

    The display connection belongs to the pump thread, so Xlib is never called from two threads;
    the grab is released and the connection closed on :meth:`unbind` and on :meth:`close`, so the
    game gets the combination back when the window closes.
    """

    name = "XGrabKey"

    def __init__(self, *, display: str | None = None, library: Any = None) -> None:
        self._display_name = display
        self._load = library or X11Library
        self._library: Any = None
        self._display: Any = None
        self._grabbed: tuple[int, int, tuple[int, ...]] | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._hotkey: Hotkey | None = None
        self._callback: Callable[[], None] | None = None
        self._error = ""

    # -------------------------------------------------------------- availability
    def available(self) -> bool:
        """Return True when this session has an X11 display to grab on."""
        if not sys.platform.startswith("linux"):
            return False
        return bool(self._display_name or os.environ.get("DISPLAY"))

    def describe(self) -> str:
        """Return the backend, the display it uses and its binding state."""
        if not self.available():
            return (
                "no X11 display: a system-wide hotkey needs the graphical session, "
                "and Ask now works without one"
            )
        where = self._display_name or os.environ.get("DISPLAY", "")
        if self._hotkey is not None and self._grabbed is not None:
            return f"{self.name}: {self._hotkey.text} on X11 display {where}"
        return f"{self.name} on X11 display {where}, released when the window closes"

    # -------------------------------------------------------------------- binding
    def bind(self, hotkey: Hotkey, callback: Callable[[], None]) -> None:
        """Grab the combination, or raise with the reason X refused it."""
        if not self.available():
            raise HotkeyError(self.describe())
        with self._lock:
            self._release_locked()
            self._hotkey = hotkey
            self._callback = callback
            self._error = ""
            self._ready.clear()
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._pump, name="coachhud-hotkey-x11", daemon=True
            )
            self._thread.start()
            self._ready.wait(2.0)
            error = self._error
        if error:
            with self._lock:
                self._release_locked()
            raise HotkeyError(error)

    def _pump(self) -> None:
        started = False
        try:
            started = self._setup()
        except Exception as exc:  # a broken Xlib is a reason, not a crash in the pump
            self._error = f"X11 hotkey setup failed: {exc}"
        self._ready.set()
        if not started:
            self._close_display()
            return
        try:
            while not self._stop.is_set():
                display = self._display
                if display is not None and self._library.XPending(display):
                    # The connection selects nothing but the grab, so every event that arrives
                    # here is that one combination being pressed.
                    self._library.XNextEvent(display, ctypes.create_string_buffer(XEVENT_SIZE))
                    callback = self._callback
                    if callback is not None:
                        with contextlib.suppress(Exception):
                            callback()
                else:
                    self._stop.wait(PUMP_INTERVAL_S)
        finally:
            self._release_grab()
            self._close_display()

    def _setup(self) -> bool:
        """Open the display and take the grab; returns False with ``_error`` set on failure."""
        try:
            self._library = self._load()
        except Exception as exc:
            self._error = f"libX11 could not be loaded: {exc}"
            return False
        name = self._display_name or os.environ.get("DISPLAY", "")
        self._display = self._library.XOpenDisplay(name.encode() if name else None)
        if not self._display:
            self._error = (
                f"X11 could not open display {name or '(unset)'}: a system-wide hotkey needs "
                "the graphical session"
            )
            return False
        hotkey = self._hotkey
        assert hotkey is not None  # set by bind before the thread starts
        keycode = x11_keycode(self._library, self._display, hotkey)
        if not keycode:
            self._error = (
                f"{hotkey.text}: this keyboard layout has no {hotkey.key} key, "
                "choose another combination"
            )
            return False
        root = self._library.XDefaultRootWindow(self._display)
        masks = x11_grab_masks(hotkey)
        for mask in masks:
            self._library.XGrabKey(
                self._display, keycode, mask, root, False, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC
            )
        self._library.XSync(self._display, False)
        take = getattr(self._library, "take_errors", None)
        refused = take() if take is not None else []
        self._grabbed = (keycode, root, masks)
        if refused:
            self._release_grab()
            self._error = (
                f"another program already owns {hotkey.text}: close it or choose a different "
                "combination"
            )
            return False
        return True

    def _release_grab(self) -> None:
        grabbed, self._grabbed = self._grabbed, None
        if grabbed is None or self._display is None or self._library is None:
            return
        keycode, root, masks = grabbed
        with contextlib.suppress(Exception):
            for mask in masks:
                self._library.XUngrabKey(self._display, keycode, mask, root)
            self._library.XSync(self._display, False)

    def _close_display(self) -> None:
        display, self._display = self._display, None
        if display is not None and self._library is not None:
            with contextlib.suppress(Exception):
                self._library.XCloseDisplay(display)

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
        """Release the grab and close the display connection."""
        with self._lock:
            self._release_locked()

    def close(self) -> None:
        """Release the grab; alias of :meth:`unbind` for channel symmetry."""
        self.unbind()


# --------------------------------------------------------------------- portal constants
PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
SHORTCUTS_INTERFACE = "org.freedesktop.portal.GlobalShortcuts"
REQUEST_INTERFACE = "org.freedesktop.portal.Request"

RESPONSE_SUCCESS = 0
RESPONSE_CANCELLED = 1

#: A permission dialog may be waiting on the desktop, so this is generous on purpose.
DEFAULT_TIMEOUT_S = 20.0

#: The id the desktop shows and reports back for this binding.
SHORTCUT_ID = "coachhud-ask-now"

#: ``preferred_trigger`` is a suggestion in the GTK accelerator grammar; the desktop may ask
#: the user for a different combination and report back what it actually bound.
PORTAL_TRIGGERS = {
    "Backspace": "BackSpace",
    "Tab": "Tab",
    "Enter": "Return",
    "Escape": "Escape",
    "Space": "space",
    "PageUp": "Page_Up",
    "PageDown": "Page_Down",
    "End": "End",
    "Home": "Home",
    "Left": "Left",
    "Up": "Up",
    "Right": "Right",
    "Down": "Down",
    "Insert": "Insert",
    "Delete": "Delete",
}


class _PortalRefusal(HotkeyError):
    """The desktop declined to create a session or to bind the shortcut."""


def portal_trigger(hotkey: Hotkey) -> str:
    """Return the accelerator spelling the portal's ``preferred_trigger`` option expects."""
    parts = []
    if hotkey.ctrl:
        parts.append("<Control>")
    if hotkey.alt:
        parts.append("<Alt>")
    if hotkey.shift:
        parts.append("<Shift>")
    if hotkey.meta:
        parts.append("<Super>")
    parts.append(PORTAL_TRIGGERS.get(hotkey.key, hotkey.key.lower()))
    return "".join(parts)


def _run_sync(factory: Callable[[], Any], timeout: float) -> Any:
    """Run an awaitable produced by ``factory`` and return its result, synchronously.

    The same shape as the capture portal's helper, kept local so the trigger layer never
    imports the capture layer just for a twenty-line adapter.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(asyncio.wait_for(factory(), timeout))

    outcome: dict[str, Any] = {}

    def worker() -> None:
        try:
            outcome["value"] = asyncio.run(asyncio.wait_for(factory(), timeout))
        except BaseException as exc:  # re-raised in the caller's thread
            outcome["error"] = exc

    thread = threading.Thread(target=worker, name="coachhud-hotkey-portal-probe", daemon=True)
    thread.start()
    thread.join(timeout + 5)
    if "error" in outcome:
        raise outcome["error"]
    if "value" not in outcome:
        raise _PortalRefusal(f"the portal did not answer within {timeout:.0f}s")
    return outcome["value"]


class PortalHotkeyBackend:
    """A system-wide hotkey through ``org.freedesktop.portal.GlobalShortcuts``.

    The desktop owns the combination and tells the app when it is pressed, so the app never
    grabs the keyboard itself and the user keeps control in the desktop's own shortcut settings.
    """

    name = SHORTCUTS_INTERFACE

    def __init__(
        self,
        *,
        label: str = ASK_LABEL,
        timeout: float = DEFAULT_TIMEOUT_S,
        connect: Any = None,
        bus_address: str | None = None,
    ) -> None:
        self.label = label
        self.timeout = float(timeout)
        self._connect = connect
        self._bus_address = bus_address
        self._probed: bool | None = None
        self._reason = ""
        self._bound = False
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._hotkey: Hotkey | None = None
        self._callback: Callable[[], None] | None = None
        self._loop: Any = None
        self._quit: Any = None
        self._error = ""
        self._counter = 0

    # -------------------------------------------------------------- availability
    def available(self) -> bool:
        """Probe the session bus once and remember whether this desktop has the portal."""
        if self._probed is None:
            try:
                reason = _run_sync(self._probe, min(self.timeout, 5.0))
            except Exception as exc:  # a missing bus is a reason, not a traceback
                reason = f"the GlobalShortcuts portal could not be reached: {exc}"
            self._probed = not reason
            self._reason = reason
        return bool(self._probed)

    @property
    def unavailable_reason(self) -> str:
        """Why :meth:`available` said no, in words the Triggers page can print."""
        return self._reason

    def describe(self) -> str:
        """Describe the portal, the binding, or why neither is available."""
        if not self.available():
            return self._reason or "no GlobalShortcuts portal on this desktop"
        if self._bound and self._hotkey is not None:
            return f"{self.name}: {self._hotkey.text} bound by the desktop"
        return (
            f"{self.name} on the session bus: the desktop asks once for "
            f"{self._hotkey.text if self._hotkey else 'the combination'} and remembers it"
        )

    async def _new_bus(self) -> Any:
        if self._connect is not None:
            return await self._connect()
        try:
            from dbus_next.aio import MessageBus
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise _PortalRefusal(f"dbus-next is not installed: {exc}") from exc
        address = self._bus_address or os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
        if not address:
            raise _PortalRefusal(
                "no session bus (DBUS_SESSION_BUS_ADDRESS is unset): the portal needs the "
                "graphical session, not a bare SSH login"
            )
        try:
            return await MessageBus(bus_address=address).connect()
        except Exception as exc:
            raise _PortalRefusal(
                f"the session bus at {address} refused the connection: {exc}"
            ) from exc

    async def _probe(self) -> str:
        """Return "" when the desktop exposes GlobalShortcuts, or the reason it does not."""
        from dbus_next import Message, MessageType

        bus = await self._new_bus()
        try:
            reply = await bus.call(
                Message(
                    destination=PORTAL_BUS,
                    path=PORTAL_PATH,
                    interface="org.freedesktop.DBus.Introspectable",
                    member="Introspect",
                )
            )
            if reply.message_type == MessageType.ERROR:
                return f"{PORTAL_BUS} did not answer the introspection call"
            xml = str(reply.body[0] if reply.body else "")
            # Searched as raw XML on purpose: parsing the portal's tree fails on current
            # releases, whose property names contain hyphens.
            if SHORTCUTS_INTERFACE not in xml:
                return (
                    f"this desktop exposes no {SHORTCUTS_INTERFACE}: install the portal backend "
                    "of your desktop (for example xdg-desktop-portal-gnome), or open an X11 "
                    "session; Ask now works either way"
                )
            return ""
        finally:
            with contextlib.suppress(Exception):
                bus.disconnect()

    # -------------------------------------------------------------------- binding
    def bind(self, hotkey: Hotkey, callback: Callable[[], None]) -> None:
        """Ask the desktop to bind the combination, or raise with the reason it did not."""
        with self._lock:
            self._release_locked()
            self._hotkey = hotkey
            self._callback = callback
            self._error = ""
            self._bound = False
            self._ready.clear()
            self._thread = threading.Thread(
                target=self._serve, name="coachhud-hotkey-portal", daemon=True
            )
            self._thread.start()
            self._ready.wait(self.timeout + 5)
            error = self._error
            bound = self._bound
        if error or not bound:
            with self._lock:
                self._release_locked()
            raise HotkeyError(error or "the desktop did not confirm the global shortcut")

    def _token(self) -> str:
        self._counter += 1
        return f"coachhud_{int(time.time() * 1000)}_{self._counter}"

    def _serve(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception as exc:  # pragma: no cover - the loop already maps refusals
            self._error = self._error or f"the GlobalShortcuts portal failed: {exc}"
        finally:
            self._ready.set()

    async def _run(self) -> None:
        from dbus_next import MessageType, Variant

        self._loop = asyncio.get_running_loop()
        self._quit = asyncio.Event()
        bus = await self._new_bus()
        try:
            self._watch_activation(bus, MessageType)
            session = await self._session(bus, Variant)
            if session:
                await self._bind_shortcuts(bus, session, Variant)
        except _PortalRefusal as exc:
            self._error = str(exc)
        except Exception as exc:
            self._error = f"the GlobalShortcuts portal failed: {exc}"
        self._ready.set()
        try:
            if self._bound:
                await self._quit.wait()
        finally:
            with contextlib.suppress(Exception):
                bus.disconnect()
            self._quit = None
            self._loop = None

    def _watch_activation(self, bus: Any, message_type: Any) -> None:
        """Fire the callback on the desktop's ``Activated`` signal for this shortcut."""
        shortcut_id = SHORTCUT_ID

        def on_activated(message: Any) -> bool:
            if (
                message.message_type == message_type.SIGNAL
                and message.interface == SHORTCUTS_INTERFACE
                and message.member == "Activated"
            ):
                body = message.body or []
                named = body[1] if len(body) > 1 else ""
                if named and named != shortcut_id:
                    return False
                callback = self._callback
                if callback is not None:
                    with contextlib.suppress(Exception):
                        callback()
            return False

        bus.add_message_handler(on_activated)

    async def _session(self, bus: Any, variant: Any) -> str:
        token = self._token()
        response, results = await self._request(
            bus,
            "CreateSession",
            "a{sv}",
            [
                {
                    "handle_token": variant("s", token),
                    "session_handle_token": variant("s", token),
                }
            ],
            token,
        )
        if response == RESPONSE_CANCELLED:
            self._error = (
                "the desktop cancelled the global shortcut session: allow it once and try again"
            )
            return ""
        if response != RESPONSE_SUCCESS:
            self._error = f"the desktop returned response code {response} for CreateSession"
            return ""
        handle = results.get("session_handle")
        value = getattr(handle, "value", handle)
        if not isinstance(value, str) or not value:
            self._error = "the desktop created no global shortcut session"
            return ""
        return value

    async def _bind_shortcuts(self, bus: Any, session: str, variant: Any) -> None:
        hotkey = self._hotkey
        if hotkey is None:  # pragma: no cover - bind sets it before the thread starts
            raise _PortalRefusal("no hotkey to bind")
        token = self._token()
        shortcut = (
            SHORTCUT_ID,
            {
                "description": variant("s", self.label),
                "preferred_trigger": variant("s", portal_trigger(hotkey)),
            },
        )
        response, _ = await self._request(
            bus,
            "BindShortcuts",
            "oa(sa{sv})sa{sv}",
            [session, [shortcut], "", {"handle_token": variant("s", token)}],
            token,
        )
        if response == RESPONSE_CANCELLED:
            raise _PortalRefusal(
                "the desktop did not confirm the global shortcut: accept the permission dialog "
                "and try again"
            )
        if response != RESPONSE_SUCCESS:
            raise _PortalRefusal(f"the desktop returned response code {response} for BindShortcuts")
        self._bound = True

    async def _request(
        self, bus: Any, member: str, signature: str, body: list, token: str
    ) -> tuple[int, dict[str, Any]]:
        """Call one portal method and wait for the ``Response`` signal it answers with."""
        from dbus_next import Message, MessageType

        sender = bus.unique_name[1:].replace(".", "_") if bus.unique_name else "0"
        request_path = f"{PORTAL_PATH}/request/{sender}/{token}"
        loop = asyncio.get_running_loop()
        answered: asyncio.Future[tuple[int, dict[str, Any]]] = loop.create_future()
        watched = {request_path}

        def on_response(message: Any) -> bool:
            if (
                message.message_type == MessageType.SIGNAL
                and message.interface == REQUEST_INTERFACE
                and message.member == "Response"
                and message.path in watched
                and not answered.done()
            ):
                payload = message.body or []
                response = int(payload[0]) if payload else -1
                results = payload[1] if len(payload) > 1 else {}
                answered.set_result((response, results))
            return False

        bus.add_message_handler(on_response)
        reply = await bus.call(
            Message(
                destination=PORTAL_BUS,
                path=PORTAL_PATH,
                interface=SHORTCUTS_INTERFACE,
                member=member,
                signature=signature,
                body=body,
            )
        )
        if reply.message_type == MessageType.ERROR:
            name = getattr(reply, "error_name", "") or "unknown error"
            if name.endswith("UnknownMethod") or name.endswith("UnknownInterface"):
                raise _PortalRefusal(
                    f"this desktop does not implement {SHORTCUTS_INTERFACE}: install the portal "
                    "backend of your desktop, or open an X11 session"
                )
            detail = reply.body[0] if reply.body else ""
            raise _PortalRefusal(f"the desktop refused {member}: {name} {detail}".strip())
        if reply.body and isinstance(reply.body[0], str):
            watched.add(reply.body[0])
        try:
            return await asyncio.wait_for(answered, self.timeout)
        except TimeoutError as exc:
            raise _PortalRefusal(
                f"the desktop did not answer {member} within {self.timeout:.0f}s: a permission "
                "dialog may be waiting for you"
            ) from exc

    def _release_locked(self) -> None:
        quit_event, loop = self._quit, self._loop
        if quit_event is not None and loop is not None and not loop.is_closed():
            with contextlib.suppress(Exception):
                loop.call_soon_threadsafe(quit_event.set)
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(3.0)
        self._thread = None
        self._bound = False
        self._hotkey = None
        self._callback = None

    def unbind(self) -> None:
        """Close the shortcut session; the button keeps working."""
        with self._lock:
            self._release_locked()

    def close(self) -> None:
        """Release the shortcut; alias of :meth:`unbind` for channel symmetry."""
        self.unbind()


def is_wayland_session() -> bool:
    """Return True when the desktop this process runs in is a Wayland session."""
    if os.environ.get("WAYLAND_DISPLAY"):
        return True
    return os.environ.get("XDG_SESSION_TYPE", "").strip().lower() == "wayland"


def create_linux_backend(label: str = ASK_LABEL) -> HotkeyBackend:
    """Pick the accelerator backend for the session that is actually running."""
    if is_wayland_session():
        # Never X11 on Wayland: an XWayland grab is not a system-wide accelerator, and saying
        # it is would be the kind of false claim this project refuses.
        return PortalHotkeyBackend(label=label)
    if os.environ.get("DISPLAY"):
        return X11HotkeyBackend()
    # Imported lazily: the null backend lives with the parser, which this module already uses.
    from coachhud.triggers.hotkey import NullHotkeyBackend

    return NullHotkeyBackend(
        "no graphical session (neither DISPLAY nor WAYLAND_DISPLAY is set): a system-wide "
        "hotkey needs the desktop, and Ask now is the trigger everywhere"
    )


__all__ = [
    "LOCK_VARIANTS",
    "PORTAL_BUS",
    "PORTAL_PATH",
    "SHORTCUTS_INTERFACE",
    "SHORTCUT_ID",
    "PortalHotkeyBackend",
    "X11HotkeyBackend",
    "X11Library",
    "create_linux_backend",
    "is_wayland_session",
    "portal_trigger",
    "x11_grab_masks",
    "x11_keycode",
    "x11_keysym",
    "x11_modifiers",
]
