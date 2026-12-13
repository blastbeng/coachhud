"""Qt bootstrap shared by the overlay channels.

A delivery channel is created on demand, so the app never opens a window for a
channel it does not use, and a build with no display reports why instead of
crashing.
"""

from __future__ import annotations

from typing import Any

_APPLICATION: Any = None


def ensure_app() -> tuple[Any | None, str]:
    """Return the running QApplication, or ``(None, reason)`` when Qt cannot start."""
    global _APPLICATION
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:  # pragma: no cover - Qt is a runtime dependency
        return None, f"Qt is not available: {exc}"

    application = QApplication.instance()
    if application is not None:
        return application, ""
    try:
        application = QApplication([])
    except Exception as exc:
        return None, f"cannot open a Qt application: {exc}"
    _APPLICATION = application
    return application, ""


__all__ = ["ensure_app"]
