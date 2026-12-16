"""The Wayland portal path, offline: region maths, the grabber, and the D-Bus contract.

The D-Bus half runs against an injected stand-in bus, so the request path, the
``handle_token``, the ``Response`` mapping and the error taxonomy are all pinned without a
session bus, a compositor or a permission dialog.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from coachhud.capture import factory
from coachhud.capture.base import CaptureUnavailable
from coachhud.capture.grabbers import DEFAULT_MAX_WIDTH
from coachhud.capture.portal import (
    FakeScreenshotClient,
    PortalDenied,
    PortalError,
    PortalScreenshotClient,
    PortalTimeout,
    PortalUnavailable,
    Region,
    WaylandPortalGrabber,
    _path_from_uri,
    discard_screenshot,
)
from coachhud.capture.targets import PORTAL_HANDLE, PortalEnumerator, Target, filter_targets
from coachhud.config import Config


# --------------------------------------------------------------------------- regions
def test_a_region_parses_the_documented_form() -> None:
    assert Region.parse("10,20,300,200") == Region(10, 20, 300, 200)
    assert Region.parse(" 5 ; 6 ; 7 ; 8 ") == Region(5, 6, 7, 8)


def test_an_empty_region_means_the_whole_output() -> None:
    assert Region.parse("") is None
    assert Region.parse("   ") is None


@pytest.mark.parametrize(
    "text",
    ["1,2,3", "1,2,3,4,5", "a,b,c,d", "1,2,0,10", "1,2,10,0", "-1,0,10,10"],
)
def test_a_bad_region_explains_what_is_wrong(text: str) -> None:
    with pytest.raises(PortalError) as raised:
        Region.parse(text)
    assert "capture.region" in str(raised.value)


def test_a_region_crops_and_refuses_to_leave_the_screenshot() -> None:
    image = Image.new("RGB", (100, 80), (1, 2, 3))
    cropped = Region(10, 5, 40, 30).crop(image)
    assert cropped.size == (40, 30)
    with pytest.raises(PortalError) as raised:
        Region(90, 70, 40, 30).crop(image)
    assert "choose the region again" in str(raised.value)


def test_a_portal_target_carries_the_region_not_a_window_size() -> None:
    enumerator = PortalEnumerator(region=Region(100, 50, 800, 400))
    target = enumerator.list()[0]
    assert target.handle == PORTAL_HANDLE
    assert Region.from_target(target) == Region(100, 50, 800, 400)
    assert Region.from_target(None) is None
    assert Region.from_target(Target(handle=PORTAL_HANDLE)) is None


def test_the_screen_source_survives_the_minimum_size_filter() -> None:
    screen = PortalEnumerator().list()[0]
    assert filter_targets([screen]) == [screen], "a full-output source has no size yet"


# --------------------------------------------------------------------------- grabber
def test_the_grabber_reads_one_frame_and_deletes_the_portal_file() -> None:
    client = FakeScreenshotClient(Image.new("RGB", (1920, 1080), (9, 9, 9)))
    grabber = WaylandPortalGrabber(client=client, max_width=1280)

    frame = grabber.grab()

    assert frame.source == "wayland_portal"
    assert frame.image.size == (1280, 720), "downscaled, never upscaled"
    assert client.requests == 1
    assert all(not path.exists() for path in client.paths), "no screenshot is left behind"


def test_the_grabber_crops_the_chosen_region() -> None:
    client = FakeScreenshotClient(Image.new("RGB", (800, 600), (9, 9, 9)))
    grabber = WaylandPortalGrabber(client=client, region=Region(100, 50, 200, 100))

    frame = grabber.grab()

    assert frame.image.size == (200, 100)


def test_a_cancelled_portal_request_is_reported_as_denied() -> None:
    client = FakeScreenshotClient(failure=PortalDenied("cancelled in the dialog"))
    grabber = WaylandPortalGrabber(client=client)

    assert grabber.available() is False
    with pytest.raises(CaptureUnavailable):
        grabber.grab()


def test_the_grabber_description_names_the_region_and_the_portal() -> None:
    client = FakeScreenshotClient()
    described = WaylandPortalGrabber(client=client, region=Region(0, 0, 640, 360)).describe()
    assert "fake portal" in described
    assert "640x360+0+0" in described
    assert f"{DEFAULT_MAX_WIDTH}px" in described


def test_the_portal_copy_is_deleted_wherever_the_desktop_put_it(tmp_path) -> None:
    # GNOME writes the file into the user's Pictures folder: leaving it there would mean
    # one screenshot saved on every ask, so exactly that file is removed.
    pictures = tmp_path / "pictures"
    pictures.mkdir()
    shot = pictures / "Screenshot from 2026-01-01.png"
    shot.write_bytes(b"png")
    neighbour = pictures / "holiday.png"
    neighbour.write_bytes(b"png")

    assert discard_screenshot(shot) is True
    assert not shot.exists()
    assert neighbour.exists(), "only the file the portal returned is removed"
    assert discard_screenshot(shot) is False, "a missing file is a no-op"


# ------------------------------------------------------------------------ D-Bus contract
class _FakeBus:
    """A stand-in session bus: records the call and can answer with a Response."""

    unique_name = ":1.42"

    def __init__(self, reply: object, response: tuple[int, dict] | None = None) -> None:
        self._reply = reply
        self._response = response
        self.message: object | None = None
        self.handlers: list = []
        self.disconnected = False

    def add_message_handler(self, handler) -> None:
        self.handlers.append(handler)

    def disconnect(self) -> None:
        self.disconnected = True

    async def call(self, message):
        from dbus_next import MessageType

        self.message = message
        if self._response is not None:
            response, results = self._response
            signal = SimpleNamespace(
                message_type=MessageType.SIGNAL,
                interface="org.freedesktop.portal.Request",
                member="Response",
                path=getattr(message, "_reply_path", None)
                or f"/org/freedesktop/portal/desktop/request/1_42/"
                f"{message.body[1]['handle_token'].value}",
                body=[response, results],
            )
            asyncio.get_running_loop().call_soon(
                lambda: [handler(signal) for handler in self.handlers]
            )
        return self._reply


def _reply(body: list, *, error: str = "") -> object:
    from dbus_next import MessageType

    kind = MessageType.ERROR if error else MessageType.METHOD_RETURN
    return SimpleNamespace(message_type=kind, body=body, error_name=error)


def _client(bus: _FakeBus, *, timeout: float = 5.0) -> PortalScreenshotClient:
    async def connect():
        return bus

    return PortalScreenshotClient(timeout=timeout, connect=connect)


def test_the_screenshot_call_uses_the_documented_signature_and_a_request_token() -> None:
    from dbus_next import MessageType, Variant

    handle = "/org/freedesktop/portal/desktop/request/1_42/coachhud_x"
    bus = _FakeBus(_reply([handle]), response=(0, {"uri": Variant("s", "/tmp/shot.png")}))
    # The token is generated inside the call, so answer on whatever path it asked for.
    client = _client(bus)

    path = client.request_screenshot()

    assert path == Path("/tmp/shot.png")
    message = bus.message
    assert message.destination == "org.freedesktop.portal.Desktop"
    assert message.interface == "org.freedesktop.portal.Screenshot"
    assert message.member == "Screenshot"
    assert message.signature == "sa{sv}"
    parent, options = message.body
    assert parent == ""
    assert options["interactive"].value is False
    assert options["handle_token"].value.startswith("coachhud_")
    assert message.message_type == MessageType.METHOD_CALL
    assert bus.disconnected is True


def test_a_cancelled_response_becomes_A_portal_denial() -> None:
    bus = _FakeBus(_reply(["/x"]), response=(1, {}))
    with pytest.raises(PortalDenied) as raised:
        _client(bus).request_screenshot()
    assert "permission dialog" in str(raised.value)


def test_an_unknown_response_code_is_an_error() -> None:
    bus = _FakeBus(_reply(["/x"]), response=(2, {}))
    with pytest.raises(PortalError) as raised:
        _client(bus).request_screenshot()
    assert "response code 2" in str(raised.value)


def test_a_desktop_without_the_screenshot_interface_is_unavailable() -> None:
    bus = _FakeBus(_reply(["no"], error="org.freedesktop.DBus.Error.UnknownMethod"))
    with pytest.raises(PortalUnavailable) as raised:
        _client(bus).request_screenshot()
    assert "portal backend" in str(raised.value)


def test_a_silent_portal_times_out_with_an_actionable_reason() -> None:
    bus = _FakeBus(_reply(["/x"]), response=None)
    with pytest.raises(PortalTimeout) as raised:
        _client(bus, timeout=0.2).request_screenshot()
    assert "permission dialog" in str(raised.value)


def test_the_probe_accepts_a_portal_that_exposes_the_interface() -> None:
    xml = "<node><interface name='org.freedesktop.portal.Screenshot'></interface></node>"
    bus = _FakeBus(_reply([xml]))
    assert _client(bus).available() is True


def test_the_probe_reports_a_desktop_without_the_interface() -> None:
    xml = "<node><interface name='org.freedesktop.portal.Trash'></interface></node>"
    client = _client(_FakeBus(_reply([xml])))
    assert client.available() is False
    assert "xdg-desktop-portal-gnome" in client.unavailable_reason
    assert "unavailable" in client.describe()


def test_a_uri_is_turned_into_a_local_path() -> None:
    assert _path_from_uri("file:///tmp/a%20shot.png") == Path("/tmp/a shot.png")
    assert _path_from_uri("/tmp/plain.png") == Path("/tmp/plain.png")
    with pytest.raises(PortalError):
        _path_from_uri("https://example.com/shot.png")


# --------------------------------------------------------------------------- factory
def test_auto_picks_the_portal_on_a_wayland_session(monkeypatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    assert factory.platform_backend() == "wayland_portal"
    assert factory.is_wayland_session() is True


def test_auto_stays_on_mss_outside_a_wayland_session(monkeypatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    assert factory.platform_backend() == "mss"


def test_the_factory_builds_the_portal_pair_and_reads_the_region() -> None:
    config = Config.defaults()
    config.set("capture.backend", "wayland_portal")
    config.set("capture.region", "20,10,640,360")
    config.set("capture.max_width", 320)

    grabber = factory.create_grabber(config)
    enumerator = factory.create_enumerator(config)

    assert isinstance(grabber, WaylandPortalGrabber)
    assert grabber.region == Region(20, 10, 640, 360)
    assert grabber.max_width == 320
    assert isinstance(enumerator, PortalEnumerator)
    assert enumerator.region == Region(20, 10, 640, 360)


def test_the_wayland_screen_source_is_listed_with_the_configured_region() -> None:
    config = Config.defaults()
    config.set("capture.backend", "wayland_portal")
    config.set("capture.region", "40,30,800,450")

    targets = factory.enumerate_windows(config)

    assert len(targets) == 1
    assert targets[0].handle == PORTAL_HANDLE
    assert (targets[0].left, targets[0].top) == (40, 30)
    assert (targets[0].width, targets[0].height) == (800, 450)


def test_the_attached_screen_source_is_found_again_by_its_handle() -> None:
    from coachhud.capture.identity import Identity, attach, store_target

    config = Config.defaults()
    config.set("capture.backend", "wayland_portal")
    screen = PortalEnumerator().list()[0]
    store_target(config, screen)

    stored = Identity.from_config(config)
    assert stored.handle == PORTAL_HANDLE
    assert attach(config, PortalEnumerator().list()) == screen
