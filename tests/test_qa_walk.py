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


def walk_module(name: str = "qa_walk_under_test") -> Any:
    """Load ``scripts/qa-walk.py``, which is a script and not an importable package module."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "qa-walk.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Registered before it runs: the module builds a dataclass, and that decorator resolves
    # the class's own module through ``sys.modules``.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def walk_class() -> Any:
    """Return the walkthrough class itself."""
    return walk_module().Walk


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


def test_a_failed_walk_names_where_it_stopped(app: Any, tmp_path: Path) -> None:
    """A red walk has to say which step it died after, or the report cannot name it.

    The step that fails leaves no record of its own, so the report carries the last step
    that passed beside the reason: that pair is what turned ``walk FAILED (exit 1)`` with no
    reason at all into an answerable failure.
    """
    import json

    module = walk_module("qa_walk_report_under_test")
    out = tmp_path / "out"
    walk = module.Walk(out, app, QTest)

    module._report(out, walk, status="failed", detail="nothing passed yet")
    payload = json.loads((out / "walk.json").read_text("utf-8"))
    assert payload["status"] == "failed"
    assert payload["detail"] == "nothing passed yet"
    assert payload["after"] == "the walk had not finished a step"

    walk.steps.append(module.Step("shell.mcp_server", "detail", "mouse", "walk/shot.png"))
    assert module._last_step(walk) == "shell.mcp_server"
    module._report(out, walk, status="failed", detail="shell.tool_deny: refused")
    payload = json.loads((out / "walk.json").read_text("utf-8"))
    assert payload["after"] == "shell.mcp_server"
    assert payload["detail"].startswith("shell.tool_deny")
    # A passing run carries no reason and no "after": silence is not a failure.
    module._report(out, walk, status="pass")
    payload = json.loads((out / "walk.json").read_text("utf-8"))
    assert "after" not in payload and "detail" not in payload


def test_the_copy_click_reads_the_clipboard_before_wayland_can_drop_the_offer(
    app: Any, tmp_path: Path
) -> None:
    """A synthetic click has no Wayland serial, so its clipboard offer dies on the next turn.

    The helper reads synchronously after the click, which is the moment the click's slot
    wrote the answer; waiting first would turn a working copy into an empty clipboard.
    """
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QPushButton

    module = walk_module("qa_walk_copy_under_test")
    walk = module.Walk(tmp_path, app, QTest)
    button = QPushButton("Copy")
    payload = "the stored answer"

    def copy(_checked: bool = False) -> None:
        app.clipboard().setText(payload)

    def drop(_checked: bool = False) -> None:
        QTimer.singleShot(0, app.clipboard().clear)

    button.clicked.connect(copy)
    button.clicked.connect(drop)
    button.show()
    walk.settle()

    assert walk.click_for_clipboard(button) == payload
    assert app.clipboard().text() == "", "the event loop turn drops a serial-less Wayland offer"
    button.close()


def test_the_scripted_frames_change_only_when_the_walk_asks(app: Any) -> None:
    """Attaching arms a real loop, so its frames are the walk's to script.

    The loop ticks through the whole walkthrough; if the frames drifted on their own an
    advisory could land in a step that does not expect one, and the quiet half of the
    coaching contract — no visual change, no advice — could not be asserted at all. The
    counter is what the pause step reads to prove nothing was captured.
    """
    module = walk_module("qa_walk_frames_under_test")
    frames = module.CoachFrames()

    still = frames()
    again = frames()
    assert again.image.tobytes() == still.image.tobytes(), "a still screen drifted on its own"
    assert frames.grabs == 2, "the walk cannot count grabs it did not see"

    frames.change = True
    moving = frames()
    assert moving.image.tobytes() != still.image.tobytes(), "a change the walk asked for was silent"

    frames.change = False
    back = frames()
    assert back.image.tobytes() == moving.image.tobytes(), "stopping the change fabricated one"


def test_the_scripted_model_answers_two_advisories_and_keeps_each_prompt(app: Any) -> None:
    """The second advisory is only meaningful if the prompt carried the first one."""
    module = walk_module("qa_walk_provider_under_test")
    coach = module.CoachProvider()

    first = coach.complete([{"role": "user", "content": "first"}], images=[b"png"])
    second = coach.complete([{"role": "user", "content": "second"}], images=[b"png"])

    assert first.text == module.COACH_ADVICE[0]
    assert second.text == module.COACH_ADVICE[1]
    assert coach.prompts == ["first", "second"], "the walk reads the prompt the pipeline rendered"


def test_the_bundled_engine_stub_serves_on_a_loopback_port(app: Any, tmp_path: Path) -> None:
    """The offline step's engine is a real process on 127.0.0.1, stopped when the step ends."""
    import json
    import urllib.request

    module = walk_module("qa_walk_bundled_under_test")
    engine = module.BundledEngine(tmp_path / "last-request.json")
    try:
        assert engine.base_url.startswith("http://127.0.0.1:")
        with urllib.request.urlopen(f"http://127.0.0.1:{engine.port}/health", timeout=5) as reply:
            assert reply.status == 200
            assert json.loads(reply.read())["status"] == "ok"
        with pytest.raises(module.WalkError):
            engine.last_request()
    finally:
        engine.stop()
    assert engine.process.poll() is not None, "the stub outlived the step that started it"


def test_the_scripted_model_can_be_made_unreachable(app: Any) -> None:
    """The provider-error step needs a failure at the boundary, not a broken widget."""
    from coachhud.providers import ProviderRequestError

    module = walk_module("qa_walk_failure_under_test")
    coach = module.CoachProvider(failures=1)

    with pytest.raises(ProviderRequestError):
        coach.complete([{"role": "user", "content": "first"}], images=[b"png"])

    assert coach.failures == 0, "the failure mode has to clear, or the retry would fail too"
    assert coach.prompts == [], "a failed answer is not a prompt the walk could read"
    assert (
        coach.complete([{"role": "user", "content": "retry"}], images=[b"png"]).text
        == (module.COACH_ADVICE[0])
    )
