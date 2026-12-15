"""A grabber that reads one image file, for the live vision check only.

The product path never reads a picture from disk: it captures the attached window.
This backend exists so a *real* screen can be validated where no window can be
captured — a frame the player exported themselves, on a machine or a session where
the capture backend is unavailable — and so the vision check exercises the same
:class:`~coachhud.capture.base.Frame` the app sends, instead of a synthetic one.

It is read-only: the file is opened, decoded and returned. Nothing is written, no
directory is created, and the image never leaves the machine except as the request
the caller makes with it.
"""

from __future__ import annotations

import time
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from coachhud.capture.base import CaptureError, Frame

#: Formats a screenshot realistically comes in. Anything Pillow can decode is accepted;
#: the list exists so the error message names what the user probably meant.
KNOWN_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


class FileGrabber:
    """Return the same image on every grab, read from ``path``."""

    name = "file"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()

    def available(self) -> bool:
        """Return True when the file is there and readable."""
        return self.path.is_file()

    def describe(self) -> str:
        """Return a short human description of what this grabber reads."""
        return f"one image file: {self.path.name}"

    def grab(self) -> Frame:
        """Decode the file once and return it as a frame, or say exactly what failed."""
        if not self.path.is_file():
            raise CaptureError(f"{self.path} does not exist or is not a file")
        try:
            with Image.open(self.path) as opened:
                # copy() detaches the pixels from the file handle, so the frame stays
                # usable after the context manager closes it.
                image = opened.convert("RGB").copy()
        except UnidentifiedImageError as exc:
            raise CaptureError(
                f"{self.path.name} is not an image Pillow can read "
                f"(expected one of {', '.join(KNOWN_SUFFIXES)})"
            ) from exc
        except OSError as exc:
            raise CaptureError(f"{self.path} cannot be read: {exc}") from exc
        if image.width < 8 or image.height < 8:
            raise CaptureError(
                f"{self.path.name} is {image.width}x{image.height}: too small to read"
            )
        return Frame(image=image, captured_at=time.time(), source=f"file:{self.path.name}")


__all__ = ["KNOWN_SUFFIXES", "FileGrabber"]
