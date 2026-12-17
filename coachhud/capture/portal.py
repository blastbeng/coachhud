"""Wayland capture through the desktop portals.

A Wayland compositor does not let an ordinary client read another window, so there is
nothing to point ``mss`` at. The documented, user-mode way in is the desktop portal: it asks
the user for permission once and then hands over pixels. That is the same permission model a
recorder has, it needs no elevation and it touches no compositor internals.

There are two transports, both implemented here or next to it:

* ``org.freedesktop.portal.Screenshot`` — this module. One image per request, no extra
  dependency, and the fallback the product guarantees. A request may raise a consent
  dialog, so it is ticked slowly and used for "Ask now" and for every grab when no stream
  is available.
* ``org.freedesktop.portal.ScreenCast`` — :mod:`coachhud.capture.portal_stream`. A live
  PipeWire stream, decoded with the optional ``[fast-capture]`` extra. It is what the
  preview and a fast coaching tick use when the extra is installed, and it degrades to a
  reported single-shot path when it is not.

The D-Bus calls are sent as raw ``Message`` objects on purpose. Introspecting
xdg-desktop-portal means parsing its XML, and current releases expose property names such
as ``power-saver-enabled`` that ``dbus-next``'s strict parser rejects; a method call by
name cannot be broken that way.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable
from urllib.parse import unquote, urlparse

from PIL import Image

from coachhud.capture.base import CaptureError, CaptureUnavailable, Frame, now
from coachhud.capture.grabbers import DEFAULT_MAX_WIDTH

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.capture.portal_stream import StreamClient
    from coachhud.capture.targets import Target

PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
SCREENSHOT_INTERFACE = "org.freedesktop.portal.Screenshot"
REQUEST_INTERFACE = "org.freedesktop.portal.Request"

#: ``Response`` codes from the portal specification.
RESPONSE_SUCCESS = 0
RESPONSE_CANCELLED = 1

#: What the user is told when the screenshot permission dialog was cancelled: the
#: manual pass asserts this wording stays plain and actionable.
SCREENSHOT_DENIED_MESSAGE = (
    "the screenshot request was cancelled in the desktop's permission dialog: "
    "allow it once and ask again"
)

#: Longest edge requested from the model, never upscaled; the same cap as every backend.
DEFAULT_TIMEOUT_S = 20.0


class PortalError(CaptureError):
    """The portal is present but the request did not produce a frame."""


class PortalUnavailable(CaptureUnavailable):
    """No usable screenshot portal on this machine."""


class PortalTimeout(PortalError):
    """The portal never answered: usually a consent dialog nobody accepted."""


class PortalDenied(PortalError):
    """The user (or the desktop) refused the request."""


@dataclass(frozen=True)
class Region:
    """The part of the output the model should see, in output pixels."""

    x: int
    y: int
    width: int
    height: int

    @classmethod
    def parse(cls, text: str) -> Region | None:
        """Parse ``x,y,width,height``; an empty string means "the whole output"."""
        cleaned = (text or "").strip().replace(";", ",")
        if not cleaned:
            return None
        parts = [part.strip() for part in cleaned.split(",")]
        if len(parts) != 4:
            raise PortalError(
                f"capture.region is {text!r}: write it as 'x,y,width,height', "
                "or leave it empty to capture the whole output"
            )
        try:
            values = [int(part) for part in parts]
        except ValueError as exc:
            raise PortalError(f"capture.region {text!r} is not four whole numbers") from exc
        x, y, width, height = values
        if min(x, y) < 0 or width <= 0 or height <= 0:
            raise PortalError(
                f"capture.region {text!r} needs x and y >= 0 and a width and height > 0"
            )
        return cls(x, y, width, height)

    @classmethod
    def from_target(cls, target: Target | None) -> Region | None:
        """Use the geometry of a portal target, which is a crop, not a window."""
        if target is None or target.width <= 0 or target.height <= 0:
            return None
        return cls(int(target.left), int(target.top), int(target.width), int(target.height))

    def describe(self) -> str:
        """Return the region the way the doctor and the log print it."""
        return f"{self.width}x{self.height}+{self.x}+{self.y}"

    def crop(self, image: Image.Image) -> Image.Image:
        """Cut the region out of a full-output screenshot."""
        right, bottom = self.x + self.width, self.y + self.height
        if right > image.width or bottom > image.height:
            raise PortalError(
                f"region {self.describe()} is outside the {image.width}x{image.height} "
                "screenshot: choose the region again in the window picker"
            )
        return image.crop((self.x, self.y, right, bottom))


@runtime_checkable
class ScreenshotClient(Protocol):
    """Anything that can hand back one screenshot file, for tests and for the portal."""

    name: str

    def available(self) -> bool:
        """Return True when a screenshot can be requested right now."""

    def describe(self) -> str:
        """Return a short human description for the doctor."""

    def request_screenshot(self) -> Path:
        """Ask for one screenshot and return the file the desktop wrote."""


def _run_awaitable(factory: Any, timeout: float) -> Any:
    """Run an awaitable produced by ``factory`` and return its result, synchronously."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(asyncio.wait_for(factory(), timeout))

    # Called from a thread that already owns a loop (a Qt worker): use a private one.
    import threading

    outcome: dict[str, Any] = {}

    def worker() -> None:
        try:
            outcome["value"] = asyncio.run(asyncio.wait_for(factory(), timeout))
        except BaseException as exc:  # re-raised in the caller's thread
            outcome["error"] = exc

    thread = threading.Thread(target=worker, name="coachhud-portal", daemon=True)
    thread.start()
    thread.join(timeout + 5)
    if "error" in outcome:
        raise outcome["error"]
    if "value" not in outcome:
        raise PortalTimeout(f"the portal did not answer within {timeout:.0f}s")
    return outcome["value"]


