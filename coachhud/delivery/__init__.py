"""Delivery: how an answer reaches the player without taking focus from the game.

Five channels share one contract — panel, toast, tts, history, clipboard — and
none of them synthesises input, intercepts a click or appears when no window is
attached. Qt-dependent modules are imported lazily, so importing this package
costs no window and works in a headless gate.
"""

from coachhud.delivery.anchors import ANCHORS, PlacementError, Rect, place, stack_positions
from coachhud.delivery.base import (
    ERROR,
    SENT,
    SKIPPED,
    Answer,
    ChannelResult,
    DeliveryError,
    DeliveryReport,
)
from coachhud.delivery.clipboard import (
    ClipboardBackend,
    CommandClipboard,
    NullClipboard,
    create_clipboard,
)
from coachhud.delivery.history import HistoryStore, default_history_path
from coachhud.delivery.router import (
    CHANNEL_ORDER,
    Channel,
    ClipboardChannel,
    DeliveryRouter,
    HistoryChannel,
    PanelChannel,
    ToastChannel,
    TtsChannel,
    identity_attached,
)
from coachhud.delivery.templates import (
    ALLOWED_VARIABLES,
    TemplateError,
    brief,
    prepare,
    render,
    sanitize,
    validate_template,
)
from coachhud.delivery.tts import (
    NullSpeaker,
    OpenAISpeaker,
    Speaker,
    SystemSpeaker,
    create_speaker,
)

__all__ = [
    "ALLOWED_VARIABLES",
    "ANCHORS",
    "CHANNEL_ORDER",
    "ERROR",
    "SENT",
    "SKIPPED",
    "Answer",
    "Channel",
    "ChannelResult",
    "ClipboardBackend",
    "ClipboardChannel",
    "CommandClipboard",
    "DeliveryError",
    "DeliveryReport",
    "DeliveryRouter",
    "HistoryChannel",
    "HistoryStore",
    "NullClipboard",
    "NullSpeaker",
    "OpenAISpeaker",
    "PanelChannel",
    "PlacementError",
    "Rect",
    "Speaker",
    "SystemSpeaker",
    "TemplateError",
    "ToastChannel",
    "TtsChannel",
    "brief",
    "create_clipboard",
    "create_speaker",
    "default_history_path",
    "identity_attached",
    "place",
    "prepare",
    "render",
    "sanitize",
    "stack_positions",
    "validate_template",
]
