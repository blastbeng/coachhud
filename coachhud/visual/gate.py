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
  writes those baselines, and doing so must be justified in the commit message;
* repeats the whole render once per shipped locale and once for the pseudo-locale
  ``en-XA``, whose strings are 30% longer: a label that only fits because English is
  short is a bug found here and not by a user in Tokyo;
* fails when a character of a shipped catalog paints the missing-glyph box, because a
  locale whose labels are tofu is worse than a locale that does not ship;
* keeps a reference image per surface, locale and platform for ``en``, ``it`` and ``en-XA``
  (``--update-baseline``) and diffs against it, while every other locale is asserted only;
* renders a single language with ``--locale <code>``, which is what the remote level-3 run
  uses for a German or Russian layout check on a real display.

A missing display or missing Qt is a report, not a crash: the step fails with the reason,
because a gate that silently skips is worse than one that says it could not run.
"""

from __future__ import annotations

import argparse
import os
import platform as platform_module
import sys
from pathlib import Path


def repository_root() -> Path:
    """Return the checkout this render belongs to, or the working directory.

    The renderer lives in the package so that the frozen binary can render the same surfaces
    as the checkout: ``CoachHUD.exe --visual-check`` must not be a second implementation. In
    a bundle ``__file__`` points inside the PyInstaller tree, which has no ``pyproject.toml``,
    so artifacts and baselines fall back to the working directory instead of to a path that
    does not exist. Outside a checkout there is no baseline either, so the comparison is
    reported as skipped, which is already the documented behaviour for an unknown platform.
    """
    here = Path(__file__).resolve()
    candidate = here.parents[2] if len(here.parents) > 2 else here.parent
    if (candidate / "pyproject.toml").is_file():
        return candidate
    return Path.cwd()


ROOT = repository_root()
ARTIFACTS = ROOT / "artifacts" / "visual" / "offscreen"
BASELINES = ROOT / "tests" / "visual" / "baseline"

#: A surface with less variation than this is not a rendered window.
MIN_STDDEV = 4.0
#: The committed baseline folder is kept small: one platform tag is 30 images, so a few tags
#: are megabytes and an accidental full dump would grow the repository silently.
MAX_BASELINE_BYTES = 12 * 1024 * 1024
#: Mean absolute difference allowed between a surface and its baseline, per channel.
MAX_DIFF = 8.0
#: The signature is the image resampled to this many levels of grey.
SIGNATURE = (16, 9)

SAMPLE_ANSWER = (
    "Back off to the left, behind the pillar: two enemies are pushing the corridor and you "
    "have no cooldown left.\nWait for the heal to come back, then re-engage from the upper "
    "path."
)

#: What the history surface shows: three stored answers, written into a throwaway file.
#: Fixed timestamps, so the render does not depend on the clock of the machine.
SAMPLE_HISTORY = (
    (
        "Where do I go after the second gate?",
        "After the second gate take the left arch: the corridor behind it is shorter and the "
        "two archers on the right cannot see you from there.",
    ),
    (
        "Which relic should I keep for the next boss?",
        "Keep the one that removes the bleed: the boss applies it on every second attack and "
        "no other relic covers it.",
    ),
    (
        "Is the elite pack worth the risk now?",
        "Not at this health. Clear the small room first and come back with the cooldown ready.",
    ),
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


#: The pseudo-locale check compares at this resolution: a 16x9 signature cannot see a
#: label getting longer, and a label getting longer is the whole point.
PSEUDO_SIGNATURE = (160, 90)
#: Below this mean absolute difference, two renders of the same surface are the same.
PSEUDO_MIN_DIFF = 0.05
#: The locales a baseline is kept for, see ``_baselined_locales()``. Every other shipped
#: locale is asserted (non-blank, sized, no tofu) but never diffed, which keeps
#: `tests/visual/baseline/` small and stable while still proving the layout of a language
#: nobody has a reference image for.
#: A codepoint no font maps: whatever it paints is the "no glyph here" box, and a real
#: character that paints the same bytes is tofu. It is a plane-16 noncharacter, which Unicode
#: reserves precisely so that it never has a glyph — private-use codepoints are a bad choice
#: here, because a coverage font such as Unifont really does draw them.
UNMAPPED_CODEPOINT = "\U0010ffff"
#: Every glyph is drawn on the same canvas, so the tofu box and a real glyph are comparable.
GLYPH_CANVAS = (48, 48)
#: A character every font is expected to have: if this one paints nothing, the platform
#: has no font database and the tofu check cannot mean anything.
_GLYPH_CONTROL = "M"


def _difference(image, other, size: tuple[int, int]) -> float:
    """Return the mean absolute difference between two renders, downsampled."""
    from PIL import Image

    levels = []
    for item in (image, other):
        rgba = _rgba(item)
        pil = Image.frombytes("RGBA", (item.width(), item.height()), rgba).convert("L")
        levels.append(pil.resize(size, Image.Resampling.BOX).tobytes())
    first, second = levels
    return sum(abs(a - b) for a, b in zip(first, second, strict=False)) / max(len(first), 1)


def _signature(image) -> list[int]:
    from PIL import Image

    rgba = _rgba(image)
    pil = Image.frombytes("RGBA", (image.width(), image.height()), rgba).convert("L")
    pil = pil.resize(SIGNATURE, Image.Resampling.BOX)
    return list(pil.tobytes())


#: The temporary folders the local model surface points its managers at; kept alive for
#: the whole run so a manifest written under one is still there when the widget redraws.
_KEEP: list[object] = []


def _local_model_surface(config):
    """Build the local model page over a throwaway data folder with one model in it."""
    import json
    import tempfile

    from coachhud.llamacpp.binary import BinaryManager
    from coachhud.llamacpp.device import Device, DevicesReport
    from coachhud.llamacpp.models import ModelManager
    from coachhud.llamacpp.server import ServerManager
    from coachhud.ui.local_model_page import LocalModelPage

    root = Path(tempfile.mkdtemp(prefix="coachhud-visual-local-"))
    _KEEP.append(root)
    models_dir = root / "models"
    weights = models_dir / "ornith-1.5-9b"
    weights.mkdir(parents=True)
    (weights / "Ornith-1.5-9B-Q4_K_M.gguf").write_bytes(b"GGUF")
    (models_dir / "models.json").write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "id": "ornith-1.5-9b",
                        "repo": "ornith-ai/Ornith-1.5-9B",
                        "files": [{"path": "Ornith-1.5-9B-Q4_K_M.gguf", "bytes": 5 * 1024**3}],
                        "projector": "",
                        "context": 8192,
                        "quant": "Q4_K_M",
                        "installed_at": "2026-01-01T00:00:00",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    devices = DevicesReport(
        devices=(
            Device(index=0, name="NVIDIA GeForce RTX 4090", total_mb=24564, free_mb=21200),
            Device(index=1, name="AMD Radeon RX 7900 XTX", total_mb=24560, free_mb=19800),
        )
    )
    page = LocalModelPage(
        config,
        model_manager_factory=lambda: ModelManager(config, root=models_dir),
        binary_manager_factory=lambda: BinaryManager(config, root=root / "llamacpp"),
        server_manager_factory=lambda: ServerManager(
            config, binary=BinaryManager(config, root=root / "llamacpp"), root=root / "llamacpp"
        ),
        devices_factory=lambda: devices,
    )
    # The dialog shows every page inside a scroll area, so the surface is one too: the
    # rendered size is the window's, not the tallest card's.
    from PySide6.QtWidgets import QFrame, QScrollArea

    page.refresh()
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidget(page)
    scroll.resize(1040, 900)
    return scroll


def _history_surface(config):
    """Build the history panel over a throwaway file holding three stored answers."""
    import tempfile

    from coachhud.delivery.base import Answer
    from coachhud.delivery.history import HistoryStore
    from coachhud.ui.history_panel import HistoryPanel

    root = Path(tempfile.mkdtemp(prefix="coachhud-visual-history-"))
    _KEEP.append(root)
    store = HistoryStore(root / "history.jsonl")
    for index, (question, answer) in enumerate(SAMPLE_HISTORY):
        store.append(
            Answer(
                text=answer,
                question=question,
                game="Practice Game",
                profile="default",
                provider="echo",
                model="echo-1",
                created_at=f"2026-12-1{index}T18:0{index}:00+00:00",
            )
        )
    # The panel takes its language from the surface's configuration, the way the window
    # does: the pseudo-locale run has to reach these labels like every other one.
    from coachhud.i18n import translator

    panel = HistoryPanel(translator(str(config.get("app.language", "en"))), store=store)
    panel.resize(1100, 430)
    panel.list.setCurrentRow(0)
    return panel


def _learned_surface(config):
    """Build the learned panel over a throwaway store holding two facts.

    The panel is where a correction becomes visible, so it renders with a fixed statement,
    a fixed source and a fixed age: the clock is injected, never read.
    """
    import tempfile

    from coachhud.i18n import translator
    from coachhud.memory import FactStore
    from coachhud.ui.learned_panel import LearnedPanel

    root = Path(tempfile.mkdtemp(prefix="coachhud-visual-learned-"))
    _KEEP.append(root)
    store = FactStore(config, path=root / "learning.db", game="Practice Game", clock=lambda: 0.0)
    store.correct_ownership("the four minions", "mine", evidence="the player corrected it")
    store.learn(
        "player.goal:this sitting",
        "clear the second gate without dying",
        scope="game",
        evidence="the player said so",
    )
    panel = LearnedPanel(
        translator(str(config.get("app.language", "en"))),
        store_factory=lambda: store,
    )
    panel.resize(1100, 520)
    panel.refresh()
    panel.table.selectRow(0)
    return panel


class _RenderedVoice:
    """A speaker that stays busy, so the window paints its speaking state.

    The render must not wait for a real voice and must not touch the room: ``speak``
    records the utterance and reports busy until ``stop``. Nothing here is a second
    delivery path — the surface uses the real ``TtsChannel`` and the real window.
    """

    name = "visual"

    def __init__(self) -> None:
        self._busy = False

    def describe(self) -> str:
        return "rendered voice (offline)"

    def speak(self, text: str) -> None:
        self._busy = True

    def stop(self) -> None:
        self._busy = False

    def busy(self) -> bool:
        return self._busy


def _speaking_surface(config):
    """The main window while the voice is speaking: the pill and the Stop button.

    The idle window renders neither, so the only pixels a regression could catch were the
    button's glyphs. The channel here is the real ``TtsChannel`` over a speaker that stays
    busy, and the state is painted by the window's own ``refresh_speech`` — the same call
    the timer makes, so this surface cannot drift from what a user sees.
    """
    import tempfile

    from coachhud.delivery import DeliveryRouter
    from coachhud.delivery.router import TtsChannel
    from coachhud.ui.main_window import create_window

    speaking = _config()
    speaking.set("app.language", config.get("app.language", "en"))
    speaking.set("app.theme", config.get("app.theme", ""))
    speaking.set("delivery.tts_enabled", True)
    root = Path(tempfile.mkdtemp(prefix="coachhud-visual-speaking-"))
    _KEEP.append(root)
    voice = _RenderedVoice()
    delivery = DeliveryRouter(speaking, channels={"tts": TtsChannel(speaking, speaker=voice)})
    window = create_window(
        speaking,
        window_state=lambda: None,
        delivery=delivery,
        path=root / "config.toml",
    )
    window.resize(1240, 920)
    delivery.channel("tts").say(SAMPLE_ANSWER, speaking)
    window.refresh_speech()
    return window


def _surfaces(config):
    """Build every surface with fixed sample content; return name -> widget."""
    from coachhud.capture import FakeEnumerator
    from coachhud.delivery.panel import AnswerPanel
    from coachhud.delivery.toast import Toast
    from coachhud.picker.dialog import WindowPicker
    from coachhud.theme import resolve_theme
    from coachhud.ui.main_window import create_window
    from coachhud.ui.onboarding import INFERENCE, OnboardingWizard

    theme, _ = resolve_theme(str(config.get("app.theme", "") or ""))

    window = create_window(config, window_state=lambda: None)
    window.resize(1240, 920)

    # The two screens that carry the product: the settings dialog with its navigation,
    # and the first-run choice between the bundled model and an external provider.
    settings = window.settings_dialog
    settings.resize(1040, 760)

    onboarding = OnboardingWizard(config, enumerator=lambda: list(FakeEnumerator()))
    onboarding.resize(900, 700)
    onboarding.stack.setCurrentIndex(INFERENCE)
    onboarding._update_buttons()

    picker = WindowPicker(enumerator=FakeEnumerator(), config=config)
    picker.resize(900, 560)
    picker.refresh()

    panel = AnswerPanel(config, theme=theme)
    panel.resize(420, 160)
    panel.show_text(SAMPLE_ANSWER)

    # The toast hands itself to the callback when it closes: a zero-argument lambda raises
    # inside closeEvent, which Qt reports as an override error on stderr.
    toast = Toast(config, theme, on_closed=lambda _toast: None)
    toast.show_text(SAMPLE_ANSWER)
    toast.resize(380, 140)

    return {
        "main-window": window,
        "main-window-speaking": _speaking_surface(config),
        "settings": settings,
        "local-model": _local_model_surface(config),
        "onboarding": onboarding,
        "picker": picker,
        "history": _history_surface(config),
        "learned": _learned_surface(config),
        "panel": panel,
        "toast": toast,
    }


#: The pages the documentation shows, rendered on request with ``--screenshots``: the name of
#: the file in ``docs/assets/screenshots/``, and the settings section it is.
DOC_SCREENSHOTS: dict[str, str] = {
    "settings-model": "provider",
    "settings-theme": "theme",
}

#: The daily screen's documentation image. It is not a settings section, so it lives outside
#: :data:`DOC_SCREENSHOTS`: it is the real main window in the state a player sees right after
#: attaching a window, over a frame drawn from primitives (no real session is photographed).
APP_WINDOW_SCREENSHOT = "app-window"


def _sample_frame():
    """Return the synthetic frame the app-window screenshot shows in its preview.

    Drawn from primitives on purpose: a reproducible file is the only honest way to ship an
    image of the daily window offline, and no gameplay footage belongs in the repository.
    """
    from PIL import Image, ImageDraw

    from coachhud.capture import Frame

    image = Image.new("RGB", (480, 270), (24, 34, 58))
    draw = ImageDraw.Draw(image)
    for y in range(270):
        level = y / 269
        draw.line(
            [(0, y), (480, y)],
            fill=(int(24 + 20 * level), int(34 + 30 * level), int(58 + 20 * level)),
        )
    # A hint of horizon, a road and a glow where a quest marker would be: enough to make the
    # preview legible as a source frame without claiming to be any particular game.
    draw.polygon(
        [(0, 200), (90, 140), (190, 190), (300, 120), (480, 190), (480, 270), (0, 270)],
        fill=(20, 28, 40),
    )
    draw.rectangle([0, 215, 480, 270], fill=(18, 24, 32))
    draw.polygon([(200, 270), (240, 215), (280, 215), (330, 270)], fill=(70, 60, 45))
    draw.polygon([(395, 95), (417, 125), (395, 155), (373, 125)], fill=(255, 196, 64))
    draw.rectangle([238, 178, 254, 215], fill=(70, 130, 200))
    draw.ellipse([240, 165, 252, 179], fill=(230, 200, 170))
    draw.rectangle([16, 16, 168, 32], fill=(60, 20, 20))
    draw.rectangle([16, 16, 118, 32], fill=(196, 60, 60))
    draw.rectangle([16, 38, 128, 48], fill=(30, 55, 30))
    draw.rectangle([16, 38, 92, 48], fill=(90, 190, 120))
    return Frame(image=image, source="sample")


def _render_app_window(folder: Path) -> Path:
    """Render the daily window with a sample attach, an advisory and the coaching bar."""
    import tempfile

    from coachhud.capture import Target
    from coachhud.capture.identity import store_target
    from coachhud.ui.main_window import MainWindow

    config = _config()
    config.set("provider.id", "openai")
    config.set("app.language", "en")
    target = Target(
        handle="fake:4242",
        title="Sample Game",
        process="SampleGame.exe",
        window_class="SampleGame",
        width=1920,
        height=1080,
    )
    frame = _sample_frame()
    store_target(config, target)
    clock = [1000.0]
    root = Path(tempfile.mkdtemp(prefix="coachhud-screenshot-"))
    _KEEP.append(root)
    window = MainWindow(
        config,
        window_state=lambda: target,
        frame_provider=lambda _target: frame,
        coach_probe=lambda: frame,
        trigger_threaded=False,
        trigger_clock=lambda: clock[0],
        path=root / "config.toml",
    )
    window.resize(1500, 900)
    window.refresh_state()
    # A few fixed beats of the policy online make the indicator say "watching" instead of
    # "armed", which is the state the screenshots are meant to show.
    policy = window.trigger.continuous.policy if window.trigger is not None else None
    if policy is not None:
        for step in range(4):
            clock[0] = 1000.0 + step * 4
            policy.observe(frame.image, now=clock[0])
    window.refresh_triggers()
    window.answer.setPlainText(SAMPLE_ANSWER)
    image = _grab(window)
    path = folder / f"{APP_WINDOW_SCREENSHOT}.png"
    image.save(str(path))
    print(f"screenshots: {APP_WINDOW_SCREENSHOT} saved to {path}")
    window.deleteLater()
    return path


def render_screenshots(folder: Path) -> list[Path]:
    """Render the documentation screenshots into ``folder`` and return what was written.

    The brief requires curated images in ``docs/assets/screenshots/`` and forbids a second
    rendering module, so re-shooting them is a flag of this renderer rather than a script of
    its own: the images come from the real settings dialog and the real main window with the
    shipped default configuration, which is the only way a page can show a layout, a palette
    or a control the app really ships.

    The overlay stays a photograph of a real session — the panel over a game cannot be
    staged — so it is not produced here.
    """
    from coachhud.ui.main_window import create_window

    config = _config()
    # The provider page shows the card of the selected provider, and the fake used by the gate
    # is not in the catalog: without this the render would show whatever row happens to be
    # first, which is not what a reader of the page is being shown. OpenAI is the catalog's
    # own example and its endpoint is the shipped default.
    config.set("provider.id", "openai")
    folder.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    window = create_window(config, window_state=lambda: None)
    window.resize(1240, 920)
    dialog = window.settings_dialog
    dialog.resize(1320, 820)
    for name, section in DOC_SCREENSHOTS.items():
        if not dialog.open_section(section):
            print(f"screenshots: the settings dialog has no {section} section", file=sys.stderr)
            continue
        image = _grab(dialog)
        path = folder / f"{name}.png"
        image.save(str(path))
        print(f"screenshots: {name} ({dialog.current_key()}) saved to {path}")
        written.append(path)
    dialog.deleteLater()
    window.deleteLater()
    written.append(_render_app_window(folder))
    return written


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
    parser.add_argument(
        "--out",
        metavar="DIR",
        help="write the PNGs here instead of artifacts/visual/offscreen (the remote run does)",
    )
    parser.add_argument(
        "--locale",
        metavar="CODE",
        help=(
            "render one locale instead of the whole matrix (the pseudo-locale is en-XA); "
            "the remote runs use it for a language-specific pass"
        ),
    )
    parser.add_argument(
        "--screenshots",
        metavar="DIR",
        help=(
            "write the documentation screenshots (the settings pages) into DIR instead of "
            "running the gate: this is how docs/assets/screenshots is re-shot"
        ),
    )
    args = parser.parse_args(argv)
    args.locale = _requested_locale(parser, args.locale)

    global ARTIFACTS
    if args.out:
        ARTIFACTS = Path(args.out).expanduser().resolve()

    if not args.display:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    # Fonts and Qt builds differ between architectures, so a baseline is only compared on
    # the platform and machine it was rendered on. Elsewhere the intrinsic checks still run.
    platform_tag = f"{sys.platform}-{platform_module.machine()}"

    application = _app()
    # The window and the overlays are styled by the application stylesheet.
    from coachhud.theme import resolve_theme
    from coachhud.ui.app import apply_theme

    requested = _config().get("app.theme", "") or ""
    theme, _ = resolve_theme(str(requested))
    apply_theme(application, theme)

    config = _config()
    if args.screenshots:
        written = render_screenshots(Path(args.screenshots).expanduser().resolve())
        if not written:
            print("visual-check: no screenshot was rendered", file=sys.stderr)
            return 1
        print(f"visual-check: {len(written)} screenshot(s) written, the gate did not run")
        return 0
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    if args.update_baseline:
        BASELINES.mkdir(parents=True, exist_ok=True)

    failures: list[str] = []
    per_locale: dict[str, dict[str, object]] = {}
    from coachhud.delivery.qtapp import install_font_fallbacks

    for code in _locales(args.locale):
        per_locale[code] = _render_locale(config, code, failures)
        _assert_no_tofu(code, failures)
    install_font_fallbacks(application, "en")
    _assert_the_pseudo_locale_reached_the_widgets(per_locale, failures, args.locale is None)

    screen = _screen_size()
    counts: dict[str, int] = {"compared": 0, "written": 0, "skipped": 0}
    for code in _baselined_locales():
        for name, image in (per_locale.get(code) or {}).items():
            outcome = _compare_with_baseline(
                code, name, image, platform_tag, screen, args, failures
            )
            counts[outcome] = counts.get(outcome, 0) + 1
    _report_baselines(platform_tag, counts, args)
    problem = _baseline_folder_problem()
    if problem:
        failures.append(problem)

    if failures:
        for failure in failures:
            print(f"visual-check: {failure}", file=sys.stderr)
        return 1
    print("visual-check: OK")
    return 0


def _locales(requested: str | None = None) -> list[str]:
    """Return the locales the gate renders: the shipped ones, then the pseudo-locale.

    With ``requested``, only that one: a language-specific pass is what makes the remote
    level-3 run usable for a German or Russian layout check without rendering seven locales.
    """
    from coachhud.i18n import PSEUDO_LOCALE, available_languages

    every = [*available_languages(), PSEUDO_LOCALE]
    return [requested] if requested else every


def _baselined_locales() -> tuple[str, ...]:
    """Return the locales whose renders are diffed against a stored image."""
    from coachhud.i18n import PSEUDO_LOCALE

    return ("en", "it", PSEUDO_LOCALE)


def _requested_locale(parser: argparse.ArgumentParser, code: str | None) -> str | None:
    """Return the locale ``--locale`` asked for, in the spelling the catalogs use."""
    if not code:
        return None
    known = {locale.casefold(): locale for locale in _locales()}
    if code.casefold() not in known:
        shipped = ", ".join(sorted(known.values()))
        parser.error(f"unknown locale {code!r} (shipped: {shipped})")
    return known[code.casefold()]


def _compare_with_baseline(
    code: str,
    name: str,
    image,
    platform_tag: str,
    screen: tuple[int, int] | None,
    args: argparse.Namespace,
    failures: list[str],
) -> str:
    """Diff one render against ``{surface}-{locale}-{platform}.png``, or write it.

    Returns what happened — ``written``, ``skipped`` or ``compared`` — so the caller can
    state at the end of the run how many images were really diffed. A skip that only ever
    appears as one line among sixty is a comparison nobody notices was missing.
    """
    label = f"{code}/{name}"
    baseline = BASELINES / f"{name}-{code}-{platform_tag}.png"
    if args.update_baseline:
        BASELINES.mkdir(parents=True, exist_ok=True)
        image.save(str(baseline))
        print(f"{label}: baseline written to {baseline.relative_to(ROOT)}")
        return "written"
    if not baseline.exists():
        return "skipped"
    from PIL import Image

    # Baselines are rendered offscreen. On a real display the fonts, the DPI and the font
    # hinting are the machine's, so a mismatch is reported and never failed: level 2 and
    # level 3 are a report, and only the intrinsic checks above are the gate.
    report_only = args.display
    with Image.open(baseline) as stored:
        if stored.size != (image.width(), image.height()):
            message = _size_mismatch_message(
                label, (image.width(), image.height()), (stored.size[0], stored.size[1]), screen
            )
            if report_only:
                print(f"{label}: {message} (a real display, reported not failed)")
            else:
                failures.append(message)
            return "compared"
    expected = _signature_from_file(baseline)
    difference = sum(abs(a - b) for a, b in zip(_signature(image), expected, strict=False)) / len(
        expected
    )
    print(f"{label}: baseline difference {difference:.2f} (tolerance {MAX_DIFF})")
    if difference > MAX_DIFF:
        message = f"{label}: differs from the baseline by {difference:.2f}"
        if report_only:
            print(f"{label}: {message} (a real display, reported not failed)")
        else:
            failures.append(message)
    return "compared"


def _report_baselines(platform_tag: str, counts: dict[str, int], args) -> None:
    """State how many renders were diffed, so a skipped comparison is never silent.

    Baselines are keyed by ``{platform}-{machine}``: a run on a host that has none — the
    Windows one, the Ubuntu x86_64 one, the Xvfb job — compares nothing and passes on the
    intrinsic checks alone. That is correct, and it must be readable in one line instead of
    hidden in sixty.
    """
    total = sum(counts.values())
    if not total:
        return
    if counts.get("written"):
        print(f"visual-check: wrote {counts['written']} baseline image(s) for {platform_tag}")
    if counts.get("compared"):
        print(
            f"visual-check: diffed {counts['compared']} of {total} image(s) against {platform_tag}"
        )
    skipped = counts.get("skipped", 0)
    if skipped:
        print(
            f"visual-check: {skipped} of {total} image(s) have no {platform_tag} baseline, "
            "so they were checked for blankness, contrast and tofu only — no diff ran"
        )
        if args.display:
            print(
                f"visual-check: this host has no {platform_tag} baseline yet: render one with "
                "--update-baseline on the reference desktop and commit it "
                "(docs/development/remote-visual-test.md)"
            )


def _baseline_folder_problem() -> str | None:
    """Return why the committed baseline folder is over budget, or None when it is healthy.

    The folder holds only ``{surface}-{locale}-{tag}.png`` for ``en``, ``it`` and ``en-XA``:
    one extra platform tag multiplies it by 30 images, so an accidental full copy or a
    stray dump would grow the repository silently. Size and cleanliness are a gate, not a
    review note.
    """
    if not BASELINES.is_dir():
        return None
    total = 0
    count = 0
    for path in sorted(BASELINES.rglob("*")):
        if path.is_dir():
            continue
        if path.parent != BASELINES or path.suffix.lower() != ".png":
            return f"tests/visual/baseline holds a stray file: {path.name}"
        total += path.stat().st_size
        count += 1
    if total > MAX_BASELINE_BYTES:
        return (
            f"tests/visual/baseline weighs {total / (1024 * 1024):.1f} MiB, over the "
            f"{MAX_BASELINE_BYTES / (1024 * 1024):.0f} MiB limit ({count} image(s)); keep "
            "only en, it and en-XA per platform tag"
        )
    return None


def _strings_of(code: str) -> dict[str, str]:
    """Return the catalog a locale is read from, pseudo-locale included."""
    from coachhud import i18n

    if code == i18n.PSEUDO_LOCALE:
        return i18n.pseudo_catalog(i18n.load_catalog(i18n.DEFAULT_LANGUAGE))
    return i18n.load_catalog(code)


def _glyph_pixels(char: str) -> bytes:
    """Return the pixels of one character drawn with the application font."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter
    from PySide6.QtWidgets import QApplication

    font = QApplication.font()
    metrics = QFontMetrics(font)
    image = QImage(GLYPH_CANVAS[0], GLYPH_CANVAS[1], QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setFont(font)
    painter.setPen(QColor("black"))
    painter.drawText(QPoint(4, 4 + metrics.ascent()), char)
    painter.end()
    return _rgba(image)


def _assert_no_tofu(code: str, failures: list[str]) -> None:
    """Fail when a character of this locale's catalog paints the missing-glyph box.

    ``QFontMetrics.inFontUcs4`` answers ``True`` for a codepoint no font maps on Qt 6 — the
    fallback machinery answers, not the font — so the check is on pixels: the box an unmapped
    codepoint paints is the reference, and a character that paints the same bytes has no
    glyph. Shipping a locale whose accented or Cyrillic labels are boxes is worse than not
    shipping it.
    """
    strings = _strings_of(code)
    characters = sorted(
        {char for value in strings.values() for char in value if not char.isspace()}
    )
    if not _text_paints():
        # A platform without a font database paints no text at all, so every character
        # would look like a missing glyph. Saying it once is honest; failing every locale
        # is a false red, and skipping in silence is worse than both.
        print(
            f"{code}: the offscreen platform paints no text (no font database), so the "
            "tofu check cannot run here — level 2 and level 3, on a real display, are where "
            "glyphs are proven"
        )
        return
    box = _glyph_pixels(UNMAPPED_CODEPOINT)
    missing = [char for char in characters if _glyph_pixels(char) == box]
    if missing:
        _font_diagnostics(code, missing[0], box)
        shown = " ".join(f"U+{ord(char):04X} {char!r}" for char in missing[:5])
        failures.append(
            f"{code}: {len(missing)} character(s) have no glyph in the interface font: {shown}"
        )
        return
    print(f"{code}: {len(characters)} distinct characters render, no tofu")


def _font_diagnostics(code: str, sample: str, box: bytes) -> None:
    """Print what the platform font database offers when a locale paints tofu.

    A red tofu gate is only actionable with the installed families, their scripts, the
    application font chain and the face that really draws the first missing character: a
    Windows runner differs from a Linux host by fonts and by font database, and guessing
    which of the two is wrong has already cost several runs.
    """
    from PySide6.QtGui import QFont, QFontDatabase, QFontInfo
    from PySide6.QtWidgets import QApplication

    font = QApplication.font()
    families = list(font.families())
    installed = QFontDatabase.families()
    installed_set = set(installed)
    scripts = ("Japanese", "SimplifiedChinese", "TraditionalChinese", "Korean", "Thai")
    print(
        f"visual-check: {code} font family={font.family()!r} "
        f"resolved={QFontInfo(font).family()!r} chain={len(families)} "
        f"installed={len(installed)}"
    )
    print(f"visual-check: {code} chain={families[:24]}")
    print(
        f"visual-check: {code} chain installed={[name for name in families if name in installed_set][:24]}"
    )
    for family in installed:
        systems = [str(system).split(".")[-1] for system in QFontDatabase.writingSystems(family)]
        if any(name in systems for name in scripts) or not systems:
            print(f"visual-check: {code} installed {family!r} systems={systems}")
    painters: list[str] = []
    for family in installed:
        candidate = QFont(font)
        candidate.setFamilies([family])
        QApplication.setFont(candidate)
        if _glyph_pixels(sample) != box:
            painters.append(family)
    QApplication.setFont(font)
    print(f"visual-check: {code} painters for U+{ord(sample):04X}: {painters[:24]}")


def _text_paints() -> bool:
    """Return whether this platform paints text into an image at all.

    It is the control the tofu check needs: a ``QPainter`` with no font database draws
    nothing, and comparing nothing against nothing reports the whole catalog as tofu.
    """
    return _glyph_pixels(_GLYPH_CONTROL) != _glyph_pixels(" ")


def _render_locale(config, code: str, failures: list[str]) -> dict[str, object]:
    """Render every surface in one locale and run the intrinsic checks on it."""
    from PySide6.QtWidgets import QApplication

    from coachhud import i18n
    from coachhud.delivery.qtapp import install_font_fallbacks

    i18n.use(code)
    application = QApplication.instance()
    if application is not None:
        # The Han face that covers Japanese is not the one that covers Simplified Chinese;
        # leading the chain with this locale's script keeps the tofu check on the face the
        # user will actually see.
        install_font_fallbacks(application, code)
    config.set("app.language", code)
    folder = ARTIFACTS / code
    folder.mkdir(parents=True, exist_ok=True)
    images: dict[str, object] = {}
    for name, widget in _surfaces(config).items():
        image = _grab(widget)
        images[name] = image
        path = folder / f"{name}.png"
        image.save(str(path))
        spread = _stddev(image)
        shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        print(
            f"{code}/{name}: {image.width()}x{image.height()} saved to {shown}, stddev {spread:.1f}"
        )
        if spread < MIN_STDDEV:
            failures.append(
                f"{code}/{name}: the surface is blank (stddev {spread:.1f} < {MIN_STDDEV})"
            )
        if image.width() < 200 or image.height() < 100:
            failures.append(f"{code}/{name}: unexpected size {image.width()}x{image.height()}")
        widget.deleteLater()
    i18n.use("en")
    config.set("app.language", "en")
    return images


#: Surfaces whose text comes from the catalog. The panel and the toast render an answer,
#: which is model output and not a translated string, so they are compared elsewhere.
LOCALISED_SURFACES = (
    "main-window",
    "main-window-speaking",
    "settings",
    "local-model",
    "onboarding",
    "picker",
    "history",
    "learned",
)


def _assert_the_pseudo_locale_reached_the_widgets(
    per_locale: dict[str, dict[str, object]], failures: list[str], required: bool = True
) -> None:
    """A pseudo render identical to English means the translator never reached the UI."""
    english = per_locale.get("en") or {}
    pseudo = per_locale.get("en-XA") or {}
    if not english or not pseudo:
        # A --locale run renders one language on purpose: there is nothing to compare.
        if required:
            failures.append("the pseudo-locale did not render, so the layout test proved nothing")
        return
    for name in LOCALISED_SURFACES:
        image = english.get(name)
        if image is None:
            failures.append(f"en/{name}: missing from the render")
            continue
        other = pseudo.get(name)
        if other is None:
            failures.append(f"en-XA/{name}: missing")
            continue
        if (image.width(), image.height()) != (other.width(), other.height()):
            failures.append(f"en-XA/{name}: rendered at a different size than en")
            continue
        difference = _difference(image, other, PSEUDO_SIGNATURE)
        if difference < PSEUDO_MIN_DIFF:
            failures.append(
                f"en-XA/{name}: identical to English (difference {difference:.2f}), so the "
                "pseudo strings never reached the widgets"
            )
        else:
            print(f"en-XA/{name}: differs from English by {difference:.2f}, as it must")


def _signature_from_file(path: Path) -> list[int]:
    from PIL import Image

    with Image.open(path) as stored:
        small = stored.convert("L").resize(SIGNATURE, Image.Resampling.BOX)
        return list(small.tobytes())


if __name__ == "__main__":
    raise SystemExit(main())
