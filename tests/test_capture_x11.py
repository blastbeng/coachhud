"""The libX11 helpers, exercised with a stand-in library: no X server needed.

The regression these tests guard is concrete: ``_XClassHint`` used to declare its
fields as ``c_char_p``, so ctypes handed back Python ``bytes`` and ``XFree`` was
called with the address of a temporary buffer, aborting the process with
``free(): invalid size`` on a real X11 desktop.
"""

from __future__ import annotations

import ctypes

from coachhud.capture import _x11


def _store_pointer(ref, address: int) -> None:
    """Write an address into a pointer argument's storage, the way Xlib does."""
    slot = ctypes.c_void_p(address)
    ctypes.memmove(ctypes.byref(ref._obj), ctypes.byref(slot), ctypes.sizeof(ctypes.c_void_p))


class _FakeX11:
    """A libX11 stand-in that records the calls the helpers make."""

    def __init__(self) -> None:
        self.freed: list[int | None] = []
        self.class_hint = (b"coachhud", b"CoachHUD")
        self.window_name = b"CoachHUD - live match"
        self.net_wm_name = b""
        self.pid = 4242
        self.requested_type: int | None = None
        self._buffers: list[ctypes.Array] = []
        self._atoms: dict[bytes, int] = {}
        self._atom_names: dict[int, bytes] = {}
        self.client_list: list[int] = []
        self.children: list[int] = []
        self.class_windows: set[int] | None = None  # None: every window has a class

    def XInternAtom(self, display, name, only_if_exists):
        if name not in self._atoms:
            self._atoms[name] = len(self._atoms) + 1
            self._atom_names[self._atoms[name]] = name
        return self._atoms[name]

    def XGetClassHint(self, display, window, hint_ref):
        if self.class_windows is not None and window not in self.class_windows:
            return 0
        hint = hint_ref._obj
        name = ctypes.create_string_buffer(self.class_hint[0])
        klass = ctypes.create_string_buffer(self.class_hint[1])
        self._buffers += [name, klass]
        hint.res_name = ctypes.cast(name, ctypes.POINTER(ctypes.c_char))
        hint.res_class = ctypes.cast(klass, ctypes.POINTER(ctypes.c_char))
        self.class_addresses = (
            ctypes.cast(hint.res_name, ctypes.c_void_p).value,
            ctypes.cast(hint.res_class, ctypes.c_void_p).value,
        )
        return 1

    def XFetchName(self, display, window, name_ref):
        buffer = ctypes.create_string_buffer(self.window_name)
        self._buffers.append(buffer)
        name_ref._obj.value = ctypes.addressof(buffer)
        return 1

    def XGetWindowProperty(
        self,
        display,
        window,
        atom,
        offset,
        length,
        delete,
        req_type,
        actual_type,
        actual_format,
        count,
        remaining,
        data,
    ):
        self.requested_type = req_type
        name = self._atom_names.get(atom)
        if name == b"_NET_CLIENT_LIST":
            if not self.client_list:
                return 0
            clients = (ctypes.c_ulong * len(self.client_list))(*self.client_list)
            self._buffers.append(clients)
            actual_type._obj.value = 33  # WINDOW
            actual_format._obj.value = 32
            count._obj.value = len(self.client_list)
            _store_pointer(data, ctypes.addressof(clients))
            return 0
        if self.net_wm_name:
            buffer = ctypes.create_string_buffer(self.net_wm_name)
            self._buffers.append(buffer)
            actual_type._obj.value = 39  # UTF8_STRING
            actual_format._obj.value = 8
            count._obj.value = len(self.net_wm_name)
            _store_pointer(data, ctypes.addressof(buffer))
            return 0
        values = (ctypes.c_ulong * 1)(self.pid)
        self._buffers.append(values)
        actual_type._obj.value = 6  # CARDINAL
        actual_format._obj.value = 32
        count._obj.value = 1
        _store_pointer(data, ctypes.addressof(values))
        return 0

    def XQueryTree(self, display, window, root_ref, parent_ref, children_ref, count_ref):
        children = (ctypes.c_ulong * len(self.children))(*self.children)
        self._buffers.append(children)
        _store_pointer(children_ref, ctypes.addressof(children))
        count_ref._obj.value = len(self.children)
        root_ref._obj.value = 1
        parent_ref._obj.value = 0
        return 1

    def XFree(self, pointer):
        self.freed.append(ctypes.cast(pointer, ctypes.c_void_p).value)


