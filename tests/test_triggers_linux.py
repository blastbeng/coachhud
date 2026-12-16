"""The optional accelerator on Linux, offline: the X11 grab and the GlobalShortcuts portal.

Nothing here needs a display or a session bus. The X11 half runs against a stand-in libX11 that
records every call, so the grab, the four lock variants and the release are pinned; the portal
half runs against an injected bus, so the documented method signatures, the ``Response``
mapping, the refusal taxonomy and the ``Activated`` signal are pinned without a compositor or a
permission dialog.
"""

from __future__ import annotations

import asyncio
import sys
import threading
from types import SimpleNamespace

import pytest

from coachhud.config import Config
from coachhud.triggers.controller import TriggerController
from coachhud.triggers.hotkey import (
    ASK_LABEL,
    HotkeyError,
    NullHotkeyBackend,
    create_hotkey_backend,
    parse,
)
from coachhud.triggers.linux_hotkey import (
    BAD_ACCESS,
    LOCK_VARIANTS,
    SHORTCUT_ID,
    SHORTCUTS_INTERFACE,
    X11_CONTROL_MASK,
    X11_MOD1_MASK,
    X11_MOD4_MASK,
    X11_SHIFT_MASK,
    PortalHotkeyBackend,
    X11HotkeyBackend,
    create_linux_backend,
    is_wayland_session,
    portal_trigger,
    x11_grab_masks,
    x11_keycode,
    x11_keysym,
    x11_modifiers,
)

#: The five grab tests below bind through a stand-in libX11, and ``bind()`` still refuses to run
#: where the platform cannot have the grab at all: on Windows the accelerator is ``RegisterHotKey``
#: and asserting an X11 grab there would prove the fake, not the product.
LINUX_ONLY = pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="the X11 grab is a libX11 call: Windows binds with RegisterHotKey",
)


# --------------------------------------------------------------------------- stand-in libX11
class FakeXlib:
    """A libX11 that records what the backend asked it to do."""

    def __init__(self, *, display: object = 1, keycode: int = 38, errors: list[int] | None = None):
        self._display = display
        self.keycode = keycode
        self.grabs: list[tuple] = []
        self.ungrabs: list[tuple] = []
        self.pending = 0
        self.events = 0
        self.closed = 0
        self._errors = list(errors or [])

    def XOpenDisplay(self, name):
        self.opened_with = name
        return self._display

    def XCloseDisplay(self, display):
        self.closed += 1
        return 0

    def XDefaultRootWindow(self, display):
        return 1293

    def XStringToKeysym(self, name):
        self.keysym_name = name
        return 0x68

    def XKeysymToKeycode(self, display, symbol):
        return self.keycode

    def XGrabKey(self, display, keycode, modifiers, window, owner, pointer, keyboard):
        self.grabs.append((keycode, modifiers, window, owner))
        return 1

    def XUngrabKey(self, display, keycode, modifiers, window):
        self.ungrabs.append((keycode, modifiers, window))
        return 1

    def XSync(self, display, discard):
        return 0

    def XPending(self, display):
        value, self.pending = self.pending, 0
        return value

    def XNextEvent(self, display, event):
        self.events += 1
        return 0

    def take_errors(self) -> list[int]:
        errors, self._errors = self._errors, []
        return errors


def _x11(lib: FakeXlib, **kwargs) -> X11HotkeyBackend:
    return X11HotkeyBackend(library=lambda: lib, display=":0", **kwargs)


# ------------------------------------------------------------------------------- the X11 grab
def test_the_key_maps_to_a_keysym_and_then_to_this_keyboards_keycode() -> None:
    assert x11_keysym(parse("Ctrl+PageUp")) == "Prior"
    assert x11_keysym(parse("Ctrl+h")) == "h"
    assert x11_keysym(parse("Ctrl+F9")) == "f9"
    lib = FakeXlib()
    assert x11_keycode(lib, 1, parse("Ctrl+h")) == 38
    assert lib.keysym_name == b"h"


def test_every_modifier_has_its_x11_mask() -> None:
    assert x11_modifiers(parse("Ctrl+Alt+H")) == X11_CONTROL_MASK | X11_MOD1_MASK
    assert x11_modifiers(parse("Meta+Shift+F9")) == X11_MOD4_MASK | X11_SHIFT_MASK
    assert x11_modifiers(parse("F9")) == 0