def _bus_address() -> str | None:
    """Return the session bus address, or None when there is no session bus."""
    address = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    return address or None


async def _portal_call(
    bus: Any,
    *,
    interface: str,
    member: str,
    signature: str,
    body: list[Any],
    timeout: float,
    token: str = "",
) -> tuple[int, dict[str, Any]]:
    """Call a portal method that answers through the ``Response`` signal of its request.

    Every portal method that may prompt the user returns a request handle immediately and
    answers later on the request's own path, so this helper watches those paths, maps the
    error names to the typed exceptions the app reports, and returns the response code with
    its results. Sharing it keeps the screenshot and the ScreenCast paths identical in how
    they wait, time out and report a refusal.
    """
    from dbus_next import Message, MessageType

    loop = asyncio.get_running_loop()
    answered: asyncio.Future[tuple[int, dict[str, Any]]] = loop.create_future()
    watched: set[str] = set()
    if token:
        # The request path is derived from the caller's unique name and the handle token, so
        # it can be watched before the reply arrives: a desktop may answer very fast.
        sender = (getattr(bus, "unique_name", "") or "").lstrip(":").replace(".", "_") or "0"
        watched.add(f"{PORTAL_PATH}/request/{sender}/{token}")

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
            interface=interface,
            member=member,
            signature=signature,
            body=body,
        )
    )
    if reply.message_type == MessageType.ERROR:
        name = getattr(reply, "error_name", "") or "unknown error"
        if name.endswith("UnknownMethod") or name.endswith("UnknownInterface"):
            raise PortalUnavailable(
                f"this desktop does not implement {interface}: install the portal backend "
                "of your desktop (for example xdg-desktop-portal-gnome)"
            )
        detail = reply.body[0] if reply.body else ""
        raise PortalError(f"the portal refused the request: {name} {detail}".strip())
    if reply.body and isinstance(reply.body[0], str):
        watched.add(reply.body[0])

    try:
        return await asyncio.wait_for(answered, timeout)
    except TimeoutError as exc:
        raise PortalTimeout(
            f"the portal did not answer within {timeout:.0f}s: a permission "
            "dialog may be waiting for you on the desktop"
        ) from exc


