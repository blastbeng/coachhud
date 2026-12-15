"""CoachHUD — a read-only desktop gaming coach.

The application reads pixels of a window the user explicitly attached and asks a
language model for advice. It never synthesises input and never inspects game
processes: see docs/fair-play.md.
"""

from __future__ import annotations

__all__ = ["APP_NAME", "__version__"]

__version__ = "1.15.1"
APP_NAME = "CoachHUD"
