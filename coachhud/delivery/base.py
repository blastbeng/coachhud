"""Delivery contracts: one answer, one channel result, one report.

A channel is how the model talks to the player. Every channel obeys the same
rules: it never takes focus from the attached window, it never intercepts a click
meant for the game, it shows nothing when no window is attached, and an answer is
plain text — never HTML, never a clickable link.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

SENT = "sent"
SKIPPED = "skipped"
ERROR = "error"


class DeliveryError(RuntimeError):
    """A channel cannot deliver the answer; the message says what to check."""


@dataclass(frozen=True)
class Answer:
    """One model answer, as produced by the pipeline and shown by a channel."""

    text: str
    question: str = ""
    game: str = ""
    profile: str = "default"
    provider: str = ""
    model: str = ""
    #: ``ask`` when the player typed a question, ``coach`` when the loop pushed the advice.
    #: The vocabulary lives in :data:`coachhud.pipeline.prompt.MODE_ASK` / ``MODE_COACH``; a
    #: test asserts the two agree instead of this module importing the pipeline.
    mode: str = "ask"
    #: The advisory's short id: the fingerprint the coaching loop uses for dedupe, so the
    #: prompt's ``#<id>``, the history record, the JSONL log and a correction's evidence all
    #: name the same advisory. Empty for an answer produced outside the loop.
    fingerprint: str = ""
    notes: tuple[str, ...] = ()
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable record for the history file."""
        record: dict[str, Any] = {
            "time": self.created_at,
            "profile": self.profile,
            "game": self.game,
            "mode": self.mode,
            "provider": self.provider,
            "model": self.model,
            "question": self.question,
            "answer": self.text,
        }
        if self.fingerprint:
            record["fingerprint"] = self.fingerprint
        if self.notes:
            # Tool availability, so a stored answer still says why a tool was skipped.
            record["notes"] = list(self.notes)
        return record

    @classmethod
    def from_dict(cls, record: dict[str, Any]) -> Answer:
        """Rebuild an answer from a history record."""
        raw_notes = record.get("notes") or ()
        notes = tuple(str(note) for note in raw_notes) if isinstance(raw_notes, list) else ()
        return cls(
            text=str(record.get("answer", "")),
            question=str(record.get("question", "")),
            game=str(record.get("game", "")),
            profile=str(record.get("profile", "default")),
            mode=str(record.get("mode", "ask") or "ask"),
            provider=str(record.get("provider", "")),
            model=str(record.get("model", "")),
            fingerprint=str(record.get("fingerprint", "") or ""),
            notes=notes,
            created_at=str(record.get("time", "")),
        )


@dataclass(frozen=True)
class ChannelResult:
    """What one channel did with one answer."""

    channel: str
    status: str
    detail: str = ""

    @property
    def ok(self) -> bool:
        """Return True unless the channel failed."""
        return self.status != ERROR


@dataclass(frozen=True)
class DeliveryReport:
    """The outcome of one delivery, one result per active channel."""

    results: tuple[ChannelResult, ...] = ()

    def __iter__(self):
        return iter(self.results)

    @property
    def ok(self) -> bool:
        """Return True when no channel failed."""
        return all(result.ok for result in self.results)

    def by_status(self, status: str) -> tuple[ChannelResult, ...]:
        """Return every result with the given status."""
        return tuple(result for result in self.results if result.status == status)

    def summary(self) -> str:
        """Return a one-line, printable summary for the log and the UI.

        A channel name and a status are protocol values and stay as they are; the sentence
        shown when no channel ran is interface copy, so it comes from the catalogue.
        """
        if not self.results:
            from coachhud import i18n

            return i18n.tr("answer.no_channel")
        parts = [f"{result.channel}: {result.status}" for result in self.results]
        return ", ".join(parts)


def as_report(results: Iterable[ChannelResult]) -> DeliveryReport:
    """Build a report from an iterable of results."""
    return DeliveryReport(tuple(results))


__all__ = [
    "ERROR",
    "SENT",
    "SKIPPED",
    "Answer",
    "ChannelResult",
    "DeliveryError",
    "DeliveryReport",
    "as_report",
]
