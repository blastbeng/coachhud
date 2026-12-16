"""The Wayland live path (ScreenCast), offline: negotiation, decoding hooks, fallbacks.

Nothing here needs a session bus, a compositor, PipeWire or GStreamer. The D-Bus half runs
against a scripted stand-in bus, the decoding half against a fake decoder, and the grabber
half against a fake stream, so the transport the product promises is pinned by tests that
run on a runner with no desktop at all.
"""

from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace

import pytest
from PIL import Image

from coachhud.capture import factory
from coachhud.capture.base import CaptureUnavailable
from coachhud.capture.portal import (
    FakeScreenshotClient,
    PortalDenied,
    PortalTimeout,
    Region,
    WaylandPortalGrabber,
)
from coachhud.capture.portal_stream import (
    SCREENCAST_INTERFACE,
    SESSION_INTERFACE,
    FakeStreamClient,
    PortalScreenCastClient,
    ScreenCastStream,
    StreamError,
    StreamSource,
    StreamUnavailable,
    decode_available,
    pipeline_description,
)
from coachhud.config import Config

INTROSPECT_XML = (
    "<node><interface name='org.freedesktop.portal.ScreenCast'></interface>"
    "<interface name='org.freedesktop.portal.Screenshot'></interface></node>"
)


# ------------------------------------------------------------------------ the pipeline
def test_the_pipeline_reads_one_node_and_keeps_only_the_newest_frame() -> None:
    described = pipeline_description(9, 42)

    assert "pipewiresrc path=9 target-object=42" in described
    assert "videoconvert" in described
    assert "video/x-raw,format=RGB" in described
    # A slow consumer must never build a backlog of stale frames.
    assert "drop=true" in described
    assert "max-buffers=2" in described


def test_the_decoder_reports_what_is_missing_instead_of_assuming_gstreamer() -> None:
    ready, detail = decode_available()

    assert isinstance(ready, bool)
    if not ready:
        assert "fast-capture" in detail or "GStreamer" in detail or "pipewiresrc" in detail


# --------------------------------------------------------------------------- the bus
class _ScriptedBus:
    """A stand-in session bus that answers the ScreenCast conversation by method name."""

    unique_name = ":1.42"

    def __init__(
        self,
        *,
        streams: list | None = None,
        response: int = 0,
        introspect: str = INTROSPECT_XML,
        start_error: str = "",
        fd: int | None = None,
    ) -> None:
        self.streams = streams if streams is not None else []
        self.response = response
        self.introspect = introspect
        self.start_error = start_error
        self.fd = fd if fd is not None else os.dup(0)
        self.calls: list = []
        self.handlers: list = []
        self.disconnected = False

    def add_message_handler(self, handler) -> None:
        self.handlers.append(handler)

    def disconnect(self) -> None:
        self.disconnected = True

    def _token_of(self, message) -> str:
        for part in message.body:
            if isinstance(part, dict) and "handle_token" in part:
                return part["handle_token"].value
        return ""

    async def call(self, message):
        from dbus_next import MessageType, Variant

        self.calls.append(message)
        if message.member == "Introspect":
            return SimpleNamespace(message_type=MessageType.METHOD_RETURN, body=[self.introspect])
        if message.member == "OpenPipeWireRemote":
            if self.response != 0:
                return SimpleNamespace(
                    message_type=MessageType.ERROR, body=[], error_name="org.freedesktop.DBus.Error"
                )
            return SimpleNamespace(
                message_type=MessageType.METHOD_RETURN,
                body=[SimpleNamespace(take=lambda: self.fd)],
            )
        if message.member == "Close":
            return SimpleNamespace(message_type=MessageType.METHOD_RETURN, body=[])

        token = self._token_of(message)
        path = f"/org/freedesktop/portal/desktop/request/1_42/{token}"
        if message.member == "Start" and self.start_error:
            return SimpleNamespace(
                message_type=MessageType.ERROR, body=["no"], error_name=self.start_error
            )
        results: dict = {}
        if message.member == "CreateSession":
            results = {
                "session_handle": Variant("s", "/org/freedesktop/portal/desktop/session/1_42/cast")
            }
        if message.member == "Start":
            results = {"streams": self.streams}
        signal = SimpleNamespace(
            message_type=MessageType.SIGNAL,
            interface="org.freedesktop.portal.Request",
            member="Response",
            path=path,
            body=[self.response, results],
        )
        asyncio.get_running_loop().call_soon(lambda: [handler(signal) for handler in self.handlers])
        return SimpleNamespace(message_type=MessageType.METHOD_RETURN, body=[path])