class PortalScreenshotClient:
    """The real client: ``dbus-next``, the session bus and ``org.freedesktop.portal``."""

    name = SCREENSHOT_INTERFACE

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_S,
        bus_address: str | None = None,
        connect: Any = None,
    ) -> None:
        self.timeout = float(timeout)
        self._bus_address = bus_address
        self._connect = connect
        self._probed: bool | None = None
        self._reason = ""

    # -------------------------------------------------------------- availability
    def available(self) -> bool:
        """Probe the session bus once and remember the answer."""
        if self._probed is None:
            try:
                _run_awaitable(self._probe, min(self.timeout, 5.0))
                self._probed = True
            except PortalError as exc:
                self._probed = False
                self._reason = str(exc)
            except Exception as exc:  # a broken bus is a reason, not a traceback
                self._probed = False
                self._reason = f"the session bus could not be reached: {exc}"
        return bool(self._probed)

    @property
    def unavailable_reason(self) -> str:
        """Why :meth:`available` said no, in words the doctor can print."""
        return self._reason

    def describe(self) -> str:
        """Describe the portal, or why it cannot be used."""
        if not self.available():
            return f"Wayland screenshot portal unavailable: {self._reason}"
        where = self._bus_address or _bus_address() or "session bus"
        return (
            f"Wayland screenshot portal ({SCREENSHOT_INTERFACE}) on {where}, one frame per request"
        )

    async def _probe(self) -> None:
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
                raise PortalUnavailable(f"{PORTAL_BUS} did not answer the introspection call")
            xml = reply.body[0] if reply.body else ""
            # The raw XML is searched on purpose: parsing it would fail on current portal
            # releases, whose property names contain hyphens.
            if SCREENSHOT_INTERFACE not in str(xml):
                raise PortalUnavailable(
                    f"this desktop exposes no {SCREENSHOT_INTERFACE}: install the "
                    "portal backend of your desktop (for example xdg-desktop-portal-gnome)"
                )
        finally:
            bus.disconnect()

    # ------------------------------------------------------------------- request
    def request_screenshot(self) -> Path:
        """Ask for one screenshot; return the file the desktop wrote.

        The awaitable enforces the portal timeout itself, so the outer guard only needs
        enough slack to let that typed error travel back to the caller.
        """
        return _run_awaitable(self._request, self.timeout + 5)

    async def _new_bus(self) -> Any:
        if self._connect is not None:
            return await self._connect()
        address = self._bus_address or _bus_address()
        try:
            from dbus_next.aio import MessageBus
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise PortalUnavailable(f"dbus-next is not installed: {exc}") from exc
        if address is None:
            raise PortalUnavailable(
                "no session bus (DBUS_SESSION_BUS_ADDRESS is unset): the portal needs the "
                "graphical session, not a bare SSH login"
            )
        try:
            return await MessageBus(bus_address=address).connect()
        except Exception as exc:
            raise PortalUnavailable(
                f"the session bus at {address} refused the connection: {exc}"
            ) from exc

    async def _request(self) -> Path:
        from dbus_next import Variant

        bus = await self._new_bus()
        token = f"coachhud_{int(time.time() * 1000)}"
        try:
            response, results = await _portal_call(
                bus,
                interface=SCREENSHOT_INTERFACE,
                member="Screenshot",
                signature="sa{sv}",
                body=[
                    "",
                    {
                        "interactive": Variant("b", False),
                        "handle_token": Variant("s", token),
                    },
                ],
                timeout=self.timeout,
                token=token,
            )
        finally:
            bus.disconnect()

        if response == RESPONSE_CANCELLED:
            raise PortalDenied(SCREENSHOT_DENIED_MESSAGE)
        if response != RESPONSE_SUCCESS:
            raise PortalError(f"the portal returned response code {response}")
        uri = results.get("uri")
        value = getattr(uri, "value", uri)
        if not isinstance(value, str) or not value:
            raise PortalError("the portal answered without a screenshot file")
        return _path_from_uri(value)


def _path_from_uri(value: str) -> Path:
    """Turn the portal's ``file://`` URI (or bare path) into a :class:`Path`."""
    parsed = urlparse(value)
    if not parsed.scheme:
        return Path(value)
    if parsed.scheme != "file":
        raise PortalError(f"the portal returned {value!r}, which is not a local file")
    return Path(unquote(parsed.path))


def discard_screenshot(path: Path) -> bool:
    """Delete the file the portal wrote for this request.

    The portal creates a new file per request — GNOME writes it into the user's Pictures
    folder — so leaving it there would mean one screenshot saved on every ask, which the
    product promises not to do. Only the exact path the portal returned is removed;
    nothing else in that folder is touched. The only way to keep a frame is
    ``--debug-capture``, which writes inside ``artifacts/`` and nowhere else.
    """
    try:
        if not path.is_file():
            return False
        path.unlink()
    except OSError:
        return False
    return True


