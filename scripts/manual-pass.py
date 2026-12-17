#!/usr/bin/env python3
"""The manual pass, run inside the logged-in session of the LAN host.

``tests/qa/manual.yaml`` lists the things a CI runner structurally cannot prove: a
real desktop with a real DPI, a real window underneath the overlay, real speakers, a
real screen reader, and the compositor's own window sizing. A human can look at each
of them; this driver gathers the machine-checkable evidence from inside the interactive
session (started by ``scripts/visual-remote-win.sh --manual``) so the record is backed
by commands and files rather than by assertion.

It builds the real widgets on the real display, renders them with Qt itself, and
writes one JSON record plus the evidence images into ``--out``. Nothing here touches
the network, the user's real configuration or data directories (temporary
``COACHHUD_HOME`` / ``COACHHUD_CONFIG_HOME``), and nothing is installed.

Each item is one of ``pass``, ``fail`` or ``pending`` with a reason from the shared
PENDING vocabulary (``other-os: down``, ``no game available``). Exit codes: ``0`` when
no item failed (pending allowed), ``1`` when an item failed, ``3`` when there is no
real display or no Qt runtime.

Usage::

    .venv\\Scripts\\python.exe scripts\\manual-pass.py --out artifacts\\manual
    python scripts/manual-pass.py --out artifacts/manual
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_PENDING = 3

ITEM_IDS = (
    "dpi_scaling",
    "overlay_over_a_window",
    "audible_tts",
    "portal_consent",
    "screen_reader",
    "minimum_size",
    "real_gameplay_cadence",
)

SAMPLE_ANSWER = (
    "The marker is behind you: turn left at the arch.\n"
    "Block the next swing instead of dodging — two stamina short."
)


def luminance(color: tuple[int, int, int]) -> float:
    """Return the relative luminance of an sRGB colour (WCAG)."""
    channels = []
    for value in color:
        c = value / 255.0
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    red, green, blue = channels
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
    """Return the WCAG contrast ratio between two sRGB colours."""
    a, b = luminance(first), luminance(second)
    lighter, darker = max(a, b), min(a, b)
    return (lighter + 0.05) / (darker + 0.05)


def parse_hex(value: str) -> tuple[int, int, int]:
    """Parse ``#RRGGBB`` (or ``#RRGGBBAA``) into its RGB channels."""
    text = value.strip().lstrip("#")
    if len(text) < 6:
        raise ValueError(f"not a colour token: {value!r}")
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)


def wav_stats(path: Path) -> dict[str, float]:
    """Return duration and RMS of a 16-bit PCM WAV file."""
    with wave.open(str(path), "rb") as handle:
        frames = handle.getnframes()
        rate = handle.getframerate()
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        raw = handle.readframes(frames)
    if width != 2 or not raw:
        raise ValueError(f"unexpected WAV layout in {path.name} (width={width})")
    samples = memoryview(raw).cast("h")
    total = sum(sample * sample for sample in samples)
    rms = (total / max(len(samples), 1)) ** 0.5
    return {
        "seconds": frames / float(rate or 1),
        "rms": rms,
        "channels": channels,
        "rate": rate,
    }


def _item(item_id: str, state: str, detail: str = "", reason: str = "", **extra: Any) -> dict:
    record: dict[str, Any] = {"id": item_id, "state": state}
    if reason:
        record["reason"] = reason
    if detail:
        record["detail"] = detail
    record.update(extra)
    return record


def isolate() -> Path:
    """Point the app at throwaway directories for the whole process."""
    root = Path(tempfile.mkdtemp(prefix="coachhud-manual-"))
    os.environ["COACHHUD_HOME"] = str(root / "home")
    os.environ["COACHHUD_CONFIG_HOME"] = str(root / "config")
    return root


def _config(locale: str = "en"):
    from coachhud.config import Config

    config = Config.defaults()
    config.set("app.onboarded", True)
    config.set("app.fair_play_ack", True)
    config.set("app.reduced_motion", True)
    config.set("app.language", locale)
    config.set("app.theme", "coachhud-dark")
    config.set("capture.backend", "fake")
    config.set("provider.id", "echo")
    config.set("delivery.tts_backend", "system")
    return config


_APP: Any = None


