"""A grabber that plays a directory of recorded frames through the real loop.

The product never reads a picture from disk: it captures the window the player attached.
This backend is the harness, and only the harness: it replays a recorded frame sequence —
a gameplay video extracted with ``ffmpeg``, a screen recording of a real session, or a
folder of stills — so the coaching loop can be judged on real footage with no display, no
portal, no window and no game running.

It is deterministic on purpose: frames come back in playback order (natural sort, so
``frame2.png`` precedes ``frame10.png``), the timestamp of frame *n* is ``n / fps`` rather
than the wall clock, and nothing is written. That is what lets a replay be compared with
the previous run of the same recording after a change to the prompt, the capture path or
the provider.
"""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from coachhud.capture.base import CaptureError, Frame
from coachhud.capture.grabbers import DEFAULT_MAX_WIDTH

#: What a recorded frame realistically is. Anything Pillow can decode is accepted; the list
#: exists so the error names what the user probably meant.
FRAME_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

#: A corpus entry keeps its frames in a ``frames/`` subfolder (see the replay corpus rules),
#: so both ``.../slug`` and ``.../slug/frames`` are accepted as a recording.
FRAMES_FOLDER = "frames"

_NUMBER = re.compile(r"(\d+)")


class ReplayError(CaptureError):
    """The recording cannot be played: a missing folder, no frames, a broken image."""


class ReplayExhausted(ReplayError):
    """Every recorded frame has been played."""


def _natural_key(name: str) -> tuple[object, ...]:
    """Sort ``frame2`` before ``frame10`` instead of after it."""
    return tuple(int(part) if part.isdigit() else part.lower() for part in _NUMBER.split(name))


def frames_directory(directory: str | Path) -> Path:
    """Return the folder holding the frames, accepting a corpus entry as well.

    A corpus entry is ``replay-corpus/<genre>/<slug>/`` with the images in ``frames/``.
    Passing either the entry or its ``frames`` folder therefore means the same recording.
    """
    path = Path(directory).expanduser()
    nested = path / FRAMES_FOLDER
    return nested if nested.is_dir() else path


def frame_paths(directory: str | Path) -> tuple[Path, ...]:
    """Return every recorded frame, in playback order, and fail loudly when there is none."""
    path = frames_directory(directory)
    if not path.is_dir():
        raise ReplayError(f"{path} is not a folder: point --frames at a recording")
    found = sorted(
        (
            item
            for item in path.iterdir()
            if item.is_file() and item.suffix.lower() in FRAME_SUFFIXES
        ),
        key=lambda item: _natural_key(item.name),
    )
    return tuple(found)


class ReplayGrabber:
    """Return the frames of one recording, one per grab, then report the end.

    ``max_width`` mirrors ``capture.max_width``: the loop must see the same downscaled
    image it sees in production, so what the model is asked about here is what it is asked
    about during play. ``loop`` is off in the harness: a replay that silently restarts would
    make a run unbounded and its advice log unreadable.
    """

    name = "replay"

    def __init__(
        self,
        directory: str | Path,
        *,
        fps: float = 1.0,
        max_width: int = DEFAULT_MAX_WIDTH,
        loop: bool = False,
    ) -> None:
        self.directory = frames_directory(directory)
        self.fps = float(fps) if fps and float(fps) > 0 else 1.0
        self.max_width = max(0, int(max_width or 0))
        self.loop = loop
        self._paths = frame_paths(self.directory)
        self._index = 0

    @property
    def frames(self) -> tuple[Path, ...]:
        """Return the recording, in playback order."""
        return self._paths

    @property
    def position(self) -> int:
        """Return how many frames have been handed out."""
        return self._index

    @property
    def exhausted(self) -> bool:
        """Return True when nothing is left to play."""
        return not self._paths or (not self.loop and self._index >= len(self._paths))

    @property
    def duration_s(self) -> float:
        """Return how long the recording lasts at this speed."""
        return len(self._paths) / self.fps if self._paths else 0.0

    def available(self) -> bool:
        """Return True when the recording has at least one frame."""
        return bool(self._paths)

    def describe(self) -> str:
        """Return a short human description for the doctor, the CLI and the report."""
        count = len(self._paths)
        return f"{count} recorded frame(s) from {self.directory} at {self.fps:g} fps"

    def reset(self) -> None:
        """Rewind to the first frame."""
        self._index = 0

    def seek(self, index: int) -> None:
        """Play from frame ``index``, so the loop follows the clock and not the asks.

        The coaching loop asks every few seconds while the recording advances every frame in
        between: without seeking, the model would be handed the first frames of the clip one
        ask after the other and never see the middle of it.
        """
        self._index = max(0, min(int(index), len(self._paths)))

    def peek(self) -> Frame:
        """Return the frame at the current position without consuming it.

        The coaching policy observes the frame and hands the very same image to the ask, so
        one tick captures once and the model sees what the change detector judged.
        """
        if not self._paths:
            raise ReplayError(
                f"{self.directory} holds no frames (looked for {', '.join(FRAME_SUFFIXES)})"
            )
        if self._index >= len(self._paths):
            raise ReplayExhausted(f"the recording ended after {len(self._paths)} frame(s)")
        return self._frame_at(self._index)

    def grab(self) -> Frame:
        """Return the next frame of the recording, or say that it ended."""
        if not self._paths:
            raise ReplayError(
                f"{self.directory} holds no frames (looked for {', '.join(FRAME_SUFFIXES)})"
            )
        if self._index >= len(self._paths):
            if not self.loop:
                raise ReplayExhausted(f"the recording ended after {len(self._paths)} frame(s)")
            self._index = 0
        index = self._index
        self._index += 1
        return self._frame_at(index)

    def _frame_at(self, index: int) -> Frame:
        """Load one recorded frame and downscale it exactly like the live path."""
        path = self._paths[index]
        try:
            with Image.open(path) as opened:
                image = opened.convert("RGB").copy()
        except UnidentifiedImageError as exc:
            raise ReplayError(f"{path.name} is not an image Pillow can read") from exc
        except OSError as exc:
            raise ReplayError(f"{path} cannot be read: {exc}") from exc
        if self.max_width and image.width > self.max_width:
            height = max(1, round(image.height * self.max_width / image.width))
            image = image.resize((self.max_width, height), Image.Resampling.LANCZOS)
        return Frame(
            image=image,
            # Frame time, not wall time: two runs of one recording must agree exactly.
            captured_at=index / self.fps,
            source=f"replay:{path.name}",
        )


__all__ = [
    "FRAMES_FOLDER",
    "FRAME_SUFFIXES",
    "ReplayError",
    "ReplayExhausted",
    "ReplayGrabber",
    "frame_paths",
    "frames_directory",
]
