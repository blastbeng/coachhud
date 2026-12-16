"""The source-level string gate: nothing the window shows is a sentence in the source.

Rendering correctly is not translating. A widget can be built from a literal and look
perfect in English while every other locale ships the same English sentence, and nothing
would notice — the visual gate compares pixels per locale, and a string that is *always*
English diffs as "consistent". These two checks close that hole from the source itself:

* no widget text, tooltip, title or placeholder is a prose literal: it comes from
  :func:`coachhud.i18n.tr` (through a translator) or it is not user-visible;
* every key the code asks for exists in the reference catalogue, so a typo is a red test
  instead of a silent fallback to the key name on screen.

The check reads the AST, never a regex over text, so a literal inside a comment or a
docstring — including this one — is not a false positive.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from coachhud.i18n import DEFAULT_LANGUAGE

PROJECT = Path(__file__).resolve().parents[2]

#: Calls whose first argument (or ``text``/``title``/``tooltip`` keyword) lands on screen.
VISIBLE_CALLS = frozenset(
    {
        "setText",
        "setToolTip",
        "setPlaceholderText",
        "setWindowTitle",
        "setTitle",
        "setStatusTip",
        "setAccessibleName",
        "addItem",
        "addTab",
        "QLabel",
        "QPushButton",
        "QCheckBox",
        "QGroupBox",
        "QRadioButton",
        "QAction",
        "QToolButton",
    }
)

#: What counts as a sentence a person reads: two letters and a separator after them.
PROSE = re.compile(r"[A-Za-z]{2,}[ ,.:;!?]")

#: A translation key: dotted, lowercase, at least two segments.
KEY = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")

#: The literal that carries no words: an empty or separator-only label is not a string.
HARMLESS = re.compile(r"^[\s\W]*$")


def _calls(path: Path) -> list[ast.Call]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [node for node in ast.walk(tree) if isinstance(node, ast.Call)]


def _ui_sources() -> list[Path]:
    return sorted((PROJECT / "coachhud" / "ui").rglob("*.py"))


def test_no_widget_text_is_a_prose_literal() -> None:
    """Every visible label, tooltip and title comes from a translated key."""
    offenders: list[str] = []
    for path in _ui_sources():
        for call in _calls(path):
            name = getattr(call.func, "attr", getattr(call.func, "id", ""))
            if name not in VISIBLE_CALLS:
                continue
            arguments = list(call.args[:1]) + [
                keyword.value
                for keyword in call.keywords
                if keyword.arg in {"text", "title", "tooltip", "placeholderText"}
            ]
            for argument in arguments:
                if not isinstance(argument, ast.Constant) or not isinstance(argument.value, str):
                    continue
                if HARMLESS.match(argument.value) or not PROSE.search(argument.value):
                    continue
                rel = path.relative_to(PROJECT)
                offenders.append(f"{rel}:{argument.lineno}: {name}: {argument.value!r}")
    assert not offenders, "these strings are shown to the user and never translated:\n" + "\n".join(
        offenders
    )


def test_every_key_the_code_asks_for_exists_in_the_reference_catalogue() -> None:
    """A missing key renders as its own name on screen; the reference catalogue says."""

    def keys_in(path: Path) -> list[tuple[str, int, str]]:
        found: list[tuple[str, int, str]] = []
        for call in _calls(path):
            name = getattr(call.func, "attr", getattr(call.func, "id", ""))
            if name not in {"text", "tr", "translate"} or not call.args:
                continue
            first = call.args[0]
            if (
                isinstance(first, ast.Constant)
                and isinstance(first.value, str)
                and KEY.match(first.value)
            ):
                found.append((str(path.relative_to(PROJECT)), first.lineno, first.value))
        return found

    catalogue = json.loads(
        (PROJECT / "coachhud" / "i18n" / f"{DEFAULT_LANGUAGE}.json").read_text(encoding="utf-8")
    )
    missing: list[str] = []
    asked = 0
    for path in sorted((PROJECT / "coachhud").rglob("*.py")):
        for name, line, key in keys_in(path):
            asked += 1
            if key not in catalogue:
                missing.append(f"{name}:{line}: {key}")
    assert asked > 300, f"the scan found only {asked} keys: it is not reading the package"
    assert not missing, "these keys are asked for and absent from the catalogue:\n" + "\n".join(
        missing
    )
