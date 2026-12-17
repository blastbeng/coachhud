"""The approval of an ``ask``-policy tool: the question exists, and a tick never answers it.

The contract says a tool set to ``ask`` runs only after the user approved that call, and
that a coaching tick is not a user turn. Both halves are asserted here: the dialog shows
the tool and its redacted arguments with *Do not run* as the default, the window hands the
answer back to the ask thread, and the pipeline refuses the same call when the entry point
was a tick.
"""

from __future__ import annotations

import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config
from coachhud.i18n import translator as make_translator
from coachhud.mcpclient import ToolBinding
from coachhud.pipeline import Pipeline
from coachhud.prompts import MODE_ASK, MODE_COACH
from coachhud.ui.main_window import MainWindow
from coachhud.ui.tool_approval import ARGUMENT_CHAR_CAP, ToolApprovalDialog, arguments_text


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def binding(policy: str = "ask") -> ToolBinding:
    return ToolBinding(
        key="fixture_echo",
        server="fixture",
        tool="echo",
        description="echo text back",
        policy=policy,
    )


# ------------------------------------------------------------------ the dialog
def test_the_dialog_shows_the_tool_and_its_arguments(app) -> None:
    dialog = ToolApprovalDialog("fixture_echo", {"text": "hello"}, translator=make_translator("en"))
    assert dialog.windowTitle() == "Approve this tool call"
    assert "fixture_echo" in dialog.headline.text()
    assert '"hello"' in dialog.arguments.toPlainText()
    assert dialog.arguments.isReadOnly(), "the arguments are shown, never edited"
    dialog.deleteLater()


def test_the_safe_answer_is_the_default_one(app) -> None:
    """Return or Escape must not run third-party code: *Do not run* owns the default."""
    dialog = ToolApprovalDialog("fixture_echo", {}, translator=make_translator("it"))
    assert dialog.deny_button.isDefault()
    assert not dialog.run_button.isDefault()
    dialog.deny()
    assert dialog.result() == ToolApprovalDialog.DialogCode.Rejected
    dialog.deleteLater()


def test_approving_and_refusing_are_two_buttons(app) -> None:
    approved = ToolApprovalDialog("fixture_echo", {}, translator=make_translator("en"))
    approved.approve()
    assert approved.result() == ToolApprovalDialog.DialogCode.Accepted
    refused = ToolApprovalDialog("fixture_echo", {}, translator=make_translator("en"))
    refused.deny()
    assert refused.result() == ToolApprovalDialog.DialogCode.Rejected
    approved.deleteLater()
    refused.deleteLater()


def test_the_arguments_are_redacted_before_they_are_shown() -> None:
    """A key or a private address in the call must not be displayed in clear text."""
    # Assembled from pieces, the way the rest of the suite does it: the test needs the
    # pattern, the repository must not contain a key-shaped string or a private address.
    key = "sk-" + "a" * 24
    address = "10." + "1.2.3"
    text = arguments_text({"api_key": key, "host": address})
    assert key not in text
    assert address not in text
    assert "<redacted>" in text


def test_a_huge_argument_blob_is_truncated_with_a_mark() -> None:
    text = arguments_text({"blob": "x" * (ARGUMENT_CHAR_CAP * 2)})
    assert len(text) <= ARGUMENT_CHAR_CAP + 8
    assert text.endswith("…")


def test_no_arguments_is_an_empty_object_not_an_empty_pane() -> None:
    assert arguments_text(None) == "{}"


# ------------------------------------------------------------------ the window
def make_window(app, approver=None) -> MainWindow:
    config = Config.defaults()
    window = MainWindow(
        config, translator=make_translator("en"), tool_approver=approver, trigger_threaded=False
    )
    window.approval_timeout_s = 0.2
    return window


def test_the_window_hands_the_players_answer_back_to_the_ask(app) -> None:
    seen: list[tuple[str, dict]] = []

    def approver(tool, arguments):
        seen.append((tool, arguments))
        return True

    window = make_window(app, approver)
    assert window.approve_tool("fixture_echo", {"text": "hello"}) is True
    assert seen == [("fixture_echo", {"text": "hello"})]
    window.deleteLater()


def test_a_refusal_from_the_window_is_a_refusal(app) -> None:
    window = make_window(app, lambda tool, arguments: False)
    assert window.approve_tool("fixture_echo", {}) is False
    window.deleteLater()


def test_a_failing_approver_is_a_refusal(app) -> None:
    def broken(tool, arguments):
        raise RuntimeError("the dialog could not open")

    window = make_window(app, broken)
    assert window.approve_tool("fixture_echo", {}) is False
    window.deleteLater()


def test_an_answer_that_never_comes_is_a_refusal(app) -> None:
    """Silence is not approval: the ask thread stops waiting and the call is not run."""
    window = make_window(app, approver=None)
    window._tool_approver = None  # no seam, and nobody is processing the queued request
    result: list[bool] = []

    def ask() -> None:
        result.append(window.approve_tool("fixture_echo", {}))

    thread = threading.Thread(target=ask)
    thread.start()
    thread.join(5)
    assert result == [False]
    window.deleteLater()


# ------------------------------------------------------------------ the pipeline
def make_pipeline(approver=None) -> Pipeline:
    return Pipeline(Config.defaults(), tool_approver=approver)


def test_the_manager_asks_the_pipeline_and_not_the_dialog_directly() -> None:
    pipeline = make_pipeline(lambda tool, arguments: True)
    assert pipeline.mcp.approver == pipeline._approve_tool


def test_an_ask_can_approve_one_call() -> None:
    seen: list[tuple[str, dict]] = []
    pipeline = make_pipeline(lambda tool, arguments: seen.append((tool, arguments)) or True)
    pipeline._mode = MODE_ASK
    assert pipeline._approve_tool(binding(), {"text": "hi"}) is True
    assert seen == [("fixture_echo", {"text": "hi"})]


def test_a_coaching_tick_never_approves_a_tool_call() -> None:
    """The tick is not a user turn: it may not decide that third-party code runs."""
    called: list[str] = []

    def approver(tool, arguments):
        called.append(tool)
        return True

    pipeline = make_pipeline(approver)
    pipeline._mode = MODE_COACH
    assert pipeline._approve_tool(binding(), {}) is False
    assert called == [], "the coach asked the player for an approval"


def test_no_approver_means_the_call_is_refused() -> None:
    pipeline = make_pipeline(None)
    assert pipeline._approve_tool(binding(), {}) is False
