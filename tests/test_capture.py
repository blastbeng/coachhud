"""The fake capture backend, backend resolution and the honest refusals."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

from coachhud.capture import (
    CaptureError,
    CaptureUnavailable,
    FakeGrabber,
    RegionGrabber,
    TargetNotAttached,
    create_grabber,
    platform_backend,
    resolve_backend,
)
from coachhud.capture.targets import Target
from coachhud.config import Config


def test_fake_frames_are_deterministic() -> None:
    grabber = FakeGrabber(width=320, height=180)
    first = grabber.grab()
    second = grabber.grab()
    assert first.width == 320
    assert first.height == 180
    assert first.to_png() == second.to_png()


def test_fake_encodes_png_and_jpeg() -> None:
    frame = FakeGrabber().grab()
    assert frame.to_png().startswith(b"\x89PNG")
    assert frame.to_jpeg(quality=70).startswith(b"\xff\xd8")


def test_fake_clamps_tiny_sizes() -> None:
    grabber = FakeGrabber(width=0, height=0)
    assert grabber.width >= 2
    assert grabber.height >= 2


def test_describe_and_available() -> None:
    grabber = FakeGrabber(width=64, height=36)
    assert grabber.available() is True
    assert "64x36" in grabber.describe()


def test_auto_resolves_to_the_platform_backend() -> None:
    assert resolve_backend("auto") == platform_backend()
    assert platform_backend() == ("windows_capture" if sys.platform == "win32" else "mss")


def test_explicit_fake_backend_is_built_from_config() -> None:
    config = Config.defaults()
    config.data["capture"]["backend"] = "fake"
    grabber = create_grabber(config)
    assert isinstance(grabber, FakeGrabber)
    assert grabber.width <= int(config.get("capture.max_width"))


def test_fake_backend_matches_the_attached_target() -> None:
    target = Target(handle="fake:1", title="Game", process="game.exe", width=1280, height=720)
    grabber = create_grabber(Config.defaults(), backend="fake", target=target)
    frame = grabber.grab()
    assert (frame.width, frame.height) == (1280, 720)


def test_real_backends_never_capture_without_a_target() -> None:
    grabber = RegionGrabber()
    with pytest.raises(TargetNotAttached):
        grabber.grab()


def test_windows_capture_refuses_outside_windows() -> None:
    if sys.platform == "win32":
        pytest.skip("this is the Windows platform check")
    with pytest.raises(CaptureUnavailable):
        create_grabber(Config.defaults(), backend="windows_capture")


def test_unknown_backend_is_an_error() -> None:
    with pytest.raises(CaptureError):
        resolve_backend("magic")


# ------------------------------------------------- a failed grab says why, from geometry
def test_a_minimized_or_full_monitor_window_is_classified_from_geometry() -> None:
    from coachhud.capture._win32 import classify_window_state

    monitor = (0, 0, 1920, 1080)
    assert classify_window_state(minimized=True, window=(0, 0, 800, 600), monitor=monitor) == (
        "minimized"
    )
    assert classify_window_state(minimized=False, window=(0, 0, 1920, 1080), monitor=monitor) == (
        "fullscreen"
    )
    assert classify_window_state(
        minimized=False, window=(100, 100, 1280, 720), monitor=monitor
    ) == ("ok")
    # A monitor the enumeration could not read must never turn into a guess.
    assert classify_window_state(
        minimized=False, window=(0, 0, 1920, 1080), monitor=(0, 0, 0, 0)
    ) == ("ok")


def test_a_failed_grab_returns_the_error_the_window_state_explains() -> None:
    from coachhud.capture.base import ExclusiveFullscreen
    from coachhud.capture.grabbers import failed_grab_error

    presented = failed_grab_error(Target(handle="fake:1", title="Game"), 3.0)
    assert isinstance(presented, CaptureError)
    assert not isinstance(presented, (ExclusiveFullscreen, TargetNotAttached))
    assert "no frame" in str(presented)


def test_the_fullscreen_error_asks_for_borderless_instead_of_a_generic_failure() -> None:
    from coachhud.capture.base import ExclusiveFullscreen

    message = str(ExclusiveFullscreen())
    assert "exclusive fullscreen" in message
    assert "borderless" in message


def test_no_frame_is_written_to_disk(tmp_path) -> None:
    frame = create_grabber(Config.defaults(), backend="fake").grab()
    assert frame.captured_at > 0
    assert list(tmp_path.iterdir()) == []


#: The modules this clause allows to put an image on disk, each with why it earns the place.
#: Everything else in the package must encode into a buffer and release the frame.
IMAGE_WRITERS = {
    "coachhud/capture/probe.py": "the bounded --debug-capture frame, inside artifacts/ and purged per run",
    "coachhud/visual/gate.py": "the visual renderer, the declared harness exception",
    "coachhud/capture/portal.py": "the fake portal stand-in, which writes the temp file the real portal returns",
}

_IMAGE_NAMES = frozenset({"image", "img", "pil", "screenshot"})
_BUFFER_NAMES = frozenset({"buffer", "buf", "fp", "stream", "handle"})


def _writes_an_image_file(node: ast.Call) -> bool:
    """True for ``<image>.save(<path>)`` and false for the in-memory encoders."""
    receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
    if isinstance(receiver, ast.Attribute):
        image = receiver.attr in {"image", "pil"}
    elif isinstance(receiver, ast.Name):
        image = receiver.id.lower() in _IMAGE_NAMES
    elif isinstance(receiver, ast.Call):
        producer = getattr(receiver.func, "attr", "") or getattr(receiver.func, "id", "")
        image = producer in {"new", "open", "frombytes", "convert", "copy", "resize"}
    else:
        image = False
    if not image or not node.args:
        return False
    first = node.args[0]
    if isinstance(first, ast.Name) and first.id.lower() in _BUFFER_NAMES:
        return False
    return not (isinstance(first, ast.Call) and getattr(first.func, "id", "") == "BytesIO")


def test_the_only_image_writers_are_the_declared_harness_modules() -> None:
    """NON-GOALS: no image is written to disk in the product path, with no exception.

    The clause has one escape and it is named: ``--debug-capture``, the visual renderer and
    the probe, each bounded to a purged ``artifacts/`` folder. A ``--capture-save PATH``
    switch used to sit outside that list — an arbitrary path, written by the product — and a
    future flag would be just as invisible to the type checker. So the rule is read off the
    syntax tree: any ``.save()`` of an image onto a filesystem path must live in a module
    declared above, and the day someone adds one, this test names it.
    """
    root = Path(__file__).resolve().parents[1]
    writers: dict[str, list[int]] = {}
    for path in sorted((root / "coachhud").rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "save"
                and _writes_an_image_file(node)
            ):
                writers.setdefault(relative, []).append(node.lineno)

    assert sorted(writers) == sorted(IMAGE_WRITERS), f"undeclared image writer: {writers}"


# ------------------------------------------------------- a frame from a file (vision check)
def test_a_file_grabber_reads_one_real_png(tmp_path) -> None:
    from PIL import Image

    from coachhud.capture import FileGrabber

    path = tmp_path / "shot.png"
    Image.new("RGB", (321, 181), (12, 200, 40)).save(path)
    grabber = FileGrabber(path)

    assert grabber.available()
    frame = grabber.grab()
    assert (frame.width, frame.height) == (321, 181)
    assert frame.source == "file:shot.png"
    # RGB, and it survives the file handle being closed.
    assert frame.image.mode == "RGB"
    assert frame.to_jpeg()[:2] == b"\xff\xd8"


def test_a_missing_or_broken_file_is_a_typed_error(tmp_path) -> None:
    from coachhud.capture import FileGrabber

    with pytest.raises(CaptureError) as missing:
        FileGrabber(tmp_path / "gone.png").grab()
    assert "does not exist" in str(missing.value)

    broken = tmp_path / "notes.png"
    broken.write_text("not an image", encoding="utf-8")
    with pytest.raises(CaptureError) as unreadable:
        FileGrabber(broken).grab()
    assert "not an image" in str(unreadable.value)


# ---------------------------------------------- window rects and captured pixels share one unit
def test_dpi_awareness_prefers_the_per_monitor_v2_context(monkeypatch) -> None:
    import coachhud.capture._win32 as win32

    monkeypatch.setattr(win32.sys, "platform", "win32")
    seen: dict[str, object] = {}

    class _Fn:
        def __init__(self, result: bool) -> None:
            self.result = result
            self.argtypes = None
            self.restype = None

        def __call__(self, value: object) -> bool:
            seen["argtypes"] = self.argtypes
            seen["value"] = value
            return self.result

    class _Dll:
        SetProcessDpiAwarenessContext = _Fn(True)

    assert win32.enable_dpi_awareness(load=lambda _name: _Dll()) is True
    assert seen["argtypes"] == [win32.ctypes.c_void_p]
    assert seen["value"] == win32._DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2


def test_dpi_awareness_falls_back_to_shcore_and_reports_refusal(monkeypatch) -> None:
    import coachhud.capture._win32 as win32

    monkeypatch.setattr(win32.sys, "platform", "win32")

    class _Fn:
        def __init__(self, result: int) -> None:
            self.result = result
            self.argtypes = None
            self.restype = None

        def __call__(self, value: object) -> int:
            return self.result

    class _NoV2:
        pass

    class _Legacy:
        SetProcessDpiAwareness = _Fn(0)

    class _Refused:
        SetProcessDpiAwareness = _Fn(1)

    def loader(name: str):
        return _NoV2() if name == "user32" else _Legacy()

    def refusing_loader(name: str):
        return _NoV2() if name == "user32" else _Refused()

    assert win32.enable_dpi_awareness(load=loader) is True
    assert win32.enable_dpi_awareness(load=refusing_loader) is False


def test_dpi_awareness_is_a_no_op_off_windows() -> None:
    from coachhud.capture._win32 import enable_dpi_awareness

    if sys.platform == "win32":
        pytest.skip("this is the non-Windows check")
    assert enable_dpi_awareness(load=lambda _name: None) is False


def test_window_enumeration_enables_dpi_awareness_before_reading_rects(monkeypatch) -> None:
    import types

    import coachhud.capture._win32 as win32

    order: list[str] = []
    monkeypatch.setattr(win32, "sys", types.SimpleNamespace(platform="win32"))
    monkeypatch.setattr(win32, "enable_dpi_awareness", lambda: order.append("dpi"))

    class _User32:
        def EnumWindows(self, proc, lparam):
            return 1

    def fake_api():
        order.append("api")
        return _User32(), object(), (lambda cb: cb)

    monkeypatch.setattr(win32, "_api", fake_api)
    enumerator = win32.Win32Enumerator()
    assert enumerator.available() is True
    assert enumerator.list() == []
    assert order == ["dpi", "api"]
