"""What an ask reads besides the screenshot: context files, clipboard, history.

None of it is trusted: every source is flattened and wrapped by
:func:`coachhud.security.fence`, so the model sees data inside an explicit block.
The clipboard is read only when the user asks for it in that request — there is no
background monitor — and only text the user copied themselves.
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Protocol

from coachhud.config import Config, config_dir
from coachhud.delivery.history import HistoryStore
from coachhud.security import spawn
from coachhud.security.untrusted import clean_source, fence

COMMAND_TIMEOUT_S = 5
HISTORY_QUESTION_CHARS = 400
HISTORY_ANSWER_CHARS = 600


class ClipboardReadError(RuntimeError):
    """The clipboard cannot be read; the message says what to check."""


class ClipboardReader(Protocol):
    """Anything that can return the text currently on the clipboard."""

    name: str

    def read(self) -> str: ...


class NullClipboardReader:
    """No clipboard backend: fail with the reason collected at creation time."""

    name = "none"

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def read(self) -> str:
        """Raise with the reason instead of pretending the clipboard was empty."""
        raise ClipboardReadError(self.reason)


class CommandClipboardReader:
    """Read the clipboard through a small desktop helper that writes to stdout."""

    def __init__(self, command: Sequence[str], name: str | None = None) -> None:
        self.command = tuple(command)
        self.name = name or self.command[0]

    def read(self) -> str:
        """Return the clipboard text, or explain why the helper failed."""
        try:
            completed = spawn.run(self.command, timeout=COMMAND_TIMEOUT_S)
        except spawn.HELPER_ERRORS as exc:
            raise ClipboardReadError(f"{self.name}: cannot read the clipboard: {exc}") from exc
        if not completed.ok:
            detail = completed.err() or "no output"
            raise ClipboardReadError(f"{self.name}: clipboard read failed: {detail}")
        return completed.out()


class WindowsClipboardReader:
    """Read CF_UNICODETEXT through the documented Win32 clipboard API."""

    name = "win32"

    def read(self) -> str:
        """Return the clipboard text, or an empty string when there is none."""
        import ctypes

        try:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
        except AttributeError as exc:  # pragma: no cover - only reachable off Windows
            raise ClipboardReadError("the Win32 clipboard is only available on Windows") from exc

        user32.GetClipboardData.restype = ctypes.c_void_p
        user32.GetClipboardData.argtypes = [ctypes.c_uint]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

        if not user32.OpenClipboard(None):
            raise ClipboardReadError(
                "another application is holding the clipboard; try again in a moment"
            )
        try:
            handle = user32.GetClipboardData(13)  # CF_UNICODETEXT
            if not handle:
                return ""
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise ClipboardReadError("the clipboard text cannot be locked")
            try:
                return ctypes.wstring_at(pointer)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()


def command_candidates() -> list[tuple[tuple[str, ...], str]]:
    """Return the clipboard readers for this platform, in preference order."""
    if sys.platform == "win32":
        return []
    if sys.platform == "darwin":
        return [(("pbpaste",), "pbpaste")]
    return [
        (("wl-paste", "--no-newline"), "wl-paste"),
        (("xclip", "-selection", "clipboard", "-o"), "xclip"),
        (("xsel", "--clipboard", "--output"), "xsel"),
    ]


def create_clipboard_reader(prefer: str = "auto") -> ClipboardReader:
    """Return a working clipboard reader, or one that explains why it cannot work."""
    if sys.platform == "win32":
        return WindowsClipboardReader()
    for command, name in command_candidates():
        if prefer not in {"auto", name}:
            continue
        if shutil.which(command[0]):
            return CommandClipboardReader(command, name)
    return NullClipboardReader("no clipboard helper found: install wl-clipboard, xclip or xsel")


def resolve_context_path(config: Config, raw: str) -> Path:
    """Resolve a configured context file: absolute, or relative to the config folder."""
    path = Path(raw).expanduser()
    return path if path.is_absolute() else config_dir() / path


def context_blocks(config: Config) -> tuple[list[str], list[str]]:
    """Fence every configured context file; return the blocks and any notes."""
    entries = config.get("pipeline.context_files") or []
    if not isinstance(entries, list):
        return [], ["pipeline.context_files must be a list of paths"]
    remaining = int(config.get("pipeline.context_char_cap", 8000))
    blocks: list[str] = []
    notes: list[str] = []
    for raw in entries:
        if remaining <= 0:
            notes.append(f"context cap reached before {raw}")
            break
        path = resolve_context_path(config, str(raw))
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            notes.append(f"context file {raw} is unavailable: {exc}")
            continue
        block = fence(f"file:{clean_source(path.name)}", text, cap=remaining)
        if block:
            blocks.append(block)
            remaining -= min(len(text), remaining)
    return blocks, notes


def clipboard_block(config: Config, reader: ClipboardReader | None = None) -> tuple[str, str]:
    """Return the fenced clipboard text and a note describing what was read."""
    chosen = reader or create_clipboard_reader()
    text = chosen.read()
    if not text.strip():
        return "", f"clipboard: empty ({chosen.name})"
    block = fence(
        f"clipboard:{chosen.name}", text, cap=int(config.get("pipeline.clipboard_char_cap", 4000))
    )
    return block, f"clipboard: {len(text)} characters from {chosen.name}"


def history_block(
    config: Config,
    store: HistoryStore | None = None,
    *,
    skip_questions: Iterable[str] = (),
) -> str:
    """Fence the last few question/answer pairs, oldest first.

    ``skip_questions`` drops the question line of a turn whose question is a
    coaching tick: the loop asks the same long question every interval, so only the
    advice it produced is worth sending back to the model. The player's own
    questions are never dropped.
    """
    turns = int(config.get("pipeline.history_turns", 4))
    if turns <= 0:
        return ""
    chosen = store or HistoryStore(max_entries=int(config.get("delivery.history_max_entries", 500)))
    records = list(reversed(chosen.entries(limit=turns)))
    skipped = {text.strip() for text in skip_questions if text.strip()}
    lines: list[str] = []
    for record in records:
        question = str(record.get("question", "")).strip()
        answer = str(record.get("answer", "")).strip()
        if question and question not in skipped:
            lines.append(f"Q: {question[:HISTORY_QUESTION_CHARS]}")
        if answer:
            lines.append(f"A: {answer[:HISTORY_ANSWER_CHARS]}")
    if not lines:
        return ""
    return fence("history", "\n".join(lines))


def build_context(
    config: Config,
    *,
    question: str,
    include_clipboard: bool | None = None,
    clipboard: ClipboardReader | None = None,
    history: HistoryStore | None = None,
    skip_history_questions: Iterable[str] = (),
) -> tuple[dict[str, str], tuple[str, ...]]:
    """Return the prompt context values and the notes collected while reading them."""
    notes: list[str] = []
    blocks, file_notes = context_blocks(config)
    notes.extend(file_notes)
    if include_clipboard is None:
        include_clipboard = bool(config.get("pipeline.include_clipboard"))
    if include_clipboard:
        block, note = clipboard_block(config, clipboard)
        notes.append(note)
        if block:
            blocks.append(block)
    values = {
        "question": question,
        "context": "\n\n".join(blocks),
        "history": history_block(config, history, skip_questions=skip_history_questions),
    }
    return values, tuple(notes)


def notes_text(notes: Iterable[str]) -> str:
    """Join notes for a log line, keeping them one-line each."""
    return "; ".join(note.replace("\n", " ") for note in notes if note)


__all__ = [
    "ClipboardReadError",
    "ClipboardReader",
    "CommandClipboardReader",
    "NullClipboardReader",
    "WindowsClipboardReader",
    "build_context",
    "clipboard_block",
    "command_candidates",
    "context_blocks",
    "create_clipboard_reader",
    "history_block",
    "notes_text",
    "resolve_context_path",
]
