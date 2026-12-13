"""Triggers: when the model is asked, never what it does.

*Ask now* is a click and always available; the hotkey is an optional accelerator
bound with the documented Win32 ``RegisterHotKey`` call — no keyboard hook, no
input synthesis; continuous mode re-asks on a timer inside guards that cannot be
configured away (off by default, refused on ``online`` profiles, bounded ask
count, stops on the first error).

Nothing here touches the game: this package only decides when a request starts.
"""

from coachhud.triggers.controller import (
    ASK_ACCEPTED,
    ASK_BUSY,
    ASK_DEBOUNCED,
    ASK_NO_TARGET,
    ASK_REFUSED,
    MAX_INTERVAL_S,
    MIN_INTERVAL_S,
    OFF,
    ONLINE_REFUSAL,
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
    "MAX_INTERVAL_S",
    "MIN_INTERVAL_S",
    "OFF",
    "ONLINE_REFUSAL",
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
