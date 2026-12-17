"""Optional local OCR pass: reading the frame's text without a remote model.

The observe step of the coaching contract asks for the visible text of the frame and a
scene label. The vision model already reports both in its ``SEEN`` line, and that
reading still wins when it arrives; this module adds a local pass that runs before the
request, so ``{{observation}}`` carries the readable text of the current frame even
before the model answers and even when the model reports nothing.

It is optional by construction: the ``[ocr]`` extra brings ``pytesseract`` and the
``tesseract`` binary comes from the operating system. When either is missing the state
is ``needs setup`` — reported by ``--doctor`` — and the loop keeps working with the
model-side reading alone. Nothing leaves the machine: the frame is handed to the local
binary only, and never written to disk.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from importlib.util import find_spec

from PIL import Image

#: The optional extra that makes the local pass possible, named once so the message and
#: the docs cannot drift apart.
OCR_EXTRA = "ocr"
OCR_PACKAGE = "pytesseract"
OCR_BINARY = "tesseract"

#: Same caps as the model's own ``SEEN`` line: a HUD label is short, a quest log is not.
TEXT_CHARS = 400
SCENE_CHARS = 60

#: Keyword rules for the scene label. They are deliberately simple and deterministic:
#: the model may disagree in its reply, and the label is only a hint in the observation.
_SCENE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pause menu", re.compile(r"\bpaused\b|\bresume\b|\bpause menu\b", re.IGNORECASE)),
    (
        "settings menu",
        re.compile(
            r"\bsettings\b.*\b(apply|controls|audio|video)\b|\boptions menu\b", re.IGNORECASE
        ),
    ),
    ("quest log", re.compile(r"\bquests?\b|\bobjectives?\b", re.IGNORECASE)),
    ("inventory", re.compile(r"\binventory\b|\bweight\b", re.IGNORECASE)),
    ("tutorial", re.compile(r"\btutorial\b|\bpress .+ to\b", re.IGNORECASE)),
    ("level up", re.compile(r"\blevel up\b|\bskill points?\b", re.IGNORECASE)),
    ("dialogue", re.compile(r"\bdialogue\b", re.IGNORECASE)),
    ("map", re.compile(r"\bmap\b|\bwaypoint\b", re.IGNORECASE)),
    ("main menu", re.compile(r"\bmain menu\b|\bnew game\b|\bstart game\b", re.IGNORECASE)),
)


class OcrUnavailable(RuntimeError):
    """The optional OCR engine is missing or failed; the loop keeps working without it."""


@dataclass(frozen=True)
class Reading:
    """What the local pass read on one frame, bounded like the model's ``SEEN`` line."""

    text: str = ""
    scene: str = ""

    @property
    def empty(self) -> bool:
        """Return True when the pass read neither text nor a scene label."""
        return not self.text and not self.scene

    def line(self) -> str:
        """Return the one-line form the observation window and the log store."""
        parts = []
        if self.scene:
            parts.append(f"scene: {self.scene}")
        if self.text:
            parts.append(f"text: {self.text}")
        return " · ".join(parts)


def engine_state() -> tuple[bool, str]:
    """Return whether the local OCR engine can run here, and the honest reason.

    Both halves are required: the Python binding and the ``tesseract`` binary. A
    half-installed extra cannot read anything, so it is reported as ``needs setup``
    instead of failing on the first tick.
    """
    try:
        present = find_spec(OCR_PACKAGE) is not None
    except (ImportError, ValueError):
        present = False
    if not present:
        return (
            False,
            f"needs setup: the [{OCR_EXTRA}] extra ({OCR_PACKAGE}) is not installed; "
            f'install it with pip install -e ".[{OCR_EXTRA}]"',
        )
    if shutil.which(OCR_BINARY) is None:
        return (
            False,
            f"needs setup: the {OCR_BINARY} binary is not on PATH; install it with your "
            "distribution package manager",
        )
    return True, f"{OCR_PACKAGE} with the {OCR_BINARY} binary on PATH"


def classify_scene(text: str) -> str:
    """Return a short scene label for the readable text, or an empty string.

    The rules are a hint, not a classifier the product depends on: the vision model can
    still disagree in its reply and that reading replaces the local one.
    """
    collapsed = " ".join(str(text or "").split())
    if not collapsed:
        return ""
    for label, pattern in _SCENE_RULES:
        if pattern.search(collapsed):
            return label[:SCENE_CHARS]
    return ""


def reading_from_text(raw: str) -> Reading:
    """Collapse, cap and label one raw OCR result."""
    collapsed = " ".join(str(raw or "").split())
    if not collapsed:
        return Reading()
    return Reading(text=collapsed[:TEXT_CHARS], scene=classify_scene(collapsed))


class TesseractReader:
    """Read one frame through ``pytesseract`` and the local ``tesseract`` binary."""

    name = "tesseract"

    def __init__(self, languages: str = "eng") -> None:
        self.languages = " ".join(str(languages or "eng").split()) or "eng"

    def read(self, image: Image.Image) -> Reading:
        """Return what is readable on the frame, or raise :class:`OcrUnavailable`."""
        try:
            import pytesseract
        except ImportError as exc:
            raise OcrUnavailable(
                f"needs setup: the [{OCR_EXTRA}] extra ({OCR_PACKAGE}) is not installed"
            ) from exc
        try:
            raw = pytesseract.image_to_string(image, lang=self.languages)
        except Exception as exc:  # missing binary, bad language pack, unreadable frame
            raise OcrUnavailable(f"{OCR_BINARY} failed: {exc}") from exc
        return reading_from_text(str(raw or ""))


def build_reader(enabled: bool = True, languages: str = "eng") -> TesseractReader | None:
    """Return the local reader when it is enabled and usable, else ``None``."""
    if not enabled:
        return None
    usable, _reason = engine_state()
    if not usable:
        return None
    return TesseractReader(languages)


__all__ = [
    "OCR_BINARY",
    "OCR_EXTRA",
    "OCR_PACKAGE",
    "SCENE_CHARS",
    "TEXT_CHARS",
    "OcrUnavailable",
    "Reading",
    "TesseractReader",
    "build_reader",
    "classify_scene",
    "engine_state",
    "reading_from_text",
]