def test_window_class_decodes_and_frees_the_xlib_pointers() -> None:
    lib = _FakeX11()
    assert _x11._window_class(lib, 1, 2) == "CoachHUD"
    assert lib.freed == list(lib.class_addresses)


def test_title_prefers_the_utf8_property() -> None:
    lib = _FakeX11()
    lib.net_wm_name = "Città — partita".encode()
    assert _x11._title(lib, 1, 2) == "Città — partita"


def test_title_falls_back_to_wm_name_and_frees_it() -> None:
    lib = _FakeX11()
    lib.net_wm_name = b""
    assert _x11._title(lib, 1, 2) == "CoachHUD - live match"
    assert ctypes.addressof(lib._buffers[-1]) in lib.freed


def test_window_pid_reads_a_cardinal_property() -> None:
    lib = _FakeX11()
    assert _x11._window_pid(lib, 1, 2) == 4242
    assert lib.requested_type == 0  # AnyPropertyType, not CARDINAL


def test_property_returns_nothing_when_the_server_has_no_type() -> None:
    class _Empty(_FakeX11):
        def XGetWindowProperty(self, *args):
            return 0

    assert _x11._property(_Empty(), 1, 2, "_NET_WM_NAME") == (0, b"")


class _FakeServer:
    """Just enough libX11 to answer the Xwayland probe."""

    def __init__(self, xwayland: bool) -> None:
        self.xwayland = xwayland
        self.closed = 0

    def XQueryExtension(self, display, name, opcode, event, error):
        return 1 if (name == b"XWAYLAND" and self.xwayland) else 0

    def XOpenDisplay(self, name):
        return 1

    def XCloseDisplay(self, display):
        self.closed += 1
        return 0


def test_xwayland_reason_reports_a_rootless_server(monkeypatch) -> None:
    monkeypatch.setattr(_x11.sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    server = _FakeServer(xwayland=True)
    monkeypatch.setattr(_x11, "_library", lambda: server)
    reason = _x11.xwayland_reason()
    assert reason is not None and "Xwayland" in reason
    assert server.closed == 1


def test_xwayland_reason_is_silent_on_a_real_x_server(monkeypatch) -> None:
    monkeypatch.setattr(_x11.sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(_x11, "_library", lambda: _FakeServer(xwayland=False))
    assert _x11.xwayland_reason() is None


def test_xwayland_reason_needs_a_display(monkeypatch) -> None:
    monkeypatch.setattr(_x11.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(_x11, "_library", lambda: _FakeServer(xwayland=True))
    assert _x11.xwayland_reason() is None


def test_display_available_reports_xwayland_instead_of_a_protocol_error(monkeypatch) -> None:
    from coachhud.capture import grabbers

    monkeypatch.setattr(grabbers.sys, "platform", "linux")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(grabbers, "_xwayland_reason", lambda: "Xwayland display: needs X11")
    available, reason = grabbers.display_available()
    assert available is False
    assert "Xwayland" in reason


def test_wayland_reason_flags_a_wayland_session(monkeypatch) -> None:
    monkeypatch.setattr(_x11.sys, "platform", "linux")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    reason = _x11.wayland_reason()
    assert reason is not None and "Wayland" in reason

    monkeypatch.delenv("WAYLAND_DISPLAY")
    assert _x11.wayland_reason() is None


def test_cardinals_decode_little_endian_words() -> None:
    raw = b"\x07\x00\x00\x00\xef\xbe\xad\xde"
    assert _x11._cardinals(raw) == [7, 0xDEADBEEF]


def test_client_list_reads_the_window_manager_list() -> None:
    lib = _FakeX11()
    lib.client_list = [0x60000B, 0x1800003]
    assert _x11._client_list(lib, 1, 2) == [0x60000B, 0x1800003]


def test_client_list_is_empty_without_the_property() -> None:
    assert _x11._client_list(_FakeX11(), 1, 2) == []


def test_children_are_read_and_freed() -> None:
    lib = _FakeX11()
    lib.children = [11, 12]
    assert _x11._children(lib, 1, 2) == [11, 12]
    assert ctypes.addressof(lib._buffers[-1]) in lib.freed


def test_client_window_descends_from_a_frame_to_the_client() -> None:
    lib = _FakeX11()
    lib.class_windows = {2}
    lib.children = [2, 3]
    assert _x11._client_window(lib, 1, 1) == 2
    assert _x11._client_window(lib, 1, 2) == 2
