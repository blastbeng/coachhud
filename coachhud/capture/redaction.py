"""Mask parts of a frame before anything else can see them.

A chat overlay, a webcam corner, a name tag or a second account is not the game, and it
must not reach the model. A redaction region is a rectangle of the attached window that
is painted over on the frame the moment it is captured, so the live preview, the change
detector, the coaching tick and the request all see the masked pixels and the original
never leaves the grabber.

Regions are fractions of the frame, not pixels: ``left,top,width,height`` each between 0
and 1. The same mask therefore survives a window resize, a DPI change and the downscale
the grabbers apply, which is why it is stored this way and not as a pixel rectangle.

Nothing is written to disk: the mask is drawn on an in-memory copy of the frame.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw

from coachhud.capture.base import Frame

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Iterable, Sequence

    from coachhud.capture.base import Grabber

_LOGGER = logging.getLogger(__name__)

#: The colour a masked region is filled with. Opaque black: no pixel of the original shows
#: through, and it is trivially distinguishable from the game in a preview.
MASK_COLOUR = (0, 0, 0)


@dataclass(frozen=True)
class Mask:
    """One rectangle of the frame, as fractions of its width and height."""

    left: float
    top: float
    width: float
    height: float

    def box(self, width: int, height: int) -> tuple[int, int, int, int]:
        """Return the integer ``(x0, y0, x1, y1)`` rectangle for a ``width`` x ``height`` frame.

        The result is clamped to the frame, so a mask that extends past the edge (a window
        resized after the mask was drawn) still paints something instead of raising.
        """
        x0 = round(self.left * width)
        y0 = round(self.top * height)
        x1 = round((self.left + self.width) * width)
        y1 = round((self.top + self.height) * height)
        x0 = max(0, min(width, x0))
        y0 = max(0, min(height, y0))
        x1 = max(x0, min(width, x1))
        y1 = max(y0, min(height, y1))
        return x0, y0, x1, y1

    def describe(self) -> str:
        """Return the canonical ``left,top,width,height`` form used in the configuration."""
        return f"{self.left:.3f},{self.top:.3f},{self.width:.3f},{self.height:.3f}"


def parse_mask(text: object) -> Mask | None:
    """Return one mask from its ``left,top,width,height`` form, or None when it is invalid.

    Fractions only, because a pixel rectangle drifts with the window size: ``0.72,0,0.28,0.2``
    is the top-right corner at any resolution. A malformed entry is dropped rather than
    guessed, and :func:`parse_masks` reports how many were dropped.
    """
    parts = [piece.strip() for piece in str(text or "").split(",")]
    if len(parts) != 4:
        return None
    try:
        values = [float(piece) for piece in parts]
    except ValueError:
        return None
    if not all(0.0 <= value <= 1.0 for value in values):
        return None
    left, top, width, height = values
    if width <= 0 or height <= 0:
        return None
    if left + width > 1.0 + 1e-9 or top + height > 1.0 + 1e-9:
        return None
    return Mask(left, top, width, height)


def parse_masks(entries: Iterable[object] | None) -> tuple[Mask, ...]:
    """Return every valid mask in ``entries``; malformed entries are logged and skipped."""
    masks: list[Mask] = []
    for entry in entries or ():
        mask = parse_mask(entry)
        if mask is None:
            _LOGGER.warning("capture.redaction: ignoring invalid region %r", entry)
            continue
        masks.append(mask)
    return tuple(masks)


def apply_masks(image: Image.Image, masks: Sequence[Mask]) -> Image.Image:
    """Return ``image`` with every masked region painted over; ``image`` is not modified."""
    if not masks:
        return image
    masked = image.copy()
    draw = ImageDraw.Draw(masked)
    for mask in masks:
        box = mask.box(masked.width, masked.height)
        if box[2] > box[0] and box[3] > box[1]:
            draw.rectangle(box, fill=MASK_COLOUR)
    return masked


class RedactingGrabber:
    """Wrap a grabber so every frame it produces leaves with the configured masks applied.

    The wrapper sits between the backend and every consumer, which is the point: the
    preview, the change detector and the request all read the same masked frame, and there
    is no second path that could send the original by mistake.
    """

    def __init__(self, inner: Grabber, masks: Sequence[Mask]) -> None:
        self.inner = inner
        self.masks = tuple(masks)
        self.name = f"{getattr(inner, 'name', 'grabber')}+redaction"

    def available(self) -> bool:
        """Return the inner backend's availability."""
        return self.inner.available()

    def describe(self) -> str:
        """Return the inner description plus how many regions are masked."""
        count = len(self.masks)
        return f"{self.inner.describe()}; {count} redaction region(s) masked"

    @property
    def streaming(self) -> bool:
        """Report whether the inner backend feeds a live stream, so the preview can tell."""
        return bool(getattr(self.inner, "streaming", False))

    def grab(self) -> Frame:
        """Capture one frame from the inner backend and mask it before returning it."""
        frame = self.inner.grab()
        return Frame(apply_masks(frame.image, self.masks), frame.captured_at, self.name)

    def close(self) -> None:
        """Release whatever the inner backend holds, such as a portal stream session."""
        close = getattr(self.inner, "close", None)
        if callable(close):
            close()


__all__ = [
    "MASK_COLOUR",
    "Mask",
    "RedactingGrabber",
    "apply_masks",
    "parse_mask",
    "parse_masks",
]
