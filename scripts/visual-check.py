#!/usr/bin/env python3
"""Render the real widgets offscreen, save them, and assert they are actually painted.

This is the visual gate, not a screenshot gallery. In offscreen mode it:

* builds the main window with the shipped default configuration, the window picker with
  the deterministic ``fake`` windows, and the answer panel and toast with sample text;
* saves one PNG per surface under ``artifacts/visual/offscreen/`` (gitignored);
* asserts each surface is non-blank (pixel variance above a threshold) and has the size the
  layout promises, so a stylesheet change that paints nothing fails here;
* compares a coarse signature against ``tests/visual/baseline/`` when a baseline for this
  platform and machine exists, with a tolerance that absorbs font antialiasing. ``--update-baseline``
  writes those baselines, and doing so must be justified in the commit message.

A missing display or missing Qt is a report, not a crash: the step fails with the reason,
because a gate that silently skips is worse than one that says it could not run.
"""

from __future__ import annotations

import argparse
import os
import platform as platform_module
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts" / "visual" / "offscreen"
BASELINES = ROOT / "tests" / "visual" / "baseline"

#: A surface with less variation than this is not a rendered window.
MIN_STDDEV = 4.0
#: Mean absolute difference allowed between a surface and its baseline, per channel.
MAX_DIFF = 8.0
#: The signature is the image resampled to this many levels of grey.
SIGNATURE = (16, 9)

SAMPLE_ANSWER = (
    "Back off to the left, behind the pillar: two enemies are pushing the corridor and you "
    "have no cooldown left.\nWait for the heal to come back, then re-engage from the upper "
    "path."
)


def _app():
    from coachhud.delivery.qtapp import ensure_app

    application, reason = ensure_app()
    if application is None:
        raise SystemExit(f"visual-check: no Qt application: {reason}")
    return application


def _config():
    from coachhud.config import Config

    config = Config.defaults()
    config.set("app.onboarded", True)
    config.set("app.fair_play_ack", True)
    config.set("app.reduced_motion", True)
    config.set("capture.backend", "fake")
    config.set("provider.id", "echo")
    return config


