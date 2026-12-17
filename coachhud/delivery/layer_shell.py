"""Anchored overlay surface for Wayland compositors that expose wlr-layer-shell.

Qt's Wayland client plugin has no API for ``zwlr_layer_shell_v1``, so the anchored path
is a small standalone Wayland client: it opens its own connection, asks the compositor
for a layer surface on the top layer, and paints the advice text into a shared-memory
buffer with Pillow. The surface is click-through by construction — input is suppressed
and the panel never opens a keyboard seat — and it keeps the same anchor, margin, width,
opacity and theme tokens as the Qt panel.

The optional ``[layer-shell]`` extra (``pywayland``) provides the client and protocol
bindings. Every failure raises :class:`LayerShellUnavailable` so the router falls back to
the frameless Qt window instead of losing the answer.
"""

from __future__ import annotations

import mmap
import os
import queue
import threading
import time
from typing import TYPE_CHECKING, Any

from coachhud.delivery.base import DeliveryError
from coachhud.delivery.transport import LAYER_SHELL_GLOBAL, layer_shell_protocol
from coachhud.theme import Theme, surface_theme

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.config import Config

PADDING = 14
RADIUS = 6
_LINE_GAP = 4

#: protocol enum values, repeated as the fallback when the generated bindings do not
#: expose the nested enum class under the name we expect.
_ANCHORS = {"top": 1, "bottom": 2, "left": 4, "right": 8}
_LAYER_TOP = 2
_KEYBOARD_NONE = 1


class LayerShellUnavailable(DeliveryError):
    """The anchored layer-shell path cannot run here; the frameless panel takes over."""


def _const(owner: Any, *names: str, default: int) -> int:
    """Read a protocol enum value tolerantly across pywayland releases."""
    for name in names:
        value: Any = owner
        for part in name.split("."):
            value = getattr(value, part, None)
            if value is None:
                break
        if isinstance(value, int):
            return int(value)
    return default


def _hex_rgba(value: str, opacity: float = 1.0) -> tuple[int, int, int, int]:
    """Parse ``#rrggbb`` (or ``#rrggbbaa``) into an RGBA tuple."""
    text = str(value or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) not in (6, 8):
        return (37, 37, 38, int(255 * opacity))
    red, green, blue = (int(text[i : i + 2], 16) for i in (0, 2, 4))
    alpha = int(text[6:8], 16) if len(text) == 8 else 255
    return (red, green, blue, int(alpha * max(0.0, min(1.0, opacity))))


