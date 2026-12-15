"""Triggers: when the model is asked, never what it does.

*Ask now* is a click and always available; the hotkey is an optional accelerator
bound with the documented Win32 ``RegisterHotKey`` call — no keyboard hook, no
input synthesis; the continuous coaching loop reads the window again on a timer
inside guards that cannot be configured away (needs an attached window, bounded
ask count, stops on the first error), and the player switches it off from the
main window. An ``online`` profile keeps it too, with a warning.

Nothing here touches the game: this package only decides when a request starts.
"""

from coachhud.triggers.controller import (
    ASK_ACCEPTED,
    ASK_BUSY,
    ASK_DEBOUNCED,
    ASK_NO_TARGET,
    ASK_REFUSED,
    COACH_QUESTION,
    MAX_INTERVAL_S,
    MIN_INTERVAL_S,
    OFF,
    ONLINE_WARNING,
    PAUSED,
    RUNNING,
    SOURCE_BUTTON,
    SOURCE_CONTINUOUS,
    SOURCE_HOTKEY,
    STOPPED,
    AskCoordinator,
    AskResult,
    ContinuousMode,
    ContinuousStatus,
    TriggerController,
    describe_triggers,
)
from coachhud.triggers.hotkey import (
    Hotkey,
    HotkeyBackend,
    HotkeyError,
    NullHotkeyBackend,
    Win32HotkeyBackend,
    create_hotkey_backend,
    parse,
    virtual_key,
    windows_binding,
)

__all__ = [
    "ASK_ACCEPTED",
    "ASK_BUSY",
    "ASK_DEBOUNCED",
    "ASK_NO_TARGET",
    "ASK_REFUSED",
    "COACH_QUESTION",
    "MAX_INTERVAL_S",
    "MIN_INTERVAL_S",
    "OFF",
    "ONLINE_WARNING",
    "PAUSED",
    "RUNNING",
    "SOURCE_BUTTON",
    "SOURCE_CONTINUOUS",
    "SOURCE_HOTKEY",
    "STOPPED",
    "AskCoordinator",
    "AskResult",
    "ContinuousMode",
    "ContinuousStatus",
    "Hotkey",
    "HotkeyBackend",
    "HotkeyError",
    "NullHotkeyBackend",
    "TriggerController",
    "Win32HotkeyBackend",
    "create_hotkey_backend",
    "describe_triggers",
    "parse",
    "virtual_key",
    "windows_binding",
]