def _cast_client(bus: _ScriptedBus) -> PortalScreenCastClient:
    async def connect():
        return bus

    return PortalScreenCastClient(timeout=5.0, connect=connect)


def _sized_stream() -> list:
    from dbus_next import Variant

    return [
        (
            11,
            {
                "size": Variant("(ii)", [1920, 1080]),
                "position": Variant("(ii)", [0, 0]),
            },
        )
    ]


def test_the_session_negotiation_follows_the_documented_call_order() -> None:
    bus = _ScriptedBus(streams=_sized_stream())
    client = _cast_client(bus)

    session = client.open_stream()

    members = [message.member for message in bus.calls]
    assert members == ["CreateSession", "SelectSources", "Start", "OpenPipeWireRemote"]
    for message in bus.calls[:3]:
        assert message.destination == "org.freedesktop.portal.Desktop"
        assert message.interface == SCREENCAST_INTERFACE
    assert bus.calls[1].signature == "oa{sv}", "SelectSources takes the session handle"
    assert bus.calls[2].signature == "osa{sv}", "Start takes the session and a parent window"
    sources = bus.calls[1].body[1]
    assert sources["types"].value & 1, "the monitor source is always requested"
    assert sources["cursor_mode"].value == 0, "the cursor is never part of what the model reads"
    assert sources["multiple"].value is False
    assert session.session_path == "/org/freedesktop/portal/desktop/session/1_42/cast"
    assert session.source == StreamSource(11, 1920, 1080, 0, 0)
    session.close()
    assert bus.disconnected is True
    assert [m.member for m in bus.calls][-1] == "Close"
    assert bus.calls[-1].interface == SESSION_INTERFACE


def test_a_cancelled_session_is_denied_in_plain_words() -> None:
    bus = _ScriptedBus(streams=_sized_stream(), response=1)

    with pytest.raises(PortalDenied):
        _cast_client(bus).open_stream()


def test_a_desktop_without_screencast_is_reported_as_unavailable() -> None:
    bus = _ScriptedBus(introspect="<node><interface name='org.freedesktop.portal.Trash'/></node>")
    client = _cast_client(bus)

    assert client.available() is False
    assert "xdg-desktop-portal-gnome" in client.unavailable_reason
    assert "unavailable" in client.describe()


def test_an_unknown_method_on_start_is_a_typed_refusal() -> None:
    bus = _ScriptedBus(
        streams=_sized_stream(), start_error="org.freedesktop.DBus.Error.UnknownMethod"
    )

    with pytest.raises(StreamUnavailable) as raised:
        _cast_client(bus).open_stream()

    assert "portal backend" in str(raised.value)


def test_a_session_without_a_stream_is_an_error_not_an_empty_preview() -> None:
    bus = _ScriptedBus(streams=[])

    with pytest.raises(StreamError) as raised:
        _cast_client(bus).open_stream()

    assert "without a stream" in str(raised.value)


# ------------------------------------------------------------------------ the stream
class _FakeDecoder:
    """Counts opens and closes; hands back one fixed image per read."""

    def __init__(self, fd: int, node_id: int, *, image: Image.Image | None = None) -> None:
        self.fd = fd
        self.node_id = node_id
        self.image = image or Image.new("RGB", (320, 180), (10, 20, 30))
        self.started = 0
        self.closed = 0
        self.starved = False

    def start(self) -> None:
        self.started += 1

    def read(self, timeout_s: float = 2.0) -> Image.Image | None:
        if self.starved:
            return None
        return self.image

    def close(self) -> None:
        self.closed += 1


def test_the_stream_opens_once_and_releases_everything_on_close() -> None:
    bus = _ScriptedBus(streams=_sized_stream())
    decoders: list[_FakeDecoder] = []

    def decoder_factory(fd: int, node_id: int) -> _FakeDecoder:
        decoder = _FakeDecoder(fd, node_id)
        decoders.append(decoder)
        return decoder

    stream = ScreenCastStream(client=_cast_client(bus), decoder_factory=decoder_factory)

    first = stream.next_image()
    second = stream.next_image()

    assert first is not None and second is not None
    assert len(decoders) == 1, "one session, one decoder, however many frames"
    assert decoders[0].started == 1
    assert "pipewire node 11" in stream.describe()
    stream.close()
    assert decoders[0].closed == 1
    assert bus.disconnected is True