def test_the_grab_covers_caps_lock_and_num_lock_too() -> None:
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None
    masks = x11_grab_masks(hotkey)
    assert len(masks) == len(LOCK_VARIANTS) == 4
    assert all(mask & (X11_CONTROL_MASK | X11_MOD1_MASK) for mask in masks), (
        "the four variants differ only in the lock bits"
    )


@LINUX_ONLY
def test_binding_grabs_the_combination_on_the_root_window_and_releases_it_on_unbind() -> None:
    lib = FakeXlib()
    backend = _x11(lib)
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None

    backend.bind(hotkey, lambda: None)

    assert len(lib.grabs) == 4, "one grab per lock variant"
    assert all(grab[0] == lib.keycode for grab in lib.grabs)
    assert all(grab[2] == 1293 for grab in lib.grabs), "on the root window"
    assert all(grab[3] is False for grab in lib.grabs), "always reported to the grabbing client"
    assert hotkey.text in backend.describe()

    backend.unbind()

    assert len(lib.ungrabs) == 4
    assert lib.closed == 1, "the display connection is closed, so the game gets the key back"


@LINUX_ONLY
def test_a_press_of_the_grabbed_key_runs_the_callback() -> None:
    lib = FakeXlib()
    backend = _x11(lib)
    fired = threading.Event()
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None

    backend.bind(hotkey, fired.set)
    lib.pending = 1
    try:
        assert fired.wait(2.0), "the pump thread reads the event and fires once"
    finally:
        backend.unbind()
    assert lib.events == 1


@LINUX_ONLY
def test_a_combination_another_program_owns_is_a_message_not_a_crash() -> None:
    # Xlib reports XGrabKey failures asynchronously and the default handler kills the process:
    # the error trap turns BadAccess into a sentence.
    lib = FakeXlib(errors=[BAD_ACCESS])
    backend = _x11(lib)
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None

    with pytest.raises(HotkeyError) as raised:
        backend.bind(hotkey, lambda: None)

    assert "another program already owns Ctrl+Alt+H" in str(raised.value)
    assert len(lib.ungrabs) == 4, "a half-taken grab is released again"
    assert lib.closed == 1


@LINUX_ONLY
def test_a_display_that_cannot_be_opened_names_the_session_it_needs() -> None:
    lib = FakeXlib(display=None)
    backend = _x11(lib)
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None

    with pytest.raises(HotkeyError) as raised:
        backend.bind(hotkey, lambda: None)

    assert "could not open display :0" in str(raised.value)
    assert "graphical session" in str(raised.value)


@LINUX_ONLY
def test_a_layout_without_that_key_says_so_instead_of_grabbing_keycode_zero() -> None:
    lib = FakeXlib(keycode=0)
    backend = _x11(lib)
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None

    with pytest.raises(HotkeyError) as raised:
        backend.bind(hotkey, lambda: None)

    assert "keyboard layout" in str(raised.value)
    assert lib.grabs == []


def test_without_a_display_the_x11_backend_is_unavailable_and_says_what_to_do(monkeypatch) -> None:
    monkeypatch.delenv("DISPLAY", raising=False)
    backend = X11HotkeyBackend()
    assert backend.available() is False
    assert "Ask now works without one" in backend.describe()


# ------------------------------------------------------------------------ which backend, where
def test_a_wayland_session_uses_the_portal_and_never_xwayland(monkeypatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)

    assert is_wayland_session() is True
    # An XGrabKey grab on XWayland only sees keys while an X11 client has focus, so it is
    # never presented as a system-wide accelerator.
    assert isinstance(create_linux_backend(), PortalHotkeyBackend)


