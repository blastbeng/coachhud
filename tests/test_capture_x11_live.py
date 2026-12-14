"""The X11 capture path, end to end, against a real X server.

The unit tests in ``test_capture_x11.py`` use a stand-in libX11; this one needs a
display and attaches to a real client, which is exactly what the ``test-x11`` CI job
provides with Xvfb. Without a display (or without ``xmessage``) it skips, so the
ordinary offline run stays offline.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time

import pytest
from PIL import ImageStat

from coachhud.capture import create_grabber, display_available, enumerate_windows
from coachhud.config import Config

pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY") or not shutil.which("xmessage"),
    reason="needs a real X server and xmessage (run under xvfb-run in CI)",
)


def _spawn_client(title: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        ["xmessage", "-geometry", "640x360", "-title", title, "CoachHUD X11 capture check"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _wait_for_window(config: Config, window_class: str, timeout: float = 10.0):
    """Poll the enumerator until the window manager-independent list has the client."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for target in enumerate_windows(config):
            if target.window_class == window_class:
                return target
        time.sleep(0.25)
    return None


def test_the_x11_backend_reads_pixels_of_a_real_window() -> None:
    # An Xwayland display looks like X11 but cannot be read back: that case has its own
    # test in test_capture_x11.py, and the Wayland path is the portal one.
    available, reason = display_available()
    if not available:
        pytest.skip(reason)
    config = Config.defaults()
    config.set("capture.backend", "mss")
    client = _spawn_client("CoachHUD X11 capture check")
    try:
        target = _wait_for_window(config, "Xmessage")
        assert target is not None, "xmessage never appeared in the window list"
        # The window manager may adjust the requested geometry: capture what it reports.
        assert target.width >= 320 and target.height >= 240

        frame = create_grabber(config, target=target).grab()

        assert (frame.width, frame.height) == (target.width, target.height)
        assert frame.source == "mss"
        # A blank capture would mean the box was wrong: the client has a frame and text.
        assert ImageStat.Stat(frame.image.convert("L")).stddev[0] > 1.0
    finally:
        client.terminate()
        client.wait(timeout=10)
