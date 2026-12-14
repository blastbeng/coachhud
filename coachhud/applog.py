"""The application log: one ring buffer in memory, one file on disk, no console.

A desktop app has nowhere to print: a packaged build with a console window leaves a
black rectangle behind the game for the whole session, and a windowed build prints into
nothing at all. So every line the app produces goes here instead — into a bounded ring
buffer the log viewer reads, and into a rotating file under the user data directory.

The module is deliberately small and stdlib-only: it configures the ``coachhud`` logger
once, never adds a stream handler unless ``COACHHUD_LOG_STDERR`` asks for one (the CLI
gates and the developers want that, the GUI does not), and redacts every line before it
is stored, so a key or a private address can never reach the file.

    from coachhud import applog
    applog.install()
    applog.logger(__name__).info("the window is attached")

``recent()`` is what the log panel renders: oldest first, already formatted, already
redacted. It is a copy, so a reader can never hold the buffer's lock.
"""

from __future__ import annotations

import collections
import contextlib
import logging
import logging.handlers
import os
import sys
import threading
import time
from pathlib import Path

from coachhud.config.paths import logs_dir
from coachhud.security.redaction import redact

#: How many lines the in-memory ring keeps. Enough for a session, small enough to poll.
CAPACITY = 400
#: The logger every module writes through; a child name like ``coachhud.ui`` nests under it.
ROOT_NAME = "coachhud"
#: Ask for console output explicitly; nothing else ever writes to a terminal.
STDERR_ENV = "COACHHUD_LOG_STDERR"
FILE_NAME = "coachhud.log"
FILE_BYTES = 1_000_000
FILE_BACKUPS = 2
LEVELS: tuple[str, ...] = ("DEBUG", "INFO", "WARNING", "ERROR")
#: The level order used by the viewer's filter, so "WARNING and worse" is one comparison.
LEVEL_ORDER: dict[str, int] = {name: index for index, name in enumerate(LEVELS)}
DEFAULT_LEVEL = "INFO"


class LogRecord:
    """One stored line: when it happened, how bad it is, and the text."""

    __slots__ = ("created", "level", "text")

    def __init__(self, created: float, level: str, text: str) -> None:
        self.created = created
        self.level = level
        self.text = text

    def line(self) -> str:
        """Return the formatted line the viewer shows."""
        return (
            f"{time.strftime('%H:%M:%S', time.localtime(self.created))} {self.level:<7} {self.text}"
        )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"LogRecord({self.level!r}, {self.text!r})"


class RingHandler(logging.Handler):
    """A logging handler that keeps the last ``capacity`` lines in memory."""

    def __init__(self, capacity: int = CAPACITY, level: int = logging.INFO) -> None:
        super().__init__(level)
        self.records: collections.deque[LogRecord] = collections.deque(maxlen=capacity)
        self._lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = redact(record.getMessage())
        except Exception:  # a broken format string must not break logging
            return
        line = LogRecord(record.created, record.levelname, message)
        with self._lock:
            self.records.append(line)

    def snapshot(self) -> list[LogRecord]:
        """Return a copy of the buffer, oldest first."""
        with self._lock:
            return list(self.records)

    def clear(self) -> None:
        with self._lock:
            self.records.clear()


#: The one buffer the window reads, module-wide so every caller shares it.
RING = RingHandler()
_INSTALLED = False
_INSTALL_LOCK = threading.Lock()


def log_file() -> Path:
    """Return the file the app appends to."""
    return logs_dir() / FILE_NAME


def install(level: str = DEFAULT_LEVEL) -> Path | None:
    """Configure the ``coachhud`` logger once and return the log file, when writable.

    Idempotent: a second call after the first is a no-op, so the GUI, the CLI and a test
    can all ask for it without stacking handlers. A data directory that cannot be
    written is not fatal — the in-memory ring still works and the reason is logged.
    """
    global _INSTALLED
    with _INSTALL_LOCK:
        logger_ = logging.getLogger(ROOT_NAME)
        logger_.setLevel(getattr(logging, level.upper(), logging.INFO))
        # The app owns its output: nothing propagates to a root logger that a host
        # process may have configured, so no third party decides where lines go.
        logger_.propagate = False
        if _INSTALLED:
            RING.setLevel(logger_.level)
            return log_file() if log_file().exists() else None
        _INSTALLED = True
        RING.setLevel(logger_.level)
        logger_.addHandler(RING)
        if os.environ.get(STDERR_ENV):
            stream = logging.StreamHandler(sys.stderr)
            stream.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
            logger_.addHandler(stream)
        path: Path | None = None
        try:
            path = log_file()
            path.parent.mkdir(parents=True, exist_ok=True)
            handler = logging.handlers.RotatingFileHandler(
                path,
                maxBytes=FILE_BYTES,
                backupCount=FILE_BACKUPS,
                encoding="utf-8",
            )
            handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
            )
            handler.addFilter(_RedactFilter())
            logger_.addHandler(handler)
        except OSError as exc:  # a read-only data directory is a state, not a crash
            logger_.warning("the log file is unavailable (%s); keeping lines in memory", exc)
            path = None
        return path


class _RedactFilter(logging.Filter):
    """Redact a record before the file handler formats it."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:  # pragma: no cover - defensive, a getMessage failure is logged raw
            return True
        return True


def logger(name: str = "") -> logging.Logger:
    """Return a child of the app logger; ``__name__`` is the expected argument."""
    if not name or name == ROOT_NAME:
        return logging.getLogger(ROOT_NAME)
    if name.startswith(f"{ROOT_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{ROOT_NAME}.{name}")


def recent(limit: int = CAPACITY, minimum: str = "DEBUG") -> list[str]:
    """Return up to ``limit`` formatted lines, oldest first, at or above ``minimum``."""
    threshold = LEVEL_ORDER.get(minimum.upper(), 0)
    lines = [item.line() for item in RING.snapshot() if LEVEL_ORDER.get(item.level, 0) >= threshold]
    return lines[-limit:] if limit else lines


def shutdown() -> None:
    """Flush and close every handler, so the file is no longer held open.

    Windows locks an open file: a test that removes its temporary folder, or a build that
    swaps the data directory, trips over the handler the app still owns. Closing here makes
    the release deterministic, and a later :func:`install` configures the logger again.
    """
    global _INSTALLED
    with _INSTALL_LOCK:
        logger_ = logging.getLogger(ROOT_NAME)
        for handler in list(logger_.handlers):
            # A broken handler must still be removed, so both calls are best effort.
            with contextlib.suppress(Exception):
                handler.flush()
            with contextlib.suppress(Exception):
                handler.close()
            logger_.removeHandler(handler)
        _INSTALLED = False


def clear() -> None:
    """Drop the in-memory buffer; the file keeps what was already written."""
    RING.clear()


def file_exists() -> bool:
    """Return whether the log file has been created."""
    try:
        return log_file().is_file()
    except OSError:  # pragma: no cover - a pathological path
        return False


__all__ = [
    "CAPACITY",
    "DEFAULT_LEVEL",
    "FILE_NAME",
    "LEVELS",
    "LEVEL_ORDER",
    "RING",
    "ROOT_NAME",
    "STDERR_ENV",
    "LogRecord",
    "RingHandler",
    "clear",
    "file_exists",
    "install",
    "log_file",
    "logger",
    "recent",
    "shutdown",
]
