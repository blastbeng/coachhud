"""The X11 accelerator, end to end, against a real X server.

The unit tests in ``test_triggers_linux.py`` use a stand-in libX11; this one talks to a real
display, which is exactly what the ``test-x11`` CI job provides with Xvfb. It presses nothing:
the grab, the ``BadAccess`` trap and the release are proved without synthesising a keystroke,
which is the boundary the product itself never crosses. Without a display it skips, so the
ordinary offline run stays offline.
"""

from __future__ import annotations

import os

import pytest

from coachhud.triggers.hotkey import HotkeyError, parse
from coachhud.triggers.linux_hotkey import X11HotkeyBackend

pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY"),
    reason="needs a real X server (run under xvfb-run in CI)",
)


def _hotkey():
    hotkey = parse("Ctrl+Alt+H")
    assert hotkey is not None
    return hotkey


def test_a_real_x_server_accepts_the_grab() -> None:
    backend = X11HotkeyBackend()
    try:
        assert backend.available() is True
        backend.bind(_hotkey(), lambda: None)
        assert "Ctrl+Alt+H" in backend.describe()
    finally:
        backend.close()


def test_a_second_client_is_refused_as_a_message_not_an_abort() -> None:
    # Xlib's default error handler terminates the process on XGrabKey's BadAccess; the trap
    # turns it into a sentence, which is what a user sees when another program owns the key.
    first, second = X11HotkeyBackend(), X11HotkeyBackend()
    try:
        first.bind(_hotkey(), lambda: None)
        with pytest.raises(HotkeyError) as raised:
            second.bind(_hotkey(), lambda: None)
        assert "another program already owns Ctrl+Alt+H" in str(raised.value)
    finally:
        first.close()
        second.close()


def test_the_key_is_free_again_after_a_release() -> None:
    first = X11HotkeyBackend()
    first.bind(_hotkey(), lambda: None)
    first.unbind()
    first.close()

    again = X11HotkeyBackend()
    try:
        again.bind(_hotkey(), lambda: None)
        assert "Ctrl+Alt+H" in again.describe()
    finally:
        again.close()
