"""The one place a tool set to ``ask`` can be allowed to run.

An ``ask`` policy is only honest if the question exists: the pipeline refuses an
unapproved call, and this dialog is the question. It shows which tool asked, the
arguments it wants (redacted and truncated, because the values may carry a path or
a key) and two buttons, with *Do not run* as the default so that Return or Escape
never runs third-party code by accident.

It is never opened by a coaching tick: the tick is not a user turn, so the pipeline
answers its own calls with a refusal and the player's approval only ever concerns a
call made during a question they asked.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.security.redaction import redact_value

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QDialog,
        QDialogButtonBox,
        QLabel,
        QPlainTextEdit,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "the tool approval dialog needs PySide6; install the runtime dependencies"
    ) from exc

#: How much of the arguments' text the dialog shows. The call itself is capped too, but
#: a long blob would make the window unreadable and push the buttons off screen.
ARGUMENT_CHAR_CAP = 1200


def arguments_text(arguments: Mapping[str, Any] | None) -> str:
    """Return the redacted, truncated arguments as the dialog shows them."""
    if not arguments:
        return "{}"
    try:
        rendered = json.dumps(redact_value(dict(arguments)), indent=2, ensure_ascii=False)
    except (TypeError, ValueError):  # a value JSON cannot hold is still worth showing
        rendered = redact_value(repr(dict(arguments)))
    if len(rendered) <= ARGUMENT_CHAR_CAP:
        return rendered
    return rendered[:ARGUMENT_CHAR_CAP] + "\n…"


class ToolApprovalDialog(QDialog):
    """Ask the player whether one tool call may run, and remember only the answer."""

    def __init__(
        self,
        tool: str,
        arguments: Mapping[str, Any] | None = None,
        parent: QWidget | None = None,
        *,
        translator: Translator | None = None,
    ) -> None:
        super().__init__(parent)
        self.tool = tool
        self.translator = translator or make_translator()
        text = self.translator.text
        self.setWindowTitle(text("mcp.approve_title"))
        self.resize(560, 380)

        layout = QVBoxLayout(self)
        self.headline = QLabel(text("mcp.approve_body", tool=tool), self)
        self.headline.setWordWrap(True)
        self.headline.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.headline)

        self.arguments_label = QLabel(text("mcp.approve_arguments"), self)
        layout.addWidget(self.arguments_label)
        self.arguments = QPlainTextEdit(self)
        self.arguments.setObjectName("toolApprovalArguments")
        self.arguments.setReadOnly(True)
        self.arguments.setPlainText(arguments_text(arguments))
        layout.addWidget(self.arguments, 1)

        self.note = QLabel(text("mcp.approve_note"), self)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        self.buttons = QDialogButtonBox(self)
        self.run_button = self.buttons.addButton(
            text("mcp.approve_run"), QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.deny_button = self.buttons.addButton(
            text("mcp.approve_deny"), QDialogButtonBox.ButtonRole.RejectRole
        )
        # The safe answer is the default one: a stray Return must not run a tool.
        self.deny_button.setDefault(True)
        self.run_button.setAutoDefault(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def approve(self) -> None:
        """Run the call: the same effect as clicking *Run once*."""
        self.accept()

    def deny(self) -> None:
        """Refuse the call: the same effect as clicking *Do not run*."""
        self.reject()

    @classmethod
    def ask(
        cls,
        tool: str,
        arguments: Mapping[str, Any] | None = None,
        parent: QWidget | None = None,
        *,
        translator: Translator | None = None,
    ) -> bool:
        """Show the dialog and return whether the player allowed this call."""
        dialog = cls(tool, arguments, parent, translator=translator)
        return dialog.exec() == QDialog.DialogCode.Accepted