def test_an_x11_session_uses_the_grab(monkeypatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    monkeypatch.setenv("DISPLAY", ":0")

    assert is_wayland_session() is False
    assert isinstance(create_linux_backend(), X11HotkeyBackend)


def test_the_stale_promise_of_a_future_gui_shortcut_is_gone(monkeypatch) -> None:
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    reason = NullHotkeyBackend().describe()
    assert "in-app shortcut arrives with the GUI" not in reason


# ----------------------------------------------------------------------------- portal grammar
def test_the_preferred_trigger_uses_the_portal_accelerator_grammar() -> None:
    assert portal_trigger(parse("Ctrl+Alt+H")) == "<Control><Alt>h"
    assert portal_trigger(parse("Meta+Shift+F9")) == "<Shift><Super>f9"
    assert portal_trigger(parse("Ctrl+PageUp")) == "<Control>Page_Up"
    assert portal_trigger(parse("Ctrl+Space")) == "<Control>space"


# ------------------------------------------------------------------------- the portal, offline
class _FakePortalBus:
    """A stand-in session bus: answers the portal methods and reports presses."""

    unique_name = ":1.7"

    def __init__(
        self,
        *,
        xml: str = "",
        created: tuple[int, dict] = (0, {}),
        bound: tuple[int, dict] = (0, {}),
    ) -> None:
        self.xml = xml
        self.created = created
        self.bound = bound
        self.handlers: list = []
        self.messages: list = []
        self.disconnected = False

    def add_message_handler(self, handler) -> None:
        self.handlers.append(handler)

    def disconnect(self) -> None:
        self.disconnected = True

    async def call(self, message):
        from dbus_next import MessageType

        self.messages.append(message)
        if message.member == "Introspect":
            return _reply([self.xml])
        token = message.body[-1]["handle_token"].value
        path = f"/org/freedesktop/portal/desktop/request/1_7/{token}"
        code, payload = self.created if message.member == "CreateSession" else self.bound
        signal = SimpleNamespace(
            message_type=MessageType.SIGNAL,
            interface="org.freedesktop.portal.Request",
            member="Response",
            path=path,
            body=[code, payload],
        )
        loop = asyncio.get_running_loop()
        loop.call_soon(lambda: [handler(signal) for handler in self.handlers])
        return _reply([path])


def _reply(body: list, *, error: str = "") -> object:
    from dbus_next import MessageType

    kind = MessageType.ERROR if error else MessageType.METHOD_RETURN
    return SimpleNamespace(message_type=kind, body=body, error_name=error)


def _connect(bus: _FakePortalBus):
    async def connect():
        return bus

    return connect


DEFAULT_SESSION = "/org/freedesktop/portal/desktop/session/1_7/coachhud_1"


def _portal(
    xml: str = "",
    *,
    label: str = ASK_LABEL,
    created: tuple[int, dict] | None = None,
    bound: tuple[int, dict] = (0, {}),
) -> PortalHotkeyBackend:
    from dbus_next import Variant

    payload = (
        created if created is not None else (0, {"session_handle": Variant("o", DEFAULT_SESSION)})
    )
    bus = _FakePortalBus(xml=xml, created=payload, bound=bound)
    return PortalHotkeyBackend(connect=_connect(bus), timeout=5.0, label=label)


def _interface() -> str:
    return f"<node><interface name='{SHORTCUTS_INTERFACE}'></interface></node>"


def _activate(bus: _FakePortalBus, shortcut_id: str = SHORTCUT_ID) -> None:
    from dbus_next import MessageType

    signal = SimpleNamespace(
        message_type=MessageType.SIGNAL,
        interface=SHORTCUTS_INTERFACE,
        member="Activated",
        path="/org/freedesktop/portal/desktop",
        body=["/org/freedesktop/portal/desktop/session/1_7/x", shortcut_id, 0, {}],
    )
    for handler in list(bus.handlers):
        handler(signal)


def test_the_portal_creates_a_session_and_binds_the_shortcut() -> None:
    from dbus_next import Variant

    session = "/org/freedesktop/portal/desktop/session/1_7/coachhud_1"
    bus = _FakePortalBus(xml=_interface(), created=(0, {"session_handle": Variant("o", session)}))
    backend = PortalHotkeyBackend(connect=_connect(bus), timeout=5.0)
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None

    assert backend.available() is True
    fired = threading.Event()
    try:
        backend.bind(hotkey, fired.set)

        names = [message.member for message in bus.messages if message.member != "Introspect"]
        assert names == ["CreateSession", "BindShortcuts"]

        create = bus.messages[1]
        assert create.destination == "org.freedesktop.portal.Desktop"
        assert create.interface == SHORTCUTS_INTERFACE
        assert create.signature == "a{sv}"
        options = create.body[0]
        assert options["handle_token"].value.startswith("coachhud_")
        assert options["session_handle_token"].value == options["handle_token"].value

        bind = bus.messages[2]
        assert bind.signature == "oa(sa{sv})sa{sv}"
        session_handle, shortcuts, parent, bind_options = bind.body
        assert session_handle == session
        assert parent == ""
        assert bind_options["handle_token"].value.startswith("coachhud_")
        shortcut_id, properties = shortcuts[0]
        assert shortcut_id == SHORTCUT_ID
        assert properties["description"].value == ASK_LABEL
        assert properties["preferred_trigger"].value == "<Control><Alt>h"

        # The desktop reports the press; the app only listens to it.
        _activate(bus)
        assert fired.wait(2.0)
        assert "bound by the desktop" in backend.describe()
    finally:
        backend.unbind()
    assert bus.disconnected is True


def test_a_press_of_a_different_shortcut_is_not_our_callback() -> None:
    from dbus_next import Variant

    bus = _FakePortalBus(
        xml=_interface(),
        created=(0, {"session_handle": Variant("o", "/org/freedesktop/portal/desktop/session/x")}),
    )
    backend = PortalHotkeyBackend(connect=_connect(bus), timeout=5.0)
    fired = threading.Event()
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None
    try:
        backend.bind(hotkey, fired.set)
        _activate(bus, "someone-elses-shortcut")
        assert not fired.wait(0.2)
        _activate(bus)
        assert fired.wait(2.0)
    finally:
        backend.unbind()


def test_a_desktop_without_the_portal_names_the_package_that_provides_it() -> None:
    backend = _portal(xml="<node><interface name='org.freedesktop.portal.Screenshot'/></node>")

    assert backend.available() is False
    assert "xdg-desktop-portal-gnome" in backend.unavailable_reason
    assert "Ask now works either way" in backend.describe()


def test_a_cancelled_permission_dialog_refuses_the_binding_with_words() -> None:
    backend = _portal(xml=_interface(), bound=(1, {}))
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None

    with pytest.raises(HotkeyError) as raised:
        backend.bind(hotkey, lambda: None)

    assert "permission dialog" in str(raised.value)


def test_a_session_the_desktop_refused_is_never_reported_as_bound() -> None:
    backend = _portal(xml=_interface(), created=(1, {}))
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None

    with pytest.raises(HotkeyError) as raised:
        backend.bind(hotkey, lambda: None)

    assert "cancelled the global shortcut session" in str(raised.value)


def test_the_same_label_reaches_the_desktop_so_the_user_knows_what_it_is() -> None:
    backend = _portal(xml=_interface(), label="CoachHUD: stop speaking")
    assert backend.label == "CoachHUD: stop speaking"


# ------------------------------------------------------- Ask now without an accelerator at all
def test_ask_now_works_when_the_desktop_refuses_the_shortcut() -> None:
    from dbus_next import Variant

    bus = _FakePortalBus(
        xml=_interface(),
        created=(0, {"session_handle": Variant("o", "/org/freedesktop/portal/desktop/session/x")}),
        bound=(1, {}),
    )
    backend = PortalHotkeyBackend(connect=_connect(bus), timeout=5.0)
    config = Config.defaults()
    config.set("triggers.ask_hotkey", "Ctrl+Alt+H")
    asked: list[str] = []
    controller = TriggerController(
        config,
        lambda question: asked.append(question),
        attached=lambda: True,
        hotkey_backend=backend,
        stop_hotkey_backend=NullHotkeyBackend("no stop backend here"),
    )

    note = controller.bind_hotkey()

    assert note.startswith("hotkey refused")
    assert controller.hotkey_state()["state"] == "refused"
    # The contract: no feature requires a hotkey, so the button still asks.
    assert controller.ask_now("what now?").accepted is True
    assert asked == ["what now?"]


def test_creating_a_backend_never_loads_a_system_library_by_itself(monkeypatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    backend = create_hotkey_backend()
    assert backend.available() is False
    assert "Ask now" in backend.describe()