class WaylandPortalGrabber:
    """Grab frames of the output through the portal and crop the chosen region.

    Two transports, one contract: a live ``ScreenCast`` stream when this session can open
    one, and one screenshot per grab otherwise. The stream is preferred because a preview
    and a fast tick need more than one image per request; the screenshot portal is the
    fallback the product guarantees, and :meth:`describe` says which one is in use and why.
    """

    name = "wayland_portal"

    def __init__(
        self,
        target: Target | None = None,
        *,
        max_width: int = DEFAULT_MAX_WIDTH,
        region: Region | None = None,
        client: ScreenshotClient | None = None,
        timeout: float = DEFAULT_TIMEOUT_S,
        stream: StreamClient | None = None,
    ) -> None:
        self.target = target
        self.max_width = int(max_width)
        self.region = region if region is not None else Region.from_target(target)
        self.client = client or PortalScreenshotClient(timeout=timeout)
        self.stream = stream
        self.timeout = float(timeout)

    @property
    def streaming(self) -> bool:
        """Return True when frames come from a live stream rather than per-request shots."""
        return self.stream is not None and bool(self.stream.available())

    def available(self) -> bool:
        """Return True when a stream or a screenshot portal answers on this session."""
        if self.streaming:
            return True
        return bool(self.client.available())

    def describe(self) -> str:
        """Describe the transport in use, the region and the downscale rule."""
        if self.streaming and self.stream is not None:
            detail = f"{self.stream.describe()}; live stream"
        else:
            detail = f"{self.client.describe()}"
            if self.stream is not None:
                reason = getattr(self.stream, "unavailable_reason", "") or "unavailable"
                detail += f"; single-shot because {reason}"
        if self.region is not None:
            detail += f"; region {self.region.describe()}"
        elif self.target is not None:
            detail += "; whole output"
        else:
            detail += "; no screen source attached"
        return f"{detail}, downscaled to {self.max_width}px wide at most"

    def grab(self) -> Frame:
        """Return one frame of the chosen region, from the stream when it runs."""
        if not self.available():
            raise PortalUnavailable(self.describe())
        image = self._stream_image() if self.streaming else None
        if image is None:
            image = self._screenshot_image()

        if self.region is not None:
            image = self.region.crop(image)
        if self.max_width > 0 and image.width > self.max_width:
            height = max(1, round(image.height * self.max_width / image.width))
            image = image.resize((self.max_width, height), Image.Resampling.LANCZOS)
        return Frame(image=image, captured_at=now(), source=self.name)

    def _stream_image(self) -> Image.Image | None:
        """Pull the newest live frame; a stream that stalls is a typed error, not silence."""
        if self.stream is None:
            return None
        image = self.stream.next_image(max(1.0, min(self.timeout, 5.0)))
        if image is None:
            raise PortalTimeout(
                "the portal stream produced no frame: the source was closed, minimised or the "
                "desktop paused the capture; re-attach it in the window picker"
            )
        return image

    def _screenshot_image(self) -> Image.Image:
        """Ask the portal for one screenshot and read it, deleting the copy afterwards."""
        path = self.client.request_screenshot()
        try:
            with Image.open(path) as handle:
                return handle.convert("RGB")
        except OSError as exc:
            raise PortalError(f"the portal wrote {path.name}, which cannot be read: {exc}") from exc
        finally:
            discard_screenshot(path)

    def close(self) -> None:
        """Release the live stream and its portal session, if one was opened."""
        if self.stream is not None:
            self.stream.close()


class FakeScreenshotClient:
    """A portal stand-in that writes a known PNG: the offline Wayland path for tests."""

    name = "fake portal"

    def __init__(
        self,
        image: Image.Image | None = None,
        *,
        failure: Exception | None = None,
    ) -> None:
        self.image = image or Image.new("RGB", (640, 360), (32, 64, 96))
        self.failure = failure
        self.requests = 0
        self.paths: list[Path] = []

    def available(self) -> bool:
        """Always available: this client needs no bus."""
        return self.failure is None

    def describe(self) -> str:
        """Describe the stand-in for the doctor."""
        return "fake portal (a fixed frame, no D-Bus)"

    def request_screenshot(self) -> Path:
        """Write the fixed image to a temporary file and return its path."""
        self.requests += 1
        if self.failure is not None:
            raise self.failure
        handle, name = tempfile.mkstemp(prefix="coachhud-fake-portal-", suffix=".png")
        os.close(handle)
        path = Path(name)
        self.image.save(path, format="PNG")
        self.paths.append(path)
        return path


__all__ = [
    "DEFAULT_MAX_WIDTH",
    "DEFAULT_TIMEOUT_S",
    "PORTAL_BUS",
    "PORTAL_PATH",
    "REQUEST_INTERFACE",
    "RESPONSE_CANCELLED",
    "RESPONSE_SUCCESS",
    "SCREENSHOT_DENIED_MESSAGE",
    "SCREENSHOT_INTERFACE",
    "FakeScreenshotClient",
    "PortalDenied",
    "PortalError",
    "PortalScreenshotClient",
    "PortalTimeout",
    "PortalUnavailable",
    "Region",
    "ScreenshotClient",
    "WaylandPortalGrabber",
    "discard_screenshot",
]
