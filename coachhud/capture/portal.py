"""Wayland capture through the desktop portals: one screenshot per request.

A Wayland compositor does not let an ordinary client read another window, so there is
nothing to point ``mss`` at. The documented, user-mode way in is
``org.freedesktop.portal.Screenshot``: the desktop asks the user for permission once, hands
back a file URI, and the app reads those pixels. That is the same permission model a
recorder has, it needs no elevation and it touches no compositor internals.

The portal is slow by design — a request may raise a consent dialog — so it is used for
"Ask now" (one frame per request), never for a live stream. ``ScreenCast`` would allow a
stream and is the preferred path when the optional GStreamer extra is installed; this
module implements the fallback the product guarantees: a single screenshot that always
works with nothing but ``dbus-next``.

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

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.capture.targets import Target

PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
SCREENSHOT_INTERFACE = "org.freedesktop.portal.Screenshot"
REQUEST_INTERFACE = "org.freedesktop.portal.Request"

#: ``Response`` codes from the portal specification.
RESPONSE_SUCCESS = 0
RESPONSE_CANCELLED = 1

#: Longest edge requested from the model, never upscaled.
DEFAULT_MAX_WIDTH = 1280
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
        from dbus_next import Message, MessageType, Variant

        bus = await self._new_bus()
        token = f"coachhud_{int(time.time() * 1000)}"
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
                body = message.body or []
                response = int(body[0]) if body else -1
                results = body[1] if len(body) > 1 else {}
                answered.set_result((response, results))
            return False

        bus.add_message_handler(on_response)
        try:
            reply = await bus.call(
                Message(
                    destination=PORTAL_BUS,
                    path=PORTAL_PATH,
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
                )
            )
            if reply.message_type == MessageType.ERROR:
                name = getattr(reply, "error_name", "") or "unknown error"
                if name.endswith("UnknownMethod") or name.endswith("UnknownInterface"):
                    raise PortalUnavailable(
                        f"this desktop does not implement {SCREENSHOT_INTERFACE}: install the "
                        "portal backend of your desktop (for example xdg-desktop-portal-gnome)"
                    )
                detail = reply.body[0] if reply.body else ""
                raise PortalError(f"the portal refused the request: {name} {detail}".strip())
            if reply.body and isinstance(reply.body[0], str):
                watched.add(reply.body[0])

            try:
                response, results = await asyncio.wait_for(answered, self.timeout)
            except TimeoutError as exc:
                raise PortalTimeout(
                    f"the portal did not answer within {self.timeout:.0f}s: a permission "
                    "dialog may be waiting for you on the desktop"
                ) from exc
        finally:
            bus.disconnect()

        if response == RESPONSE_CANCELLED:
            raise PortalDenied(
                "the screenshot request was cancelled in the desktop's permission dialog: "
                "allow it once and ask again"
            )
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
    """Delete a file the portal wrote, and only in a runtime or temporary directory.

    "No image is saved unless ``--debug-capture``" is a promise of the product, so the
    screenshot is removed as soon as it has been read. A desktop that saves into the user's
    Pictures folder is left alone: deleting a user's file is worse than leaving it.
    """
    roots = {tempfile.gettempdir(), os.environ.get("XDG_RUNTIME_DIR", "")}
    roots.discard("")
    resolved = path.resolve()
    for root in roots:
        try:
            resolved.relative_to(Path(root).resolve())
        except ValueError:
            continue
        try:
            resolved.unlink()
        except OSError:
            return False
        return True
    return False


class WaylandPortalGrabber:
    """Grab one screenshot of the output through the portal and crop the chosen region."""

    name = "wayland_portal"

    def __init__(
        self,
        target: Target | None = None,
        *,
        max_width: int = DEFAULT_MAX_WIDTH,
        region: Region | None = None,
        client: ScreenshotClient | None = None,
        timeout: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self.target = target
        self.max_width = int(max_width)
        self.region = region if region is not None else Region.from_target(target)
        self.client = client or PortalScreenshotClient(timeout=timeout)
        self.timeout = float(timeout)

    def available(self) -> bool:
        """Return True when a screenshot portal answers on this session."""
        return bool(self.client.available())

    def describe(self) -> str:
        """Describe the portal, the region and the downscale rule."""
        detail = self.client.describe()
        if self.region is not None:
            detail += f"; region {self.region.describe()}"
        elif self.target is not None:
            detail += "; whole output"
        else:
            detail += "; no screen source attached"
        return f"{detail}, downscaled to {self.max_width}px wide at most"

    def grab(self) -> Frame:
        """Ask the portal for one frame of the chosen region."""
        if not self.available():
            raise PortalUnavailable(self.client.describe())
        path = self.client.request_screenshot()
        try:
            try:
                with Image.open(path) as handle:
                    image = handle.convert("RGB")
            except OSError as exc:
                raise PortalError(
                    f"the portal wrote {path.name}, which cannot be read: {exc}"
                ) from exc
        finally:
            discard_screenshot(path)

        if self.region is not None:
            image = self.region.crop(image)
        if self.max_width > 0 and image.width > self.max_width:
            height = max(1, round(image.height * self.max_width / image.width))
            image = image.resize((self.max_width, height), Image.Resampling.LANCZOS)
        return Frame(image=image, captured_at=now(), source=self.name)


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
