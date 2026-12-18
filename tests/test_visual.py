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
GATE = ROOT / "coachhud" / "visual" / "gate.py"
ARTIFACTS = ROOT / "artifacts" / "visual" / "offscreen"
BASELINE = ROOT / "tests" / "visual" / "baseline"
SURFACES = ("main-window", "main-window-speaking", "picker", "panel", "toast")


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
        encoding="utf-8",
        errors="replace",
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


def test_the_gate_asserts_contrast_through_the_theme_tests() -> None:
    # The gate does not duplicate the token contrast rules: tests/test_theme.py owns them,
    # and this pins the link so a change in one is noticed in the other.
    theme_tests = (ROOT / "tests" / "test_theme.py").read_text(encoding="utf-8")
    assert "contrast(" in theme_tests
    renderer = GATE.read_text(encoding="utf-8")
    assert "MIN_STDDEV" in renderer
    assert "MAX_DIFF" in renderer


def test_the_script_is_a_shim_and_the_renderer_lives_in_the_package() -> None:
    """One renderer, two front doors: the checkout script and the packaged binary.

    The frozen build has no ``scripts/`` tree, so the surfaces, the baselines and the tofu
    check must be importable from the package; a second copy in the shim would drift.
    """
    script = SCRIPT.read_text(encoding="utf-8")
    assert "from coachhud.visual import main" in script
    assert "MIN_STDDEV" not in script
    assert "MAX_DIFF" not in script
    assert len(script.splitlines()) < 40
    assert GATE.is_file()


def _visual_module():
    """Return the renderer module, without running its main()."""
    from coachhud import visual

    return visual.gate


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
        encoding="utf-8",
        errors="replace",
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
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=300,
    )

    assert completed.returncode != 0
    assert "unknown locale" in completed.stderr
    assert "de-DE" in completed.stderr


def test_the_speaking_surface_paints_the_pill_and_the_stop_button() -> None:
    """The idle window renders neither, so a header regression had nothing to catch it."""
    pytest.importorskip("PySide6")
    from PIL import Image, ImageChops

    idle = ARTIFACTS / "en" / "main-window.png"
    speaking = ARTIFACTS / "en" / "main-window-speaking.png"
    if not idle.exists() or not speaking.exists():
        pytest.skip("the render has not run in this checkout")
    with Image.open(idle) as first, Image.open(speaking) as second:
        assert first.size == second.size, "the two windows are the same window"
        changed = ImageChops.difference(first.convert("RGB"), second.convert("RGB")).getbbox()
    assert changed is not None, "the speaking state painted nothing: the pill is missing"
    # The pill and the Stop button sit in the answer header, in the top band of the card.
    left, top, right, bottom = changed
    assert top < 200, f"the change is not in the header: {changed}"
    assert right - left < 400 and bottom - top < 80, f"the change is too large: {changed}"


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


def test_the_baseline_folder_stays_small_and_clean() -> None:
    """One platform tag is already 30 images: the committed set must not grow silently."""
    from coachhud.visual.gate import MAX_BASELINE_BYTES

    files = [path for path in BASELINE.rglob("*") if path.is_file()]
    assert files
    assert all(path.parent == BASELINE and path.suffix == ".png" for path in files)
    total = sum(path.stat().st_size for path in files)
    assert total <= MAX_BASELINE_BYTES, f"tests/visual/baseline weighs {total} bytes"


def test_the_baseline_size_check_refuses_a_stray_file_or_bloat(tmp_path, monkeypatch) -> None:
    module = _visual_module()
    folder = tmp_path / "baseline"
    folder.mkdir()
    (folder / "main-window-en-linux-aarch64.png").write_bytes(b"xx")
    monkeypatch.setattr(module, "BASELINES", folder)
    assert module._baseline_folder_problem() is None
    (folder / "notes.txt").write_text("stray")
    assert "stray file" in module._baseline_folder_problem()
    (folder / "notes.txt").unlink()
    monkeypatch.setattr(module, "MAX_BASELINE_BYTES", 1)
    assert "limit" in module._baseline_folder_problem()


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
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=300,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    for code in LOCALES:
        for name in SURFACES:
            assert (tmp_path / "remote" / code / f"{name}.png").is_file(), f"{code}/{name}"
    # And the path printed to the operator is the one it used, even outside the checkout.
    assert str(tmp_path / "remote" / "en" / "panel.png") in completed.stdout


def test_the_packaged_build_reaches_the_same_renderer(tmp_path) -> None:
    """`coachhud --visual-check` renders the surfaces a frozen tree has to draw."""
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    out = tmp_path / "binary"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "coachhud",
            "--visual-check",
            "--visual-locale",
            "en",
            "--visual-out",
            str(out),
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=300,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "visual-check: OK" in completed.stdout
    for name in SURFACES:
        assert (out / "en" / f"{name}.png").is_file(), name


def test_a_run_with_no_baseline_says_so_instead_of_skipping_silently(capsys) -> None:
    """Level 3 on a host without baselines compares nothing: the run must admit it."""
    module = _visual_module()
    args = type("Args", (), {"display": True})()
    module._report_baselines("win32-AMD64", {"compared": 0, "written": 0, "skipped": 30}, args)
    printed = capsys.readouterr().out
    assert "30 of 30 image(s) have no win32-AMD64 baseline" in printed
    assert "no diff ran" in printed
    assert "--update-baseline" in printed
    assert "docs/development/remote-visual-test.md" in printed
    assert "diffed" not in printed


def test_a_run_that_diffed_says_how_many(capsys) -> None:
    """The offscreen gate on the reference host reports its real number, not the skip."""
    module = _visual_module()
    args = type("Args", (), {"display": False})()
    module._report_baselines("linux-aarch64", {"compared": 30, "written": 0, "skipped": 0}, args)
    printed = capsys.readouterr().out
    assert "diffed 30 of 30 image(s) against linux-aarch64" in printed
    assert "no diff ran" not in printed


def test_a_visual_option_without_the_flag_is_a_usage_error() -> None:
    """`--visual-out` alone must not start a render the caller did not ask for."""
    from coachhud.cli import EXIT_USAGE, main

    assert main(["--visual-locale", "en"]) == EXIT_USAGE


def test_a_tree_without_pyproject_anchors_the_artifacts_to_the_working_directory(
    tmp_path, monkeypatch
) -> None:
    """In a frozen build `__file__` is inside the bundle: artifacts follow the process."""
    from coachhud.visual import gate

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gate, "__file__", str(tmp_path / "bundle" / "visual" / "gate.py"))
    assert gate.repository_root() == tmp_path
