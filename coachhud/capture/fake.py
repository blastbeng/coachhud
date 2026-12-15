"""Deterministic synthetic frames: the capture backend used by tests and CI.

The image is generated in memory from a fixed pattern plus a marker that moves one step per
grab, so the coaching loop has a real change signal to detect — a backend that returned the
same pixels forever would make every synthetic run look like a paused screen and would hide
exactly the behaviour the policy has to prove. It never reads the screen.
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

    def __init__(
        self,
        width: int = 640,
        height: int = 360,
        quality: int = 80,
        *,
        animate: bool = False,
    ) -> None:
        self.width = max(2, int(width))
        self.height = max(2, int(height))
        self.quality = int(quality)
        # Static by default, so two grabs are pixel-identical (the determinism the self-test
        # asserts). ``animate=True`` moves the marker one step per grab, which is what the
        # coaching loop needs to see a change.
        self.animate = bool(animate)
        self._frame = 0

    def available(self) -> bool:
        """Always available: this backend needs nothing but Pillow."""
        return True

    def describe(self) -> str:
        """Describe the synthetic backend for the doctor output."""
        return f"fake backend, synthetic {self.width}x{self.height} frames"

    def grab(self) -> Frame:
        """Return one deterministic synthetic frame, with a marker that moves per grab."""
        image = Image.new("RGB", (self.width, self.height), _BANDS[0])
        draw = ImageDraw.Draw(image)

        band = max(4, self.height // len(_BANDS))
        for index, colour in enumerate(_BANDS):
            top = index * band
            draw.rectangle([(0, top), (self.width, top + band - 1)], fill=colour)

        draw.rectangle([(2, 2), (self.width - 3, self.height - 3)], outline=_BANDS[3], width=2)
        # A marker the size of a HUD element, moving one step per grab: the change signal is
        # real, deterministic, and large enough to clear the shipped threshold.
        side = max(4, min(self.width, self.height) // 8)
        step = max(1, side)
        span = max(1, self.width - side - 4)
        position = self._frame if self.animate else 1
        left = 2 + (position * step) % span
        top = max(2, self.height // 2 - side // 2)
        draw.rectangle([(left, top), (left + side - 1, top + side - 1)], fill=_BANDS[5])
        self._frame += 1
        return Frame(image=image, captured_at=now(), source=self.name)

    def peek(self) -> Frame:
        """Return the next synthetic frame; the synthetic timeline has no position to keep."""
        return self.grab()


__all__ = ["FakeGrabber"]
