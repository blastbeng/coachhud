"""The window picker: an OBS-like flow, list plus preview plus border.

``PickerModel`` is Qt-free so the selection rules are testable headless; the
dialog is imported lazily, so importing this package does not require Qt.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from coachhud.picker.model import PickerModel

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.picker.dialog import ScreenHighlighter as ScreenHighlighter
    from coachhud.picker.dialog import WindowPicker as WindowPicker

__all__ = ["PickerModel", "ScreenHighlighter", "WindowPicker"]


def __getattr__(name: str):
    """Import the Qt dialog lazily."""
    if name in {"ScreenHighlighter", "WindowPicker"}:
        from coachhud.picker import dialog

        return getattr(dialog, name)
    raise AttributeError(name)
