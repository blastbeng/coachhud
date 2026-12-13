"""Deterministic synthetic frames: the capture backend used by tests and CI.

The image is generated in memory from a fixed pattern, so two grabs of the same
size are pixel-identical. It never reads the screen.
"""

from __future__ import annotations

from PIL import Image, ImageDraw

from coachhud.capture.base import Frame, now

# A small, fixed palette from the application theme.
_BANDS = (
    (30, 30, 30),
    (37, 37, 38),
    (45, 45, 48),
    (0, 122, 204),
    (9, 71, 113),
    (204, 204, 204),
)


class FakeGrabber:
    """Produces a synthetic frame with the requested dimensions."""

    name = "fake"

    def __init__(self, width: int = 640, height: int = 360, quality: int = 80) -> None:
        self.width = max(2, int(width))
        self.height = max(2, int(height))
        self.quality = int(quality)

    def available(self) -> bool:
        """Always available: this backend needs nothing but Pillow."""
        return True

    def describe(self) -> str:
        """Describe the synthetic backend for the doctor output."""
        return f"fake backend, synthetic {self.width}x{self.height} frames"

    def grab(self) -> Frame:
        """Return one deterministic synthetic frame."""
        image = Image.new("RGB", (self.width, self.height), _BANDS[0])
        draw = ImageDraw.Draw(image)

        band = max(4, self.height // len(_BANDS))
        for index, colour in enumerate(_BANDS):
            top = index * band
            draw.rectangle([(0, top), (self.width, top + band - 1)], fill=colour)

        draw.rectangle([(2, 2), (self.width - 3, self.height - 3)], outline=_BANDS[3], width=2)
        return Frame(image=image, captured_at=now(), source=self.name)


__all__ = ["FakeGrabber"]