def _application():
    """Create (once) the QApplication and style it with the default theme."""
    global _APP
    from PySide6.QtWidgets import QApplication

    from coachhud.theme import resolve_theme
    from coachhud.ui.app import apply_theme

    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
        theme, _ = resolve_theme("coachhud-dark")
        apply_theme(_APP, theme)
    return _APP


def _pump(times: int = 3) -> None:
    from PySide6.QtWidgets import QApplication

    for _ in range(times):
        QApplication.processEvents()


def squeezed_controls(root: Any) -> list[str]:
    """Return every visible text control narrower than the text it must draw."""
    from PySide6.QtWidgets import QCheckBox, QLabel, QPushButton, QRadioButton

    problems: list[str] = []
    for kind in (QLabel, QPushButton, QCheckBox, QRadioButton):
        for widget in root.findChildren(kind):
            if not widget.isVisible() or not widget.text():
                continue
            if isinstance(widget, QLabel) and widget.wordWrap():
                continue
            needed = widget.sizeHint().width()
            if widget.width() + 1 < needed:
                problems.append(
                    f"{type(widget).__name__} {widget.text()[:40]!r}: "
                    f"{widget.width()}px for {needed}px of text"
                )
    return problems


def overlapping_controls(root: Any) -> list[str]:
    """Return pairs of visible text controls that overlap inside the same parent."""
    from PySide6.QtWidgets import QCheckBox, QLabel, QPushButton, QRadioButton

    controls = []
    for kind in (QLabel, QPushButton, QCheckBox, QRadioButton):
        for widget in root.findChildren(kind):
            if widget.isVisible() and widget.text():
                controls.append(widget)
    problems: list[str] = []
    for index, first in enumerate(controls):
        for second in controls[index + 1 :]:
            if first.parentWidget() is not second.parentWidget():
                continue
            if first.isAncestorOf(second) or second.isAncestorOf(first):
                continue
            overlap = first.geometry().intersected(second.geometry())
            if (
                overlap.width() > 2
                and overlap.height() > 2
                and overlap.width() * overlap.height() > 16
            ):
                problems.append(
                    f"{first.text()[:30]!r} overlaps {second.text()[:30]!r} "
                    f"({overlap.width()}x{overlap.height()}px)"
                )
    return problems


def shot(widget: Any, path: Path) -> str:
    """Save what Qt paints for ``widget`` (real platform rendering) and return the name."""
    _pump()
    image = widget.grab()
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(str(path))
    return path.name


def run_dpi_child(scale: str, out: Path) -> dict[str, Any]:
    """Build the real surfaces at one QT_SCALE_FACTOR and report layout defects."""
    from PySide6.QtGui import QGuiApplication

    from coachhud.capture import FakeEnumerator
    from coachhud.delivery.panel import AnswerPanel
    from coachhud.picker.dialog import WindowPicker
    from coachhud.ui.main_window import create_window

    _application()
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return {"ok": False, "problems": ["no screen"], "scale": scale}
    available = screen.availableGeometry()
    problems: list[str] = []

    config = _config()
    workdir = Path(tempfile.mkdtemp(prefix=f"coachhud-dpi-{scale}-"))
    window = create_window(config, window_state=lambda: None, path=workdir / "config.toml")
    window.resize(min(1180, available.width()), min(780, available.height()))
    window.show()
    _pump(6)
    problems += [f"main: {p}" for p in squeezed_controls(window)]
    shot(window, out / f"dpi-{scale}-main.png")

    picker = WindowPicker(enumerator=FakeEnumerator(), config=config)
    picker.resize(min(900, available.width()), min(560, available.height()))
    picker.refresh()
    picker.show()
    _pump(4)
    problems += [f"picker: {p}" for p in squeezed_controls(picker)]
    shot(picker, out / f"dpi-{scale}-picker.png")

    panel = AnswerPanel(config)
    rect = panel.show_text(SAMPLE_ANSWER)
    _pump(4)
    margin = int(config.get("delivery.panel_safe_margin", 24))
    expected_right = available.x() + available.width() - margin
    expected_top = available.y() + margin
    if abs((panel.x() + panel.width()) - expected_right) > 2:
        problems.append(f"panel right edge {panel.x() + panel.width()} != {expected_right}")
    if abs(panel.y() - expected_top) > 2:
        problems.append(f"panel top {panel.y()} != {expected_top}")
    if panel.x() < available.x() or panel.y() < available.y():
        problems.append("panel placed outside the screen")
    shot(panel, out / f"dpi-{scale}-panel.png")

    picker.close()
    panel.hide_answer()
    window.close()
    _pump(2)
    shutil.rmtree(workdir, ignore_errors=True)
    return {
        "ok": not problems,
        "scale": scale,
        "device_pixel_ratio": float(screen.devicePixelRatio()),
        "screen": [available.width(), available.height()],
        "panel_rect": [rect.x, rect.y, rect.width, rect.height],
        "problems": problems,
    }


