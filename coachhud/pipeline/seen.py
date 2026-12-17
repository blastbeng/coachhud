"""What the model read on the frame, split out of its reply.

The coaching loop has to know *what it is looking at*, not only how many pixels changed:
the visible text (HUD, quest log, subtitles, menus, numbers, item and ability names) and a
short scene label. The vision model reports what it read inside the same reply it writes
the advice in; the optional local OCR pass (:mod:`coachhud.triggers.ocr`, the ``[ocr]``
extra) can read the frame beforehand, and this reply still wins when it arrives:

    <<<SEEN scene="two words" text="what is readable on screen">>>
    <the advice>

The block is a machine-readable prefix, not part of the advice: it is stripped before the
advice is delivered, spoken, logged or remembered, and its content becomes part of the
rolling observation window, so the next tick can say "the same quest log entry is still
open" instead of describing the frame from scratch.

Parsing is deliberately tolerant. A model that forgets the block, closes it badly or writes
the label without quotes still produces advice: the block is best effort, the advice never
is. The text is data extracted from a screenshot, so it is capped here and it enters the
prompt later inside an untrusted fence like every other foreign string.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: The opening delimiter of the observation prefix. It is not an untrusted marker: the
#: content belongs to the model's own reply, and it is fenced again when it comes back.
SEEN_OPEN = "<<<SEEN"

#: How much of each field is kept. A HUD label is short; a full quest log paragraph is not,
#: and the window is bounded by size on purpose (one request carries a handful of them).
SCENE_CHARS = 60
TEXT_CHARS = 400

#: Attributes the block carries, in the order they are written in the prompt.
ATTRIBUTES: tuple[str, ...] = ("scene", "text")

_BLOCK = re.compile(
    r"<<<SEEN\b(?P<body>[^\n]*?)(?:>>>|$)",
    re.IGNORECASE | re.MULTILINE,
)
_ATTRIBUTE = re.compile(
    r"""(?P<key>[A-Za-z_]+)\s*=\s*(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<bare>[^\s>]*))""",
)


@dataclass(frozen=True)
class Seen:
    """What one frame showed, in the model's own words, bounded and printable.

    ``scene`` is a two-to-five word label ("quest log open", "boss arena", "menu"), ``text``
    is what could actually be read on the screen. Empty fields are honest: a frame with no
    readable text is normal, and the loop says nothing rather than inventing a label.
    """

    scene: str = ""
    text: str = ""

    @property
    def empty(self) -> bool:
        """Return True when the model reported nothing usable about this frame."""
        return not self.scene and not self.text

    def line(self) -> str:
        """Return the one-line form the continuity window and the log store."""
        parts = []
        if self.scene:
            parts.append(f"scene: {self.scene}")
        if self.text:
            parts.append(f"text: {self.text}")
        return " · ".join(parts)


def _clean(value: str, limit: int) -> str:
    """Collapse whitespace and cap one field, so a reply cannot grow the window."""
    collapsed = " ".join(str(value or "").split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: max(0, limit - 1)].rstrip() + "…"


def parse_seen(body: str) -> Seen:
    """Read the attributes of one ``<<<SEEN ...`` block, tolerating a sloppy reply."""
    values: dict[str, str] = {}
    for match in _ATTRIBUTE.finditer(body):
        key = match.group("key").lower()
        if key not in ATTRIBUTES or key in values:
            continue
        raw = match.group("double")
        if raw is None:
            raw = match.group("single")
        if raw is None:
            raw = match.group("bare")
        values[key] = raw or ""
    return Seen(
        scene=_clean(values.get("scene", ""), SCENE_CHARS),
        text=_clean(values.get("text", ""), TEXT_CHARS),
    )


def split_seen(reply: str) -> tuple[str, Seen]:
    """Return the advice without its observation prefix, and what the prefix said.

    The prefix is removed wherever it appears (a model sometimes puts it after the first
    line), together with the blank line it usually leaves behind, so the delivered text is
    exactly the advice the player reads.
    """
    text = str(reply or "")
    if SEEN_OPEN.lower() not in text.lower():
        return text.strip(), Seen()
    bodies: list[str] = []
    pieces: list[str] = []
    cursor = 0
    for match in _BLOCK.finditer(text):
        start, end = match.span()
        # A block sitting alone on its line takes the line with it, so removing it does not
        # leave the blank line behind where the model put it.
        line_start = text.rfind("\n", 0, start) + 1
        if not text[line_start:start].strip():
            start = line_start
            if text[end : end + 1] == "\n":
                end += 1
        pieces.append(text[cursor:start])
        bodies.append(match.group("body") or "")
        cursor = end
    pieces.append(text[cursor:])
    advice = "".join(pieces)
    # Inline removals can still leave two separators in a row; collapse the runs so a
    # two-paragraph advice does not turn into a four-paragraph one.
    advice = re.sub(r"\n{3,}", "\n\n", advice).strip()
    # The first block describes the frame; a model that writes two is not worth guessing about.
    return advice, (parse_seen(bodies[0]) if bodies else Seen())


def prompt_rule() -> str:
    """Return the instruction the default prompt carries for the observation prefix."""
    return f'{SEEN_OPEN} scene="two to five words" text="what you can read on screen">>>'


__all__ = [
    "ATTRIBUTES",
    "SCENE_CHARS",
    "SEEN_OPEN",
    "TEXT_CHARS",
    "Seen",
    "parse_seen",
    "prompt_rule",
    "split_seen",
]
