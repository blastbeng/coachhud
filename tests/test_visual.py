"""The visual gate itself: it must render every surface and fail on a blank one.

A gate nobody runs is a promise, not a check: this runs ``scripts/visual-check.py`` the way
``make check`` does and asserts the artefacts are real PNG files of a sensible size.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "visual-check.py"
ARTIFACTS = ROOT / "artifacts" / "visual" / "offscreen"
BASELINE = ROOT / "tests" / "visual" / "baseline"
SURFACES = ("main-window", "picker", "panel", "toast")


def _locales() -> tuple[str, ...]:
    """Return the locales the gate renders: every shipped one, then the pseudo-locale.

    Read from the package rather than written here, so shipping a translation adds it to
    the visual matrix without a second edit nobody remembers to make.
    """
    from coachhud.i18n import PSEUDO_LOCALE, available_languages

    return (*available_languages(), PSEUDO_LOCALE)


LOCALES = _locales()

pytest.importorskip("PySide6")


def test_the_visual_check_renders_every_surface() -> None:
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    completed = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "visual-check: OK" in completed.stdout
    # A callback with the wrong signature raises inside Qt's own dispatch and is printed as
    # an override error: the render is still green, so nothing else would notice.
    assert "Error calling Python override" not in completed.stderr + completed.stdout

    from PIL import Image, ImageStat

    for code in LOCALES:
        for name in SURFACES:
            path = ARTIFACTS / code / f"{name}.png"
            assert path.exists(), f"{code}/{name}"
            with Image.open(path) as image:
                assert image.width >= 200 and image.height >= 80, f"{code}/{name}: {image.size}"
                # Byte size is not a blankness test: a flat dark panel compresses to a few
                # hundred bytes on one platform and a few thousand on another. Pixels are.
                spread = ImageStat.Stat(image.convert("L")).stddev[0]
            assert spread > 3.0, f"{code}/{name} looks blank (stddev {spread:.1f})"


def test_the_script_asserts_contrast_through_the_theme_tests() -> None:
    # The script does not duplicate the token contrast rules: tests/test_theme.py owns them,
    # and this pins the link so a change in one is noticed in the other.
    theme_tests = (ROOT / "tests" / "test_theme.py").read_text(encoding="utf-8")
    assert "contrast(" in theme_tests
    script = SCRIPT.read_text(encoding="utf-8")
    assert "MIN_STDDEV" in script
    assert "MAX_DIFF" in script


def _visual_module():
    """Load scripts/visual-check.py as a module, without running its main()."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("coachhud_visual_check", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_surface_clamped_by_a_small_display_is_reported_as_such() -> None:
    module = _visual_module()
    message = module._size_mismatch_message("main-window", (640, 480), (1240, 920), (640, 480))
    assert "the display is only 640x480" in message
    assert "Xvfb" in message
    assert "do not update the baseline" in message
    assert "--update-baseline if intended" not in message


def test_a_genuine_size_change_still_offers_the_baseline_update() -> None:
    module = _visual_module()
    message = module._size_mismatch_message("main-window", (1100, 900), (1240, 920), (1920, 1080))
    assert message.endswith("rerun with --update-baseline if intended")
    assert "display is only" not in message


def test_locale_renders_one_language_and_never_the_whole_matrix(tmp_path) -> None:
    """The remote level-3 run asks for one language; rendering seven is not what it wants."""
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--locale", "de-DE", "--out", str(tmp_path / "remote")],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    folders = sorted(path.name for path in (tmp_path / "remote").iterdir() if path.is_dir())
    assert folders == ["de-DE"]
    for name in SURFACES:
        assert (tmp_path / "remote" / "de-DE" / f"{name}.png").is_file(), name


def test_an_unknown_locale_is_refused_with_the_list_of_shipped_ones(tmp_path) -> None:
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--locale", "xx-YY", "--out", str(tmp_path / "remote")],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )

    assert completed.returncode != 0
    assert "unknown locale" in completed.stderr
    assert "de-DE" in completed.stderr


def test_the_baselines_are_keyed_by_surface_locale_and_platform() -> None:
    from coachhud.i18n import PSEUDO_LOCALE, available_languages

    baselines = sorted(BASELINE.glob("*.png"))
    assert baselines, "the visual gate has no reference image at all"

    known = {*available_languages(), PSEUDO_LOCALE}
    locales = set()
    for path in baselines:
        # `{surface}-{locale}-{platform_tag}`: a surface name and a platform tag both contain
        # a dash, so the locale is found by name rather than by splitting, and the surface is
        # whatever is left in front of it.
        # `en` is a prefix of `en-XA`, so the longest name that matches is the locale.
        found = max((code for code in known if f"-{code}-" in path.stem), key=len, default=None)
        assert found is not None, path.name
        assert path.stem.split(f"-{found}-")[0], path.name
        locales.add(found)
    # Only three locales are diffed: the others are asserted, never compared, so the
    # baseline folder stays small and a shipped translation does not need a reference image.
    assert locales == {"en", "it", PSEUDO_LOCALE}


def test_a_glyph_no_font_has_is_detected_as_tofu() -> None:
    """The tofu check compares pixels, because `inFontUcs4` answers True for everything."""
    pytest.importorskip("PySide6")
    from coachhud.delivery.qtapp import ensure_app

    application, reason = ensure_app()
    if application is None:  # pragma: no cover - a machine with no Qt runtime
        pytest.skip(reason)
    module = _visual_module()

    if not module._text_paints():
        pytest.skip("this offscreen platform has no font database and paints no text")

    box = module._glyph_pixels(module.UNMAPPED_CODEPOINT)
    assert module._glyph_pixels("A") != box
    # The noncharacters of plane 16 all paint the same box: that is what makes the
    # comparison a test rather than a guess.
    assert module._glyph_pixels("\U0010fffd") == box
    assert module._glyph_pixels("\U0010fffe") == box

    failures: list[str] = []
    module._assert_no_tofu("en", failures)
    assert failures == []

    failures.clear()
    original = module._strings_of
    module._strings_of = lambda code: {"x": "unmapped \U0010fffd glyph"}
    try:
        module._assert_no_tofu("en", failures)
    finally:
        module._strings_of = original
    assert len(failures) == 1
    assert "no glyph" in failures[0]
    assert "U+10FFFD" in failures[0]


def test_a_platform_that_paints_no_text_does_not_accuse_every_locale(monkeypatch, capsys) -> None:
    """A font-less offscreen platform must say so once, not report tofu for 83 characters.

    The Windows offscreen plugin paints no text when the wheel ships no font directory, and
    every character then looks like the missing-glyph box: that red was about the runner, not
    about the catalog. The control character is what tells the two apart.
    """
    pytest.importorskip("PySide6")
    from coachhud.delivery.qtapp import ensure_app

    application, reason = ensure_app()
    if application is None:  # pragma: no cover - a machine with no Qt runtime
        pytest.skip(reason)
    module = _visual_module()

    monkeypatch.setattr(module, "_text_paints", lambda: False)
    failures: list[str] = []
    module._assert_no_tofu("en", failures)

    assert failures == []
    assert "paints no text" in capsys.readouterr().out


def test_out_writes_every_locale_where_it_was_told_to(tmp_path) -> None:
    """The remote run keeps its own folder, so --out is a contract, not a convenience."""
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(tmp_path / "remote")],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    for code in LOCALES:
        for name in SURFACES:
            assert (tmp_path / "remote" / code / f"{name}.png").is_file(), f"{code}/{name}"
    # And the path printed to the operator is the one it used, even outside the checkout.
    assert str(tmp_path / "remote" / "en" / "panel.png") in completed.stdout
