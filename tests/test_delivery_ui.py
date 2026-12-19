"""Overlay channels, exercised offscreen: geometry, plain text, no focus stealing.

The Linux CI runner has no libEGL, so PySide6 cannot import there; the module is
skipped only in that case. Templates, anchors, history and the channel contract are
covered by ``tests/test_delivery.py``, which needs no Qt.
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config
from coachhud.delivery.panel import AnswerPanel
from coachhud.delivery.toast import Toast, ToastManager


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def make_config(**overrides: object) -> Config:
    config = Config.defaults()
    for path, value in overrides.items():
        config.set(path.replace("__", "."), value)
    return config


def screen_geometry():
    screen = QGuiApplication.primaryScreen()
    assert screen is not None
    return screen.availableGeometry()


def _painted(widget) -> QImage:
    image = QImage(widget.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    try:
        widget.render(painter, QPoint())
    finally:
        painter.end()
    return image


def _blank(image: QImage) -> bool:
    """True when not one pixel of the render carries the surface."""
    return all(image.pixelColor(x, y).alpha() == 0 for x, y in _corners(image))


def _corners(image: QImage):
    yield image.width() // 2, min(4, image.height() - 1)
    yield image.width() // 2, image.height() - min(4, image.height())


def rendered(widget) -> QImage:
    """Paint ``widget`` into an image through its own paintEvent.

    ``grab()`` reads whatever the window system has composited, and a translucent tool
    window on Windows can be grabbed before its first paint: the test then measured a
    fully transparent pixel and failed on a platform artefact rather than on the product.
    ``render()`` is the documented way to paint a widget without a window system, so the
    assertion is about the pixels the widget produces.

    A runner still occasionally renders the first frame before the style polish lands, and
    every pixel comes back transparent; the render is repeated a few times so the assertion
    depends on what the widget paints, not on when the event loop reached it.
    """
    image = _painted(widget)
    for _ in range(8):
        if not _blank(image):
            break
        widget.ensurePolished()
        QApplication.processEvents()
        image = _painted(widget)
    assert image.width() > 0 and image.height() > 0
    return image


def surface_pixel(widget, x_ratio: float = 0.5, y: int = 4, *, alpha: int = 235):
    """Return the pixel at ``(x_ratio * width, y)`` once the surface is really painted.

    ``rendered()`` retries on a blank *corner*, which is the right probe for a rounded
    frame — but a toast whose stylesheet lands late paints its corners first and the
    middle of the top edge last, and a runner that renders in that window measured a
    transparent pixel and failed on a platform artefact (windows-latest, Python 3.12).
    Showing the widget is what gives the platform something to expose, and the loop is
    bounded, so the assertion stays about what the widget paints and nothing else.
    """
    for attempt in range(16):
        image = rendered(widget)
        pixel = image.pixelColor(int(image.width() * x_ratio), y)
        if pixel.alpha() >= alpha:
            return pixel
        if attempt == 0:
            widget.show()
        QApplication.processEvents()
    return pixel


# ------------------------------------------------------------------------ panel
def test_the_panel_never_takes_focus_or_a_click(app) -> None:
    panel = AnswerPanel(make_config())
    try:
        flags = panel.windowFlags()
        assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
        assert flags & Qt.WindowType.WindowTransparentForInput
        assert flags & Qt.WindowType.WindowStaysOnTopHint
        assert panel.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        assert panel.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        assert panel.label.textFormat() == Qt.TextFormat.PlainText
    finally:
        panel.close()


def test_the_panel_paints_its_surface_behind_the_text(app) -> None:
    config = make_config(delivery__panel_auto_hide_s=0, app__reduced_motion=True)
    panel = AnswerPanel(config)
    try:
        panel.show_text("Push mid, then rotate")
        image = rendered(panel)
        # A pixel in the bottom padding: surface colour, still translucent.
        pixel = image.pixelColor(image.width() // 2, image.height() - 4)
        from coachhud.theme import resolve_theme

        theme, _ = resolve_theme("")
        surface = theme.color("surface")
        expected = (int(surface[1:3], 16), int(surface[3:5], 16), int(surface[5:7], 16))
        opacity = float(config.get("delivery.panel_opacity", 0.85))
        assert pixel.alpha() >= round(opacity * 255) - 4
        for channel, target in zip(
            (pixel.red(), pixel.green(), pixel.blue()), expected, strict=True
        ):
            assert abs(channel - target) <= 3
    finally:
        panel.hide_answer()
        panel.close()


def test_the_panel_follows_the_anchor_and_the_safe_margin(app) -> None:
    panel = AnswerPanel(
        make_config(
            delivery__panel_anchor="bottom-left",
            delivery__panel_safe_margin=16,
            delivery__panel_width=300,
            delivery__panel_auto_hide_s=0,
        )
    )
    try:
        rect = panel.show_text("Rotate left, then push mid")
        screen = screen_geometry()
        assert rect.x == screen.x() + 16
        assert rect.y + rect.height == screen.y() + screen.height() - 16
        assert rect.width == min(300, screen.width() - 32)
        assert panel.isVisible()
        panel.hide_answer()
        assert not panel.isVisible()
    finally:
        panel.close()


def test_a_custom_offset_overrides_the_anchor(app) -> None:
    panel = AnswerPanel(
        make_config(
            delivery__panel_offset_x=40,
            delivery__panel_offset_y=70,
            delivery__panel_safe_margin=0,
            delivery__panel_width=260,
        )
    )
    try:
        rect = panel.show_text("Advice")
        screen = screen_geometry()
        assert (rect.x, rect.y) == (screen.x() + 40, screen.y() + 70)
    finally:
        panel.close()


def test_the_panel_paints_with_theme_tokens(app) -> None:
    panel = AnswerPanel(make_config())
    try:
        stylesheet = panel.styleSheet()
        assert panel.theme.color("text_strong").upper() in stylesheet.upper()
        assert panel.theme.color("border").upper() in stylesheet.upper()
        assert "rgba(" in stylesheet  # the surface with the configured opacity
        assert panel.theme_warning == ""
    finally:
        panel.close()


def test_an_unknown_theme_falls_back_inside_the_panel(app) -> None:
    panel = AnswerPanel(make_config(app__theme="not-a-theme"))
    try:
        assert panel.theme.id == "coachhud-dark"
        assert "not-a-theme" in panel.theme_warning
    finally:
        panel.close()


def test_showing_the_panel_does_not_move_the_qt_focus(app) -> None:
    # Qt's own "active window" bookkeeping differs per platform plugin; the focus
    # that matters is the one the player is using, so the panel is checked for
    # the flags that make it untouchable and the Windows test below checks the OS
    # foreground window itself.
    before_focus = QApplication.focusWidget()
    panel = AnswerPanel(make_config(delivery__panel_fade_in_ms=0))
    try:
        panel.show_text("Hold the corner")
        QApplication.processEvents()
        assert QApplication.focusWidget() is before_focus
    finally:
        panel.close()


@pytest.mark.skipif(sys.platform != "win32", reason="GetForegroundWindow exists on Windows")
def test_the_foreground_window_is_unchanged_on_windows(app) -> None:
    import ctypes

    user32 = ctypes.windll.user32
    before = user32.GetForegroundWindow()
    panel = AnswerPanel(make_config(delivery__panel_fade_in_ms=0))
    try:
        panel.show_text("Hold the corner")
        QApplication.processEvents()
        assert user32.GetForegroundWindow() == before
    finally:
        panel.close()


# ----------------------------------------------------------------------- toasts
def test_the_toast_paints_its_elevated_surface(app) -> None:
    manager = ToastManager(make_config(delivery__toast_duration_ms=60_000))
    try:
        manager.show_text("Hold the corner")
        toast = manager.toasts[0]
        # The stylesheet surface is painted only once the widget is polished; a freshly
        # built toast on a slow runner can otherwise render its background as fully
        # transparent before the first expose.
        toast.ensurePolished()
        QApplication.processEvents()
        image = rendered(toast)
        assert image.width() > 8 and image.height() > 8
        pixel = surface_pixel(toast)
        from coachhud.theme import resolve_theme

        theme, _ = resolve_theme("")
        elevated = theme.color("elevated")
        expected = (int(elevated[1:3], 16), int(elevated[3:5], 16), int(elevated[5:7], 16))
        assert pixel.alpha() >= 235
        for channel, target in zip(
            (pixel.red(), pixel.green(), pixel.blue()), expected, strict=True
        ):
            assert abs(channel - target) <= 3
    finally:
        manager.clear()


def test_the_toast_paints_its_surface_from_the_tokens_without_a_resolved_stylesheet(
    app,
) -> None:
    """The surface is a rounded rectangle painted from tokens, not a style artefact.

    A toast rendered before Qt resolved its stylesheet used to come back fully
    transparent on windows-latest, Python 3.14: the widget is translucent, so the style
    engine skipped the background until the sheet was polished. The painter draws it
    now, and this render is taken once, with no event loop turn in between.
    """
    toast = Toast(make_config(delivery__toast_duration_ms=60_000), AnswerPanel(make_config()).theme)
    try:
        toast.show_text("Hold the corner")
        image = _painted(toast)
        pixel = image.pixelColor(image.width() // 2, 4)
        from coachhud.theme import resolve_theme

        theme, _ = resolve_theme("")
        elevated = theme.color("elevated")
        expected = (int(elevated[1:3], 16), int(elevated[3:5], 16), int(elevated[5:7], 16))
        assert pixel.alpha() >= 235
        for channel, target in zip(
            (pixel.red(), pixel.green(), pixel.blue()), expected, strict=True
        ):
            assert abs(channel - target) <= 3
    finally:
        toast.close()


def test_the_toast_never_takes_focus_or_a_click(app) -> None:
    toast = Toast(make_config(), AnswerPanel(make_config()).theme)
    try:
        flags = toast.windowFlags()
        assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
        assert flags & Qt.WindowType.WindowTransparentForInput
        assert toast.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        assert toast.label.textFormat() == Qt.TextFormat.PlainText
    finally:
        toast.close()


def test_the_toast_takes_its_own_font_and_falls_back_to_the_panel(app) -> None:
    """Font family and size are per surface: the toast has its own, or follows the panel."""
    from coachhud.theme import resolve_theme

    theme, _ = resolve_theme("")
    panel = AnswerPanel(
        make_config(delivery__panel_font_family="DejaVu Sans", delivery__panel_font_size=18)
    )
    inherited = Toast(
        make_config(delivery__panel_font_family="DejaVu Sans", delivery__panel_font_size=18),
        theme,
    )
    own = Toast(
        make_config(
            delivery__panel_font_family="DejaVu Sans",
            delivery__panel_font_size=18,
            delivery__toast_font_family="DejaVu Serif",
            delivery__toast_font_size=11,
        ),
        theme,
    )
    try:
        assert panel.label.font().family() == "DejaVu Sans"
        assert panel.label.font().pointSize() == 18
        inherited_font = inherited.label.font()
        assert inherited_font.family() == "DejaVu Sans"
        assert inherited_font.pointSize() == 18
        own_font = own.label.font()
        assert own_font.family() == "DejaVu Serif"
        assert own_font.pointSize() == 11
    finally:
        panel.close()
        inherited.close()
        own.close()


def test_the_toast_paints_its_own_opacity(app) -> None:
    """Opacity is per surface too: the toast background follows delivery.toast_opacity."""
    from coachhud.theme import resolve_theme

    theme, _ = resolve_theme("")
    toast = Toast(make_config(delivery__toast_opacity=0.5), theme)
    try:
        toast.show_text("Push mid, then rotate")
        image = rendered(toast)
        pixel = image.pixelColor(image.width() // 2, image.height() - 4)
        assert abs(pixel.alpha() - round(0.5 * 255)) <= 6
        elevated = theme.color("elevated")
        expected = (int(elevated[1:3], 16), int(elevated[3:5], 16), int(elevated[5:7], 16))
        for channel, target in zip(
            (pixel.red(), pixel.green(), pixel.blue()), expected, strict=True
        ):
            assert abs(channel - target) <= 3
    finally:
        toast.close()


def test_toasts_respect_the_queue_and_stack_from_the_corner(app) -> None:
    config = make_config(
        delivery__toast_corner="bottom-right",
        delivery__toast_max_queue=2,
        delivery__toast_duration_ms=60_000,
        delivery__toast_margin=12,
        delivery__toast_width=300,
    )
    manager = ToastManager(config)
    try:
        manager.show_text("first")
        manager.show_text("second")
        manager.show_text("third")
        assert manager.count == 2
        newest, older = manager.toasts
        assert newest.y() > older.y()
        assert newest.x() == older.x()
        screen = screen_geometry()
        assert newest.y() + newest.height() == screen.y() + screen.height() - 12

        before_focus = QApplication.focusWidget()
        QApplication.processEvents()
        assert QApplication.focusWidget() is before_focus

        manager.clear()
        assert manager.count == 0
    finally:
        manager.clear()


def test_the_toast_opens_on_the_configured_monitor_and_falls_back_to_the_first(
    app, monkeypatch
) -> None:
    """The toast has a monitor of its own, and a stale index puts it back on the first.

    Two screens with the game on the second one is the setup the model guidance
    recommends, and the panel already had ``delivery.panel_monitor``: without a toast
    equivalent the answer's popup landed on the primary monitor, behind the game. An
    index that no longer exists (a monitor was unplugged) must fall back instead of
    placing the toast off-screen.
    """
    from coachhud.delivery import toast as toast_module

    class FakeScreen:
        def __init__(self, rect: QRect) -> None:
            self._rect = rect

        def availableGeometry(self) -> QRect:  # Qt spelling
            return self._rect

    class FakeGui:
        @staticmethod
        def screens():
            return [FakeScreen(QRect(0, 0, 1920, 1080)), FakeScreen(QRect(1920, 0, 1280, 1024))]

    monkeypatch.setattr(toast_module, "QGuiApplication", FakeGui)
    second = toast_module.monitor_rect(1)
    assert (second.x, second.y, second.width, second.height) == (1920, 0, 1280, 1024)
    first = toast_module.monitor_rect(7)
    assert (first.x, first.y, first.width, first.height) == (0, 0, 1920, 1080)
    assert toast_module.monitor_rect(-3) == first

    manager = ToastManager(
        make_config(
            delivery__toast_monitor=1,
            delivery__toast_corner="bottom-right",
            delivery__toast_duration_ms=60_000,
            delivery__toast_margin=12,
            delivery__toast_width=300,
        )
    )
    try:
        rect = manager.show_text("on the second screen")
        assert rect is not None
        # Left edge of the second monitor or further: never on the primary one.
        assert rect.x >= 1920
    finally:
        manager.clear()


def test_the_toast_stack_can_replace_instead_of_stack(app) -> None:
    manager = ToastManager(
        make_config(
            delivery__toast_stack=False,
            delivery__toast_duration_ms=60_000,
            delivery__toast_max_queue=3,
        )
    )
    try:
        manager.show_text("first")
        manager.show_text("second")
        assert manager.count == 1
        assert manager.toasts[0].label.text() == "second"
    finally:
        manager.clear()


def test_a_delivery_from_a_worker_thread_builds_the_panel_on_the_gui_thread(app) -> None:
    """The ask runs on a worker, so the channel that owns the widget is marshalled.

    A widget belongs to the thread that created it: building the overlay inside the ask
    worker would leave it owned by a thread that ends with the request and handed to the
    next one, which Qt reports as ``QObject::setParent`` and which is undefined besides.
    """
    import threading
    import time

    from coachhud.delivery import DeliveryRouter
    from coachhud.delivery.base import Answer

    router = DeliveryRouter(make_config(delivery__channels=["panel"]), attached=lambda: True)
    answer = Answer(text="Left, past the arch.", question="Where?", game="Practice")
    seen: dict[str, object] = {}

    def worker() -> None:
        seen["report"] = router.deliver(answer)

    thread = threading.Thread(target=worker, name="ask-worker", daemon=True)
    thread.start()
    # The delivery is posted to this thread: the test runs the loop the way an interface
    # loop does, and the worker finishes because of that, not in spite of it.
    deadline = time.monotonic() + 10.0
    while thread.is_alive() and time.monotonic() < deadline:
        QApplication.processEvents()
        thread.join(0.05)
    thread.join(5.0)
    assert not thread.is_alive(), "the marshalled delivery never reached this thread"
    report = seen["report"]
    assert str(report.summary()) == "panel: sent"
    channel = router.existing("panel")
    assert channel is not None
    panel = channel.widget()
    assert panel is not None
    assert panel.thread() is QApplication.instance().thread()
    assert "arch" in panel.label.text()
    router.hide()


def test_the_panel_can_use_a_theme_of_its_own(app) -> None:
    config = make_config(app__theme="coachhud-dark", delivery__panel_theme="high-contrast")
    panel = AnswerPanel(config)
    try:
        assert panel.theme.id == "high-contrast"
        assert panel.theme.color("text_strong").upper() in panel.styleSheet().upper()
        assert panel.theme_warning == ""
    finally:
        panel.close()


def test_the_panel_follows_the_app_theme_when_it_has_none(app) -> None:
    panel = AnswerPanel(make_config(app__theme="high-contrast", delivery__panel_theme=""))
    try:
        assert panel.theme.id == "high-contrast"
    finally:
        panel.close()


def test_an_unknown_panel_theme_falls_back_and_says_so(app) -> None:
    panel = AnswerPanel(make_config(delivery__panel_theme="no-such-theme"))
    try:
        assert panel.theme.id == "coachhud-dark"
        assert "no-such-theme" in panel.theme_warning
    finally:
        panel.close()


def test_the_toasts_can_be_themed_apart_from_the_panel(app) -> None:
    config = make_config(
        delivery__panel_theme="high-contrast",
        delivery__toast_theme="high-contrast",
    )
    manager = ToastManager(config)
    panel = AnswerPanel(config)
    try:
        assert manager.theme.id == "high-contrast"
        assert panel.theme.id == "high-contrast"
        assert manager.theme_warning == ""
    finally:
        manager.clear()
        panel.close()
