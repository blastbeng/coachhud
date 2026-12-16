"""The walkthrough's own primitives, proved on the race that made a red gate.

``scripts/qa-walk.py`` is the interaction layer of the project, so its primitives have to be
as honest as the steps they carry: a wait that returns while the consequence of the event is
still queued makes the next assertion read a stale widget, and that is exactly how a working
refusal was reported as "the refusal is not named in the notes: ''". One drain after the
condition holds is the fix, and the test below pins it with a signal that cannot be delivered
before the wait is asked: the worker is joined from the test thread, where no event loop runs,
so the queued slot is guaranteed to be pending when the condition becomes true.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import QObject, QThread, Signal
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def app() -> Any:
    existing = QApplication.instance()
    return existing if existing is not None else QApplication([])


def walk_class() -> Any:
    """Load ``scripts/qa-walk.py``, which is a script and not an importable package module."""
    spec = importlib.util.spec_from_file_location(
        "qa_walk_under_test", ROOT / "scripts" / "qa-walk.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Registered before it runs: the module builds a dataclass, and that decorator resolves
    # the class's own module through ``sys.modules``.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.Walk


class Receiver(QObject):
    """A plain receiver in the test thread, so the connection is queued, never direct."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[str] = []

    def on_painted(self) -> None:
        self.seen.append("painted")


def test_a_wait_delivers_the_signal_the_worker_left_behind(app: Any, tmp_path: Path) -> None:
    class Worker(QThread):
        painted = Signal()

        def run(self) -> None:  # no event loop: emit and end, like a finished request
            self.painted.emit()

    receiver = Receiver()
    worker = Worker()
    worker.painted.connect(receiver.on_painted)
    worker.start()
    # Joined, not spun: the event loop is not running here, so whatever the worker emitted is
    # still sitting in the queue while its thread is already gone.
    assert worker.wait(5000), "the worker did not finish"
    assert receiver.seen == [], "the signal must still be pending when the thread is gone"

    walk = walk_class()(tmp_path, app, QTest)
    walk.wait_for(lambda: not worker.isRunning(), "the worker to stop")

    assert receiver.seen == ["painted"], (
        "the wait returned before the queued consequence was delivered"
    )