def test_a_stalled_stream_reports_no_frame_instead_of_inventing_one() -> None:
    bus = _ScriptedBus(streams=_sized_stream())
    decoder = _FakeDecoder(0, 11)
    decoder.starved = True
    stream = ScreenCastStream(client=_cast_client(bus), decoder_factory=lambda *_: decoder)

    assert stream.next_image() is None


def test_the_stream_never_opens_without_the_decoder_installed() -> None:
    bus = _ScriptedBus(streams=_sized_stream())
    opened: list = []

    def broken_decoder(fd: int, node_id: int):
        opened.append((fd, node_id))
        raise StreamUnavailable("install the [fast-capture] extra")

    stream = ScreenCastStream(client=_cast_client(bus), decoder_factory=broken_decoder)

    assert stream.next_image() is None, "no frame and no exception: the loop stays alive"
    assert "fast-capture" in stream.unavailable_reason


# ----------------------------------------------------------------------- the grabber
def test_the_grabber_prefers_the_live_stream_and_asks_for_no_screenshot() -> None:
    shots = FakeScreenshotClient(Image.new("RGB", (1920, 1080), (9, 9, 9)))
    live = FakeStreamClient([Image.new("RGB", (1600, 900), (7, 7, 7))])
    grabber = WaylandPortalGrabber(client=shots, stream=live, max_width=800)

    frame = grabber.grab()

    assert grabber.streaming is True
    assert frame.source == "wayland_portal"
    assert frame.image.size == (800, 450), "downscaled, never upscaled"
    assert live.frames == 1
    assert shots.requests == 0, "the screenshot portal is not touched while the stream runs"
    assert "live stream" in grabber.describe()
    grabber.close()
    assert live.closed == 1


def test_the_grabber_crops_the_stream_to_the_chosen_region() -> None:
    live = FakeStreamClient([Image.new("RGB", (800, 600), (7, 7, 7))])
    grabber = WaylandPortalGrabber(stream=live, region=Region(100, 50, 200, 100))

    assert grabber.grab().image.size == (200, 100)


def test_without_a_stream_the_grabber_falls_back_and_says_why() -> None:
    shots = FakeScreenshotClient(Image.new("RGB", (640, 360), (9, 9, 9)))
    offline = FakeStreamClient(failure=StreamUnavailable("the [fast-capture] extra is missing"))
    grabber = WaylandPortalGrabber(client=shots, stream=offline)

    assert grabber.streaming is False
    assert grabber.grab().image.size == (640, 360)
    assert shots.requests == 1
    described = grabber.describe()
    assert "single-shot" in described
    assert "fast-capture" in described


def test_a_stream_that_stalls_is_a_typed_pause_not_silence() -> None:
    live = FakeStreamClient([Image.new("RGB", (640, 360), (7, 7, 7))])
    live.failure = None
    grabber = WaylandPortalGrabber(stream=live)
    live.next_image = lambda timeout_s=2.0: None  # type: ignore[method-assign]

    with pytest.raises(PortalTimeout) as raised:
        grabber.grab()

    assert "re-attach it in the window picker" in str(raised.value)


def test_a_refused_stream_permission_is_reported_as_a_capture_failure() -> None:
    live = FakeStreamClient(failure=PortalDenied("cancelled in the dialog"))
    grabber = WaylandPortalGrabber(stream=live)

    assert grabber.available() is False
    with pytest.raises(CaptureUnavailable):
        grabber.grab()


# ----------------------------------------------------------------------- the factory
def test_the_factory_asks_for_the_stream_unless_it_is_switched_off() -> None:
    config = Config.defaults()
    config.set("capture.backend", "wayland_portal")

    with_stream = factory.create_grabber(config)
    assert isinstance(with_stream, WaylandPortalGrabber)
    assert isinstance(with_stream.stream, ScreenCastStream)

    config.set("capture.stream", False)
    without = factory.create_grabber(config)
    assert isinstance(without, WaylandPortalGrabber)
    assert without.stream is None