def item_dpi_scaling(out: Path) -> dict:
    """Run the DPI child at 100%, 125% and 150% and collect the three verdicts."""
    results = []
    problems = []
    for scale in ("1.0", "1.25", "1.5"):
        env = os.environ.copy()
        env["QT_SCALE_FACTOR"] = scale
        try:
            completed = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--dpi-child",
                    "--dpi-scale",
                    scale,
                    "--out",
                    str(out),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
        except Exception as exc:  # pragma: no cover - a host without a display will fail here
            problems.append(f"{scale}: {exc}")
            continue
        payload = None
        for line in reversed(completed.stdout.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    payload = None
                break
        if payload is None:
            problems.append(
                f"{scale}: no JSON from child (rc={completed.returncode}): "
                f"{(completed.stderr or completed.stdout).strip()[-200:]}"
            )
            continue
        results.append(payload)
        problems += [f"{scale}: {p}" for p in payload.get("problems", [])]
    evidence = [
        name
        for scale in ("1.0", "1.25", "1.5")
        for name in (
            f"dpi-{scale}-main.png",
            f"dpi-{scale}-picker.png",
            f"dpi-{scale}-panel.png",
        )
    ]
    if problems:
        return _item("dpi_scaling", "fail", "; ".join(problems[:8]), evidence=evidence)
    return _item(
        "dpi_scaling",
        "pass",
        detail="; ".join(
            f"{r['scale']} dpr={r.get('device_pixel_ratio')} screen={r.get('screen')}"
            for r in results
        ),
        evidence=evidence,
        scales=results,
    )


def _notepad_window():
    """Return the maximised synthetic notepad target, or None when it is absent."""
    from coachhud.capture import enumerate_windows

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        for target in enumerate_windows(None):
            if "notepad" in (target.process or "").lower():
                return target
        time.sleep(0.5)
    return None


def item_overlay_over_a_window(out: Path) -> dict:
    """Show the real overlay over the real maximised notepad and inspect the desktop."""
    if sys.platform != "win32":
        return _item("overlay_over_a_window", "pending", reason="other-os: down")
    import ctypes
    from ctypes import wintypes

    from PySide6.QtGui import QGuiApplication, QImage

    from coachhud.delivery.panel import AnswerPanel
    from coachhud.theme import resolve_theme

    user32 = ctypes.windll.user32
    # Handles and HWND_TOPMOST are pointer-sized: without explicit argtypes ctypes
    # narrows them to 32-bit ints and -1 is no longer HWND_TOPMOST, so the window
    # never rises and the call silently fails.
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    SW_MAXIMIZE = 3
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_LAYERED = 0x00080000
    WS_EX_NOACTIVATE = 0x08000000

    _application()
    target = _notepad_window()
    if target is None:
        return _item(
            "overlay_over_a_window",
            "fail",
            "the synthetic notepad window is not open in the interactive session",
        )
    try:
        hwnd = int(str(target.handle).split(":", 1)[1])
    except (IndexError, ValueError):
        return _item("overlay_over_a_window", "fail", f"unreadable handle {target.handle!r}")

    HWND_TOPMOST = ctypes.c_void_p(-1).value
    HWND_NOTOPMOST = ctypes.c_void_p(-2).value
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040

    # Raise the synthetic window above whatever is on the logged-in desktop without
    # activating it: the host's foreground belongs to the user, and the app never
    # foregrounds a window. The overlay is then shown over this real window.
    user32.ShowWindow(hwnd, SW_MAXIMIZE)
    raised = bool(
        user32.SetWindowPos(
            hwnd,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
    )
    time.sleep(0.6)
    before = int(user32.GetForegroundWindow() or 0)

    config = _config()
    theme, _ = resolve_theme("coachhud-dark")
    panel = AnswerPanel(config, theme=theme)
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        user32.SetWindowPos(
            hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
        )
        return _item("overlay_over_a_window", "fail", "no primary screen")

    try:
        background = screen.grabWindow(0).toImage()
        panel.show_text(SAMPLE_ANSWER)
        _pump(5)
        time.sleep(0.5)

        problems: list[str] = []
        if not raised:
            problems.append(
                "the synthetic notepad window could not be raised (SetWindowPos failed)"
            )
        after = int(user32.GetForegroundWindow() or 0)
        if after != before:
            problems.append(
                f"focus moved: foreground {before} -> {after} after showing the overlay"
            )

        panel_hwnd = int(panel.winId())
        ex_style = user32.GetWindowLongPtrW(panel_hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
        for flag, name in (
            (WS_EX_TRANSPARENT, "WS_EX_TRANSPARENT (click-through)"),
            (WS_EX_NOACTIVATE, "WS_EX_NOACTIVATE"),
            (WS_EX_LAYERED, "WS_EX_LAYERED"),
            (WS_EX_TOOLWINDOW, "WS_EX_TOOLWINDOW"),
        ):
            if not ex_style & flag:
                problems.append(f"missing {name}")

        rect = panel.geometry()
        grabs: list[QImage] = []
        for index in range(3):
            grabbed = screen.grabWindow(0).toImage()
            grabs.append(grabbed)
            if index == 0:
                grabbed.save(str(out / "overlay-bright.png"))
            if index < 2:
                time.sleep(0.25)
        panel_grabs: list[QImage] = []
        for index in range(2):
            panel_grabs.append(panel.grab().toImage())
            if index == 0:
                time.sleep(0.25)

        def _rect_pixels(image: QImage) -> list[tuple[int, int, int]]:
            colors: list[tuple[int, int, int]] = []
            x0 = max(0, rect.x())
            y0 = max(0, rect.y())
            x1 = min(image.width(), rect.x() + rect.width())
            y1 = min(image.height(), rect.y() + rect.height())
            dpr = image.devicePixelRatio() or 1.0
            for py in range(int(y0 * dpr), int(y1 * dpr), max(1, int(6 * dpr))):
                for px in range(int(x0 * dpr), int(x1 * dpr), max(1, int(6 * dpr))):
                    color = image.pixelColor(px, py)
                    colors.append((color.red(), color.green(), color.blue()))
            return colors

        samples = _rect_pixels(grabs[0])
        if not samples:
            return _item(
                "overlay_over_a_window", "fail", "the screen grab has no pixels in the panel"
            )
        scene_samples = _rect_pixels(background) or [(0, 0, 0)]

        def _dominant(colors: list[tuple[int, int, int]]) -> tuple[int, int, int]:
            buckets: dict[tuple[int, int, int], int] = {}
            for color in colors:
                key = (color[0] // 8 * 8, color[1] // 8 * 8, color[2] // 8 * 8)
                buckets[key] = buckets.get(key, 0) + 1
            return max(buckets.items(), key=lambda pair: pair[1])[0]

        panel_bg = _dominant(samples)
        scene = _dominant(scene_samples)
        text_color = parse_hex(theme.color("text_strong"))
        ratio = contrast_ratio(text_color, panel_bg)
        if ratio < 4.5:
            problems.append(f"overlay text contrast {ratio:.2f} < 4.5 over {panel_bg}")

        # The panel is translucent by design, so its legibility over the worst case — a
        # fully white scene — is the surface blended at the configured opacity.
        surface = parse_hex(theme.color("surface"))
        opacity = float(config.get("delivery.panel_opacity", 0.85))
        bright_bg = tuple(round(255 * (1 - opacity) + surface[i] * opacity) for i in range(3))
        bright_ratio = contrast_ratio(text_color, bright_bg)
        if bright_ratio < 4.5:
            problems.append(f"overlay text over a bright scene {bright_ratio:.2f} < 4.5")

        def _diff_fraction(first: QImage, second: QImage) -> float:
            a = _rect_pixels(first)
            b = _rect_pixels(second)
            if not a or len(a) != len(b):
                return 1.0
            changed = sum(
                1
                for left, right in zip(a, b, strict=False)
                if max(abs(left[i] - right[i]) for i in range(3)) > 12
            )
            return changed / len(a)

        def _image_diff(first: QImage, second: QImage) -> float:
            if first.size() != second.size():
                return 1.0
            step = max(1, int(4 * (first.devicePixelRatio() or 1.0)))
            total = changed = 0
            for py in range(0, first.height(), step):
                for px in range(0, first.width(), step):
                    left = first.pixelColor(px, py)
                    right = second.pixelColor(px, py)
                    total += 1
                    if (
                        max(
                            abs(left.red() - right.red()),
                            abs(left.green() - right.green()),
                            abs(left.blue() - right.blue()),
                        )
                        > 12
                    ):
                        changed += 1
            return changed / total if total else 1.0

        flicker = _diff_fraction(grabs[1], grabs[2])
        if flicker > 0.01:
            problems.append(f"panel flicker: {flicker:.1%} of sampled screen pixels changed")
        render_flicker = _image_diff(panel_grabs[0], panel_grabs[1])
        if render_flicker > 0.01:
            problems.append(f"panel render flicker: {render_flicker:.1%} of pixels changed")

        ex_style_name = f"0x{ex_style & 0xFFFFFFFF:08X}"
        panel.hide_answer()
        _pump(2)
        evidence = ["overlay-bright.png"]
        if problems:
            return _item("overlay_over_a_window", "fail", "; ".join(problems), evidence=evidence)
        return _item(
            "overlay_over_a_window",
            "pass",
            detail=(
                f"focus untouched (hwnd {before}); notepad hwnd {hwnd}; exstyle {ex_style_name}; "
                f"contrast {ratio:.2f}:1 over {panel_bg}; bright-scene contrast {bright_ratio:.2f}:1 "
                f"over {bright_bg}; scene {scene}; flicker screen {flicker:.2%}, "
                f"render {render_flicker:.2%}"
            ),
            evidence=evidence,
            contrast=round(ratio, 2),
            bright_contrast=round(bright_ratio, 2),
            flicker=round(flicker, 5),
            render_flicker=round(render_flicker, 5),
        )
    finally:
        panel.hide_answer()
        _pump(2)
        user32.SetWindowPos(
            hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
        )


def _synthesise_wav(locale: str, wav_path: Path, text: str) -> tuple[int, str]:
    """Render one SAPI utterance to a WAV file in the logged-in session."""
    script = (
        "$ErrorActionPreference='Stop';"
        "Add-Type -AssemblyName System.Speech;"
        "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "try { $s.SelectVoiceByHints("
        "[System.Speech.Synthesis.VoiceGender]::NotSet,"
        "[System.Speech.Synthesis.VoiceAge]::NotSet, 0,"
        f"[System.Globalization.CultureInfo]::new('{locale}')) }} catch {{ }};"
        "$name=$s.Voice.Name;"
        f"$s.SetOutputToWaveFile('{str(wav_path).replace(chr(39), chr(39) * 2)}');"
        f"$s.Speak('{text.replace(chr(39), chr(39) * 2)}');"
        "$s.Dispose();"
        "Write-Output ('voice=' + $name)"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    return completed.returncode, (completed.stdout + completed.stderr).strip()


def item_audible_tts(out: Path) -> dict:
    """Prove the system voice synthesises non-silent audio and mute is instant."""
    if sys.platform != "win32":
        return _item("audible_tts", "pending", reason="other-os: down")
    from coachhud.delivery.tts import create_speaker

    problems: list[str] = []
    evidence: list[str] = []
    stats: dict[str, Any] = {}
    text = (
        "The marker is behind you. Turn left at the arch, then take the stairs. "
        "Block the next swing instead of dodging."
    )
    for locale in ("it-IT", "en-US"):
        wav_path = out / f"tts-{locale}.wav"
        rc, output = _synthesise_wav(locale, wav_path, text)
        if rc != 0 or not wav_path.exists():
            problems.append(f"{locale}: SAPI synthesis failed ({output[-160:]})")
            continue
        try:
            measured = wav_stats(wav_path)
        except Exception as exc:
            problems.append(f"{locale}: unreadable WAV: {exc}")
            continue
        stats[locale] = {**measured, "voice": output.split("voice=")[-1].strip()}
        if measured["seconds"] < 0.5:
            problems.append(f"{locale}: WAV only {measured['seconds']:.2f}s")
        if measured["rms"] < 40:
            problems.append(f"{locale}: WAV is silent (rms {measured['rms']:.1f})")
        evidence.append(wav_path.name)

    config = _config()
    speaker = create_speaker(config, "en-US")
    started = time.monotonic()
    speaker.speak(text + " " + text)
    time.sleep(0.6)
    was_busy = speaker.busy()
    if not was_busy:
        problems.append("the system speaker was not busy 0.6s after speak()")
    before_stop = time.monotonic()
    speaker.stop()
    deadline = time.monotonic() + 2.0
    while speaker.busy() and time.monotonic() < deadline:
        time.sleep(0.01)
    stop_ms = (time.monotonic() - before_stop) * 1000
    if speaker.busy():
        problems.append("the speaker was still busy 2s after stop()")
    if stop_ms > 500:
        problems.append(f"stop() took {stop_ms:.0f}ms, not instant")

    detail = (
        "SAPI WAV: "
        + "; ".join(
            f"{loc} {val['seconds']:.2f}s rms={val['rms']:.0f} voice={val['voice']}"
            for loc, val in stats.items()
        )
        + f"; system speaker busy={was_busy}, muted in {stop_ms:.0f}ms "
        + f"(spoken from {started:.0f} monotonic)"
    )
    if problems:
        return _item("audible_tts", "fail", "; ".join(problems), evidence=evidence)
    return _item(
        "audible_tts",
        "pass",
        detail=detail,
        evidence=evidence,
        stop_ms=round(stop_ms, 1),
        voices=stats,
    )


def _uia_script(path: Path) -> None:
    # Ask for this process's top-level windows first: a Descendants search from the
    # desktop root walks every window on the machine and times out on a real desktop.
    # The tree is written to a file instead of stdout: a deep Qt tree is larger than the
    # pipe buffer and PowerShell would block writing it while the caller waits for exit.
    path.write_text(
        """
param([int]$ProcessId, [string]$OutPath)
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement
$cond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ProcessIdProperty, $ProcessId)
$windows = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $cond)
$out = @()
foreach ($w in $windows) {
    try {
        $name = $w.Current.Name
        if ($name) {
            $out += [pscustomobject]@{
                name = $name
                type = $w.Current.ControlType.ProgrammaticName
                focusable = [bool]$w.Current.IsKeyboardFocusable
                enabled = [bool]$w.Current.IsEnabled
            }
        }
    } catch { }
    $desc = @()
    try {
        $desc = $w.FindAll(
            [System.Windows.Automation.TreeScope]::Descendants,
            [System.Windows.Automation.Condition]::TrueCondition)
    } catch { }
    foreach ($e in $desc) {
        try {
            $name = $e.Current.Name
            if ($name) {
                $out += [pscustomobject]@{
                    name = $name
                    type = $e.Current.ControlType.ProgrammaticName
                    focusable = [bool]$e.Current.IsKeyboardFocusable
                    enabled = [bool]$e.Current.IsEnabled
                }
            }
        } catch { }
    }
}
if ($out.Count -eq 0) {
    $json = '[]'
} else {
    $json = $out | ConvertTo-Json -Compress
}
[System.IO.File]::WriteAllText($OutPath, $json, [System.Text.Encoding]::UTF8)
""".lstrip(),
        encoding="utf-8",
    )


def item_screen_reader(out: Path) -> dict:
    """Ask Windows UI Automation what the main window and settings expose."""
    if sys.platform != "win32":
        return _item("screen_reader", "pending", reason="other-os: down")
    from coachhud.i18n import translator as make_translator
    from coachhud.ui.main_window import create_window

    _application()
    config = _config()
    workdir = Path(tempfile.mkdtemp(prefix="coachhud-uia-"))
    translator = make_translator("en")
    window = create_window(config, window_state=lambda: None, path=workdir / "config.toml")
    window.resize(1180, 780)
    window.show()
    settings = window.settings_dialog
    settings.show()
    settings.raise_()
    _pump(6)
    time.sleep(0.4)
    evidence = [
        shot(window, out / "screen-reader-main.png"),
        shot(settings, out / "screen-reader-settings.png"),
    ]

    script = out / "_uia.ps1"
    result_path = out / "_uia.json"
    log_path = out / "_uia.log"
    _uia_script(script)
    result_path.unlink(missing_ok=True)
    log_path.unlink(missing_ok=True)
    try:
        # UIA talks to the window synchronously and one property read is one cross-process
        # round trip: the Qt event loop has to keep pumping at a short interval while
        # PowerShell walks the tree, or every read waits for the next pump tick.
        with log_path.open("w", encoding="utf-8", errors="replace") as sink:
            process = subprocess.Popen(
                [
                    "powershell",
                    "-STA",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script),
                    "-ProcessId",
                    str(os.getpid()),
                    "-OutPath",
                    str(result_path),
                ],
                stdout=sink,
                stderr=subprocess.STDOUT,
            )
            deadline = time.monotonic() + 90
            while process.poll() is None and time.monotonic() < deadline:
                _pump(1)
                time.sleep(0.002)
            timed_out = process.poll() is None
            if timed_out:
                process.kill()
            process.wait(timeout=10)
        if timed_out:
            entries = []
            completed_err = "the UIA query did not finish in 90s"
        else:
            completed_err = ""
            if process.returncode != 0:
                log = log_path.read_text(encoding="utf-8", errors="replace").strip()
                completed_err = (log or f"powershell exit {process.returncode}")[:300]
            raw = (
                result_path.read_text(encoding="utf-8-sig").strip() if result_path.exists() else ""
            )
            entries = json.loads(raw) if raw else []
            if isinstance(entries, dict):
                entries = [entries]
    except Exception as exc:
        entries = []
        completed_err = f"{exc}"
    finally:
        script.unlink(missing_ok=True)
        result_path.unlink(missing_ok=True)
        log_path.unlink(missing_ok=True)
        settings.close()
        window.close()
        _pump(2)
        shutil.rmtree(workdir, ignore_errors=True)

    named = [entry for entry in entries if entry.get("name")]
    focusable_named = [entry for entry in named if entry.get("focusable")]
    names = {entry["name"] for entry in named}
    expected = {
        translator.text("window.frame"),
        translator.text("ask.question"),
        translator.text("settings.title"),
    }
    missing = sorted(expected - names)
    problems: list[str] = []
    if completed_err:
        problems.append(f"UIA error: {completed_err[:160]}")
    if len(named) < 15:
        problems.append(f"only {len(named)} named controls exposed to UIA")
    if len(focusable_named) < 5:
        problems.append(f"only {len(focusable_named)} focusable named controls")
    if missing:
        problems.append(f"accessible names missing from UIA: {missing}")

    (out / "uia-tree.json").write_text(json.dumps(entries, indent=2), encoding="utf-8")
    evidence.append("uia-tree.json")
    if problems:
        return _item("screen_reader", "fail", "; ".join(problems), evidence=evidence)
    return _item(
        "screen_reader",
        "pass",
        detail=(
            f"{len(named)} named controls, {len(focusable_named)} keyboard focusable, "
            f"expected names present"
        ),
        evidence=evidence,
        named_controls=len(named),
        focusable_controls=len(focusable_named),
    )


def item_minimum_size(out: Path) -> dict:
    """Shrink the main window and every settings page to the minimum and back."""
    from PySide6.QtWidgets import QScrollArea

    from coachhud.ui.main_window import create_window
    from coachhud.ui.sections import SECTION_KEYS

    _application()
    config = _config()
    workdir = Path(tempfile.mkdtemp(prefix="coachhud-min-"))
    window = create_window(config, window_state=lambda: None, path=workdir / "config.toml")
    window.resize(1180, 780)
    window.show()
    _pump(6)

    problems: list[str] = []
    evidence: list[str] = []
    started_size = (window.width(), window.height())
    window.resize(window.minimumSize())
    _pump(5)
    problems += [f"main@min: {p}" for p in squeezed_controls(window)]
    problems += [f"main@min: {p}" for p in overlapping_controls(window)]
    evidence.append(shot(window, out / "minimum-main.png"))
    minimum_size = (window.width(), window.height())

    window.resize(started_size[0], started_size[1])
    _pump(5)
    problems += [f"main@restored: {p}" for p in squeezed_controls(window)]
    problems += [f"main@restored: {p}" for p in overlapping_controls(window)]
    evidence.append(shot(window, out / "minimum-main-restored.png"))

    settings = window.settings_dialog
    settings.show()
    settings.resize(settings.minimumSize())
    _pump(4)
    for key in SECTION_KEYS:
        if not settings.open_section(key):
            problems.append(f"settings: page {key!r} cannot be opened")
            continue
        _pump(4)
        page = settings.stack.currentWidget()
        if isinstance(page, QScrollArea):
            sideways = page.horizontalScrollBar().maximum()
            if sideways > 0:
                problems.append(f"settings/{key}: scrolls sideways by {sideways}px at minimum")
            content = page.widget()
            if content is not None:
                problems += [f"settings/{key}: {p}" for p in squeezed_controls(content)]
                problems += [f"settings/{key}: {p}" for p in overlapping_controls(content)]
        evidence.append(shot(settings, out / f"minimum-settings-{key}.png"))

    settings.close()
    window.close()
    _pump(2)
    shutil.rmtree(workdir, ignore_errors=True)
    if problems:
        return _item("minimum_size", "fail", "; ".join(problems[:10]), evidence=evidence)
    return _item(
        "minimum_size",
        "pass",
        detail=(
            f"main min {minimum_size}, restored {started_size}, "
            f"{len(SECTION_KEYS)} settings pages clean"
        ),
        evidence=evidence,
    )


def item_portal_consent() -> dict:
    """The Wayland portal check is Linux-only; on Windows the reason is the other OS."""
    if sys.platform == "win32":
        return _item("portal_consent", "pending", reason="other-os: down")
    return _item("portal_consent", "pending", reason="other-os: down")


def item_real_gameplay_cadence() -> dict:
    """No game is attached in this harness round: the shared reason is no game."""
    return _item("real_gameplay_cadence", "pending", reason="no game available")


def _run_item(fn, *args) -> dict:
    try:
        return fn(*args)
    except Exception:
        return _item(
            fn.__name__.replace("item_", ""),
            "fail",
            traceback.format_exc(limit=4).strip().splitlines()[-1],
            traceback=traceback.format_exc(limit=6),
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "manual")
    parser.add_argument("--dpi-child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--dpi-scale", default="1.0", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    isolation = isolate()
    out = args.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)

    # Accessibility is what Windows UI Automation reads: set before QApplication.
    os.environ["QT_ACCESSIBILITY"] = "1"
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")

    if args.dpi_child:
        try:
            result = run_dpi_child(args.dpi_scale, out)
        finally:
            shutil.rmtree(isolation, ignore_errors=True)
        print(json.dumps(result))
        return EXIT_OK if result.get("ok") else EXIT_ERROR

    try:
        from PySide6.QtGui import QGuiApplication
    except ImportError as exc:
        print(f"manual-pass: Qt runtime unavailable: {exc}", file=sys.stderr)
        shutil.rmtree(isolation, ignore_errors=True)
        return EXIT_PENDING

    _application()
    platform_name = QGuiApplication.platformName()
    if platform_name == "offscreen":
        print("manual-pass: no real display (off screen platform)", file=sys.stderr)
        shutil.rmtree(isolation, ignore_errors=True)
        return EXIT_PENDING

    items = [
        _run_item(item_dpi_scaling, out),
        _run_item(item_overlay_over_a_window, out),
        _run_item(item_audible_tts, out),
        _run_item(item_portal_consent),
        _run_item(item_screen_reader, out),
        _run_item(item_minimum_size, out),
        _run_item(item_real_gameplay_cadence),
    ]

    screen = QGuiApplication.primaryScreen()
    report = {
        "host": f"{sys.platform}-{platform.machine()}",
        "date": _dt.date.today().isoformat(),
        "platform": platform_name,
        "screen": ([screen.geometry().width(), screen.geometry().height()] if screen else []),
        "device_pixel_ratio": float(screen.devicePixelRatio()) if screen else 0.0,
        "items": items,
    }
    (out / "manual-pass.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    passed = sum(1 for item in items if item["state"] == "pass")
    pending = sum(1 for item in items if item["state"] == "pending")
    failed = sum(1 for item in items if item["state"] == "fail")
    for item in items:
        suffix = f" [{item['reason']}]" if item.get("reason") else ""
        if item.get("detail"):
            suffix += f" {item['detail']}"
        print(f"manual-pass: {item['id']}: {item['state'].upper()}{suffix}")
    print(f"manual-pass: {passed} pass, {pending} pending, {failed} fail")
    shutil.rmtree(isolation, ignore_errors=True)
    return EXIT_OK if failed == 0 else EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