def _grab(widget: object) -> object:
    """Paint a widget into an image without needing a window manager."""
    from PySide6.QtCore import QCoreApplication, QPoint
    from PySide6.QtGui import QImage, QPainter

    widget.ensurePolished()
    if widget.width() < 2 or widget.height() < 2:
        widget.resize(max(widget.sizeHint().width(), 320), max(widget.sizeHint().height(), 120))
    # Layouts run on show(): without this the children are still at their default
    # geometry and the render shows them stacked in the top-left corner.
    widget.show()
    QCoreApplication.processEvents()
    QCoreApplication.processEvents()
    image = QImage(widget.size(), QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    widget.render(painter, QPoint(0, 0))
    painter.end()
    return image


def _rgba(image) -> bytes:
    """Return the raw pixels of a QImage as RGBA bytes."""
    converted = image.convertToFormat(image.Format.Format_RGBA8888)
    data = converted.constBits().tobytes()
    return bytes(data)


def _stddev(image) -> float:
    from PIL import Image, ImageStat

    rgba = _rgba(image)
    pil = Image.frombytes("RGBA", (image.width(), image.height()), rgba)
    return float(ImageStat.Stat(pil.convert("L")).stddev[0])


def _screen_size() -> tuple[int, int] | None:
    """Return the primary screen size in pixels, or None when there is no screen."""
    from PySide6.QtGui import QGuiApplication

    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return None
    geometry = screen.geometry()
    return (geometry.width(), geometry.height())


def _size_mismatch_message(
    name: str,
    rendered: tuple[int, int],
    stored: tuple[int, int],
    screen: tuple[int, int] | None,
) -> str:
    """Explain a size difference, and blame the display when the display is the cause.

    A surface resized larger than the screen is clamped by the platform plugin: telling the
    reader to "rerun with --update-baseline" there is actively harmful, because it would
    freeze a clamped render as the reference for every future run.
    """
    message = f"{name}: size changed from {stored[0]}x{stored[1]} to {rendered[0]}x{rendered[1]}"
    if screen is not None and rendered[0] >= screen[0] - 8 and rendered[1] >= screen[1] - 40:
        return (
            f"{message}: the display is only {screen[0]}x{screen[1]}, so the surface was "
            "clamped to it — run the gate on a display at least as large as the baseline "
            "(CI uses Xvfb with -screen 0 1920x1080x24); do not update the baseline from a "
            "clamped render"
        )
    return f"{message}; rerun with --update-baseline if intended"


def _signature(image) -> list[int]:
    from PIL import Image

    rgba = _rgba(image)
    pil = Image.frombytes("RGBA", (image.width(), image.height()), rgba).convert("L")
    pil = pil.resize(SIGNATURE, Image.Resampling.BOX)
    return list(pil.tobytes())


def _surfaces(config):
    """Build the three surfaces with fixed sample content; return name -> widget."""
    from coachhud.capture import FakeEnumerator
    from coachhud.delivery.panel import AnswerPanel
    from coachhud.delivery.toast import Toast
    from coachhud.picker.dialog import WindowPicker
    from coachhud.theme import resolve_theme
    from coachhud.ui.main_window import create_window

    theme, _ = resolve_theme(str(config.get("app.theme", "") or ""))

    window = create_window(config, window_state=lambda: None)
    window.resize(1240, 920)

    picker = WindowPicker(enumerator=FakeEnumerator(), config=config)
    picker.resize(900, 560)
    picker.refresh()

    panel = AnswerPanel(config, theme=theme)
    panel.resize(420, 160)
    panel.show_text(SAMPLE_ANSWER)

    toast = Toast(config, theme, on_closed=lambda: None)
    toast.show_text(SAMPLE_ANSWER)
    toast.resize(380, 140)

    return {"main-window": window, "picker": picker, "panel": panel, "toast": toast}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CoachHUD visual gate")
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="rewrite tests/visual/baseline with the surfaces rendered here",
    )
    parser.add_argument(
        "--display",
        action="store_true",
        help="use the running display instead of the offscreen platform",
    )
    args = parser.parse_args(argv)

    if not args.display:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    # Fonts and Qt builds differ between architectures, so a baseline is only compared on
    # the platform and machine it was rendered on. Elsewhere the intrinsic checks still run.
    platform_tag = f"{sys.platform}-{platform_module.machine()}"

    application = _app()
    # The window and the overlays are styled by the application stylesheet.
    from coachhud.theme import resolve_theme
    from coachhud.ui.app import apply_theme

    theme, _ = resolve_theme("visual-studio-dark")
    apply_theme(application, theme)

    config = _config()
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    if args.update_baseline:
        BASELINES.mkdir(parents=True, exist_ok=True)

    failures: list[str] = []
    rendered: dict[str, object] = {}
    for name, widget in _surfaces(config).items():
        image = _grab(widget)
        rendered[name] = image
        path = ARTIFACTS / f"{name}.png"
        image.save(str(path))
        spread = _stddev(image)
        print(
            f"{name}: {image.width()}x{image.height()} saved to {path.relative_to(ROOT)}, stddev {spread:.1f}"
        )
        if spread < MIN_STDDEV:
            failures.append(f"{name}: the surface is blank (stddev {spread:.1f} < {MIN_STDDEV})")
        if image.width() < 200 or image.height() < 100:
            failures.append(f"{name}: unexpected size {image.width()}x{image.height()}")
        widget.deleteLater()

    baseline_dir = BASELINES
    screen = _screen_size()
    for name, image in rendered.items():
        baseline = baseline_dir / f"{name}-{platform_tag}.png"
        if args.update_baseline:
            image.save(str(baseline))
            print(f"{name}: baseline written to {baseline.relative_to(ROOT)}")
            continue
        if not baseline.exists():
            print(f"{name}: no baseline for {platform_tag}, comparison skipped")
            continue
        from PIL import Image

        with Image.open(baseline) as stored:
            if stored.size != (image.width(), image.height()):
                failures.append(
                    _size_mismatch_message(
                        name,
                        (image.width(), image.height()),
                        (stored.size[0], stored.size[1]),
                        screen,
                    )
                )
                continue
        expected = _signature_from_file(baseline)
        difference = sum(
            abs(a - b) for a, b in zip(_signature(image), expected, strict=False)
        ) / len(expected)
        print(f"{name}: baseline difference {difference:.2f} (tolerance {MAX_DIFF})")
        if difference > MAX_DIFF:
            failures.append(f"{name}: differs from the baseline by {difference:.2f}")

    if failures:
        for failure in failures:
            print(f"visual-check: {failure}", file=sys.stderr)
        return 1
    print("visual-check: OK")
    return 0


def _signature_from_file(path: Path) -> list[int]:
    from PIL import Image

    with Image.open(path) as stored:
        small = stored.convert("L").resize(SIGNATURE, Image.Resampling.BOX)
        return list(small.tobytes())


if __name__ == "__main__":
    raise SystemExit(main())
