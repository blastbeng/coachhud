"""The settings sections, as data: which screen exists and in what order.

The list is a property of the product, not of the widgets: the navigation list draws it,
the window maps it to its pages, and the documentation gate reads it to check that the
walkthrough in ``docs/getting-started`` names the same screens. Keeping it in a Qt-free
module is what lets that last reader run on a machine without the Qt shared libraries,
which is exactly the Linux runner the ``docs`` job executes on — importing the dialog
there fails before the first check runs.
"""

from __future__ import annotations

#: Group label key, then the section keys it holds, in the order a user thinks about them.
SECTION_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("settings.group.general", ("profiles", "language", "theme", "capture")),
    ("settings.group.answer", ("provider", "local_model", "prompt", "triggers")),
    ("settings.group.look", ("overlay", "popup", "voice")),
    ("settings.group.tools", ("search", "memory", "mcp")),
    ("settings.group.advanced", ("advanced",)),
)

#: Every section key, in navigation order.
SECTION_KEYS: tuple[str, ...] = tuple(key for _label, keys in SECTION_GROUPS for key in keys)

__all__ = ["SECTION_GROUPS", "SECTION_KEYS"]