def _load_font(config: Config) -> Any:
    """Return a Pillow font for the configured family and point size."""
    from PIL import ImageFont

    size = max(8, int(config.get("delivery.panel_font_size", 14)) * 96 // 72)
    family = str(config.get("delivery.panel_font_family", "") or "")
    candidates = []
    if family:
        candidates.extend(
            [
                family,
                f"/usr/share/fonts/truetype/{family}/{family}.ttf",
                f"/usr/share/fonts/TTF/{family}.ttf",
            ]
        )
    candidates.extend(
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/TTF/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap(text: str, font: Any, width: int) -> list[str]:
    """Wrap plain text to the pixel width, keeping explicit newlines."""
    try:
        measure = font.getlength
    except Exception:  # very old Pillow

        def measure(value: str) -> int:
            return int(font.getsize(value)[0])

    lines: list[str] = []
    for paragraph in str(text or "").splitlines() or [""]:
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if measure(candidate) <= width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _text_height(lines: list[str], font: Any) -> int:
    """Return the pixel height of the wrapped lines."""
    try:
        ascent, descent = font.getmetrics()
        line_height = ascent + descent
    except Exception:
        line_height = int(getattr(font, "size", 16)) + 4
    return max(1, len(lines)) * line_height + max(0, len(lines) - 1) * _LINE_GAP


def render_panel_image(
    config: Config, theme: Theme, text: str, width: int, height: int | None = None
) -> Any:
    """Render one answer into an RGBA Pillow image using the panel's theme tokens.

    Pure Pillow, no Wayland: the test can assert the pixels of the anchored panel
    without a compositor.
    """
    from PIL import Image, ImageDraw

    font = _load_font(config)
    lines = _wrap(text, font, max(1, width - 2 * PADDING))
    needed = _text_height(lines, font) + 2 * PADDING
    height = needed if height is None or height <= 0 else height
    image = Image.new("RGBA", (max(1, width), max(1, height)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    opacity = float(config.get("delivery.panel_opacity", 0.85))
    fill = _hex_rgba(theme.color("surface"), opacity)
    outline = _hex_rgba(theme.color("border")) if config.get("delivery.panel_border") else None
    draw.rounded_rectangle(
        (0, 0, max(0, width - 1), max(0, height - 1)),
        radius=RADIUS,
        fill=fill,
        outline=outline,
    )
    foreground = _hex_rgba(theme.color("text_strong"))
    try:
        ascent, descent = font.getmetrics()
        line_height = ascent + descent
    except Exception:
        line_height = int(getattr(font, "size", 16)) + 4
    y = PADDING
    for line in lines:
        draw.text((PADDING, y), line, font=font, fill=foreground)
        y += line_height + _LINE_GAP
    return image


class LayerShellPresenter:
    """One anchored layer surface showing the coach's panel text."""

    name = "layer-shell"

    def __init__(self, config: Config, *, theme: Theme | None = None) -> None:
        self.config = config
        loaded, warning = surface_theme(
            str(config.get("app.theme", "") or ""),
            str(config.get("delivery.panel_theme", "") or ""),
        )
        self.theme = theme or loaded
        self.theme_warning = warning
        self._commands: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._ready = threading.Event()
        self._error = ""
        self._text = ""
        self._visible = False
        self._closed = False
        self._width = max(1, int(config.get("delivery.panel_width", 440)))
        self._configured = (0, 0)
        self._display: Any = None
        self._surface: Any = None
        self._layer_surface: Any = None
        self._shm: Any = None
        self._buffer: Any = None
        self._pool: Any = None
        self._thread = threading.Thread(
            target=self._run, name="coachhud-layer-shell", daemon=True
        )
        self._thread.start()
        if not self._ready.wait(4.0):
            self._error = "the layer surface did not become ready in time"
        if self._error:
            self._commands.put(("close", None))
            raise LayerShellUnavailable(self._error)

    # -- public API -------------------------------------------------------

    def show_text(self, text: str) -> None:
        """Queue one answer for the anchored surface."""
        self._commands.put(("show", str(text)))

    def hide_answer(self) -> None:
        """Unmap the surface until the next answer."""
        self._commands.put(("hide", None))

    def close(self) -> None:
        """Stop the Wayland thread and release the surface."""
        self._commands.put(("close", None))
        if self._thread.is_alive():
            self._thread.join(2.0)

    # -- geometry ---------------------------------------------------------

    def _geometry(self) -> tuple[int, int, int, int, int, int]:
        """Return anchor mask, margins (top, right, bottom, left) and width."""
        anchor = str(self.config.get("delivery.panel_anchor", "top-right"))
        vertical, horizontal = anchor.split("-", 1)
        margin = max(0, int(self.config.get("delivery.panel_safe_margin", 24)))
        offset_x = int(self.config.get("delivery.panel_offset_x", -1))
        offset_y = int(self.config.get("delivery.panel_offset_y", -1))
        top = offset_y if offset_y >= 0 else margin
        left = offset_x if offset_x >= 0 else margin
        right = offset_x if offset_x >= 0 else margin
        bottom = offset_y if offset_y >= 0 else margin
        mask = 0
        if vertical == "top":
            mask |= _ANCHORS["top"]
        else:
            mask |= _ANCHORS["bottom"]
        if horizontal == "left":
            mask |= _ANCHORS["left"]
        elif horizontal == "right":
            mask |= _ANCHORS["right"]
        else:
            if vertical == "top":
                mask &= ~_ANCHORS["top"]
                mask |= _ANCHORS["left"] | _ANCHORS["right"]
            else:
                mask &= ~_ANCHORS["bottom"]
                mask |= _ANCHORS["left"] | _ANCHORS["right"]
        return mask, top, right, bottom, left, self._width

    # -- Wayland thread ---------------------------------------------------

    def _run(self) -> None:
        try:
            self._connect_and_loop()
        except Exception as exc:
            if not self._ready.is_set():
                self._error = str(exc) or exc.__class__.__name__
        finally:
            self._ready.set()
            self._teardown()

    def _connect_and_loop(self) -> None:
        protocol = layer_shell_protocol()
        if protocol is None:
            raise LayerShellUnavailable(
                "the layer-shell protocol bindings are not importable"
            )
        from pywayland.client import Display
        from pywayland.protocol.wayland import WlCompositor, WlShm

        display = Display()
        display.connect()
        self._display = display
        registry = display.get_registry()
        globals_: dict[str, list[tuple[int, int]]] = {}

        def _on_global(_registry: Any, name: int, interface: str, version: int) -> None:
            globals_.setdefault(interface, []).append((name, version))

        registry.dispatcher["global"] = _on_global
        display.roundtrip()
        for needed in ("wl_compositor", "wl_shm", LAYER_SHELL_GLOBAL):
            if needed not in globals_:
                raise LayerShellUnavailable(f"the compositor does not advertise {needed}")
        compositor_name, compositor_version = globals_["wl_compositor"][0]
        shm_name, shm_version = globals_["wl_shm"][0]
        shell_name, shell_version = globals_[LAYER_SHELL_GLOBAL][0]
        compositor = registry.bind(compositor_name, WlCompositor, compositor_version)
        shm = registry.bind(shm_name, WlShm, shm_version)
        shell = registry.bind(shell_name, protocol.ZwlrLayerShellV1, shell_version)
        surface = compositor.create_surface()
        layer_top = _const(
            protocol.ZwlrLayerShellV1, "layer.top", "layer.TOP", "top", default=_LAYER_TOP
        )
        layer_surface = shell.get_layer_surface(
            surface, None, layer_top, "coachhud-overlay"
        )
        self._surface = surface
        self._layer_surface = layer_surface
        self._shm = shm
        mask, top, right, bottom, left, width = self._geometry()
        layer_surface.set_anchor(mask)
        layer_surface.set_margin(top, right, bottom, left)
        layer_surface.set_size(width, 0)
        if hasattr(layer_surface, "set_exclusive_zone"):
            layer_surface.set_exclusive_zone(-1)
        if hasattr(layer_surface, "set_keyboard_interaction"):
            none = _const(
                protocol.ZwlrLayerSurfaceV1,
                "keyboard_interaction.none",
                "keyboard_interaction.NONE",
                default=_KEYBOARD_NONE,
            )
            try:
                layer_surface.set_keyboard_interaction(none)
            except Exception:
                pass

        def _on_configure(_ls: Any, serial: int, width: int, height: int) -> None:
            try:
                _ls.ack_configure(serial)
            except Exception:
                pass
            self._configured = (max(1, width), max(1, height))
            if self._visible:
                self._redraw()

        def _on_closed(_ls: Any) -> None:
            self._closed = True

        layer_surface.dispatcher["configure"] = _on_configure
        layer_surface.dispatcher["closed"] = _on_closed
        surface.commit()
        self._ready.set()
        while not self._closed:
            self._pump_commands()
            try:
                display.dispatch(block=False)
            except Exception as exc:
                self._error = str(exc) or exc.__class__.__name__
                break
            command = self._peek_command(timeout=0.02)
            if command is not None:
                self._commands.put(command)
            if self._closed:
                break

    def _peek_command(self, timeout: float) -> tuple[str, Any] | None:
        if not self._commands.empty():
            return None
        time.sleep(timeout)
        return None

    def _pump_commands(self) -> None:
        while True:
            try:
                command, payload = self._commands.get_nowait()
            except queue.Empty:
                return
            if command == "show":
                self._show(payload)
            elif command == "hide":
                self._hide()
            elif command == "close":
                self._closed = True
                return

    def _show(self, text: str) -> None:
        self._text = text
        self._visible = True
        if self._layer_surface is None or self._surface is None:
            return
        mask, top, right, bottom, left, width = self._geometry()
        self._layer_surface.set_anchor(mask)
        self._layer_surface.set_margin(top, right, bottom, left)
        self._layer_surface.set_size(width, 0)
        self._surface.commit()

    def _hide(self) -> None:
        self._visible = False
        if self._surface is not None:
            try:
                self._surface.attach(None, 0, 0)
                self._surface.commit()
            except Exception:
                pass

    def _redraw(self) -> None:
        if not self._visible or self._surface is None or self._shm is None:
            return
        width, height = self._configured
        if width <= 1 or height <= 1:
            width = self._width
            height = 1
        image = render_panel_image(self.config, self.theme, self._text, width, height)
        data = image.tobytes("raw", "BGRA")
        stride = width * 4
        size = stride * height
        fd = os.memfd_create("coachhud-overlay")
        try:
            os.ftruncate(fd, size)
            with mmap.mmap(fd, size) as memory:
                memory.write(data)
            pool = self._shm.create_pool(fd, size)
        finally:
            os.close(fd)
        buffer = pool.create_buffer(0, width, height, stride, 0)
        if self._buffer is not None:
            try:
                self._buffer.destroy()
            except Exception:
                pass
        if self._pool is not None:
            try:
                self._pool.destroy()
            except Exception:
                pass
        self._pool = pool
        self._buffer = buffer
        self._surface.attach(buffer, 0, 0)
        self._surface.damage(0, 0, width, height)
        self._surface.commit()

    def _teardown(self) -> None:
        for obj, method in (
            (self._buffer, "destroy"),
            (self._pool, "destroy"),
            (self._layer_surface, "destroy"),
            (self._surface, "destroy"),
            (self._display, "disconnect"),
        ):
            if obj is None:
                continue
            try:
                getattr(obj, method)()
            except Exception:
                pass
        self._buffer = None
        self._pool = None
        self._layer_surface = None
        self._surface = None
        self._display = None


__all__ = [
    "LayerShellPresenter",
    "LayerShellUnavailable",
    "PADDING",
    "RADIUS",
    "render_panel_image",
]
