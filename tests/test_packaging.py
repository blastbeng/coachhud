"""The PyInstaller build: the spec, the icons and the two build scripts.

These are drift guards, not a build: the tree itself is built by
``scripts/build-linux.sh`` / ``scripts/build-exe.ps1`` and smoke-tested there.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image

from coachhud.theme import DEFAULT_THEME_ID, THEMES_DIR, load_theme

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "packaging" / "coachhud.spec"
ICONS = ROOT / "packaging" / "icons"
BUILD_LINUX = ROOT / "scripts" / "build-linux.sh"
BUILD_WINDOWS = ROOT / "scripts" / "build-exe.ps1"
MAKE_ICONS = ROOT / "scripts" / "make-icons.py"


def _load_make_icons() -> ModuleType:
    spec = importlib.util.spec_from_file_location("coachhud_make_icons", MAKE_ICONS)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def spec_text() -> str:
    return SPEC.read_text(encoding="utf-8")


def test_spec_collects_the_package_data_and_sqlite_vec(spec_text: str) -> None:
    assert 'collect_data_files("coachhud")' in spec_text
    # sqlite-vec loads vec0.so from its own folder; without it memory degrades silently.
    assert 'collect_data_files("sqlite_vec")' in spec_text
    assert 'collect_submodules("sqlite_vec")' in spec_text


def test_spec_builds_the_documented_entry_point(spec_text: str) -> None:
    assert '"__main__.py"' in spec_text
    assert 'NAME = "CoachHUD" if sys.platform == "win32" else "coachhud"' in spec_text
    # --doctor, --providers and --mcp must keep printing from a packaged build.
    assert "console=True" in spec_text


def test_spec_carries_the_mcp_transports(spec_text: str) -> None:
    for transport in ("mcp.client.stdio", "mcp.client.sse", "mcp.client.streamable_http"):
        assert transport in spec_text


def test_spec_uses_the_committed_icons(spec_text: str) -> None:
    assert "coachhud.ico" in spec_text
    assert "coachhud.png" in spec_text


def test_png_icon_is_a_256_square() -> None:
    with Image.open(ICONS / "coachhud.png") as image:
        assert image.size == (256, 256)
        assert image.mode == "RGBA"


def test_ico_icon_has_every_windows_size() -> None:
    with Image.open(ICONS / "coachhud.ico") as image:
        assert image.info["sizes"] == {
            (16, 16),
            (24, 24),
            (32, 32),
            (48, 48),
            (64, 64),
            (128, 128),
            (256, 256),
        }


def test_icon_is_painted_with_the_default_theme_tokens() -> None:
    theme = load_theme(DEFAULT_THEME_ID, directory=THEMES_DIR)
    with Image.open(ICONS / "coachhud.png") as image:
        raw = image.convert("RGBA").tobytes()

    pixels = [tuple(raw[index : index + 4]) for index in range(0, len(raw), 4)]

    def rgb(token: str) -> tuple[int, int, int, int]:
        value = theme.color(token).lstrip("#")
        return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16), 255)

    counts: dict[tuple[int, int, int, int], int] = {}
    for pixel in pixels:
        counts[pixel] = counts.get(pixel, 0) + 1

    assert counts.get(rgb("accent"), 0) > 1000
    assert counts.get(rgb("elevated"), 0) > 1000
    # The four reticle ticks are thin, so only a handful of pixels keep the exact colour.
    assert counts.get(rgb("text_muted"), 0) > 20
    # The rounded corners stay transparent instead of a white square.
    assert pixels[0][3] == 0


def test_icon_generator_reads_the_shipped_theme() -> None:
    module = _load_make_icons()
    theme = load_theme(DEFAULT_THEME_ID, directory=THEMES_DIR)
    rendered = module.render(theme)
    assert rendered.size == (module.SIZE, module.SIZE)
    # The committed PNG is what the generator produces: a stale icon means a stale theme.
    with Image.open(ICONS / "coachhud.png") as image:
        assert image.convert("RGBA").tobytes() == rendered.convert("RGBA").tobytes()


def test_linux_build_script_is_executable_and_guarded() -> None:
    text = BUILD_LINUX.read_text(encoding="utf-8")
    assert os.access(BUILD_LINUX, os.X_OK)
    assert "require-venv.py" in text
    assert "packaging/coachhud.spec" in text
    assert "--self-test" in text
    assert "coachhud-linux-x64.tar.gz" in text
    assert "pip install" not in text


def test_windows_build_script_is_guarded() -> None:
    text = BUILD_WINDOWS.read_text(encoding="utf-8")
    assert "require-venv.py" in text
    assert r"packaging\coachhud.spec" in text
    assert "--self-test" in text
    assert "coachhud-win64.zip" in text
    assert "pip install" not in text


def test_build_scripts_use_the_project_environment() -> None:
    for script in (BUILD_LINUX, MAKE_ICONS):
        assert ".venv" in script.read_text(encoding="utf-8")
    assert r".venv\Scripts\python.exe" in BUILD_WINDOWS.read_text(encoding="utf-8")


def test_spec_resolves_the_extension_modules_own_dlls(spec_text: str) -> None:
    # A conda interpreter keeps libffi and sqlite3 in Library\bin, outside the `DLLs`
    # folder the stock hooks look at: the executable then starts and dies with
    # "DLL load failed while importing _ctypes".
    assert "def _windows_private_dlls()" in spec_text
    assert "binaries=_windows_private_dlls()" in spec_text
    for extension in ("_ctypes", "_sqlite3", "_ssl", "_hashlib"):
        assert f'"{extension}"' in spec_text


def test_powershell_scripts_are_ascii() -> None:
    # Windows PowerShell 5.1 decodes a BOM-less .ps1 with the ANSI code page, so one
    # non-ASCII character is a parse error before the script starts — the build script
    # has to run on a box where `pwsh` is not installed yet.
    for script in sorted((ROOT / "scripts").glob("*.ps1")):
        data = script.read_bytes()
        assert all(byte < 0x80 for byte in data), f"{script.name} is not ASCII"


def test_the_compiled_translations_ship_with_the_package() -> None:
    """A .qm that is not package data means the packaged build reads only English."""
    import tomllib

    with (ROOT / "pyproject.toml").open("rb") as handle:
        data = tomllib.load(handle)
    patterns = data["tool"]["setuptools"]["package-data"]["coachhud"]

    assert "i18n/qt/*.qm" in patterns
    spec = (ROOT / "packaging" / "coachhud.spec").read_text(encoding="utf-8")
    assert 'collect_data_files("coachhud")' in spec


def test_the_translation_sources_stay_out_of_the_build() -> None:
    """The `.ts` catalogues are what a translator edits; only the compiled `.qm` ships."""
    spec = (ROOT / "packaging" / "coachhud.spec").read_text(encoding="utf-8")
    assert "_is_runtime_data" in spec
    assert '.endswith(".ts")' in spec and "/i18n/qt/" in spec


def test_the_source_filter_keeps_the_compiled_catalogue() -> None:
    """Exercise the filter itself, not just its presence in the spec text."""

    spec_path = ROOT / "packaging" / "coachhud.spec"
    source = spec_path.read_text(encoding="utf-8")
    definition = source[source.index("def _is_runtime_data(") : source.index("datas = [")]
    namespace: dict[str, object] = {}
    exec(definition, namespace)
    keep = namespace["_is_runtime_data"]
    assert keep(("coachhud/i18n/qt/de-DE.qm", "coachhud/i18n/qt")) is True  # type: ignore[operator]
    assert keep(("coachhud/i18n/qt/de-DE.ts", "coachhud/i18n/qt")) is False  # type: ignore[operator]
    assert keep(("coachhud/i18n/de-DE.json", "coachhud/i18n")) is True  # type: ignore[operator]


PYPROJECT = ROOT / "pyproject.toml"
REQUIREMENTS_DEV = ROOT / "requirements-dev.txt"


def test_the_optional_extras_hold_the_harness_and_live_capture_tools() -> None:
    """`media` and `fast-capture` are extras, never runtime dependencies of the app."""
    import tomllib

    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    extras = project["optional-dependencies"]
    assert any("yt-dlp" in item for item in extras["media"]), (
        "the replay corpus is acquired with yt-dlp, declared once as an extra"
    )
    assert any("PyGObject" in item for item in extras["fast-capture"]), (
        "the Wayland ScreenCast decoder is an optional extra, money-free for everyone else"
    )
    assert any("pytesseract" in item for item in extras["ocr"]), (
        "the local OCR pass is an optional extra, never a runtime requirement"
    )
    assert any("pywayland" in item for item in extras["layer-shell"]), (
        "Wayland layer-shell anchoring is an optional extra, never a runtime requirement"
    )
    runtime = " ".join(project["dependencies"]).lower()
    assert "yt-dlp" not in runtime, "the app never downloads anything"
    assert "pygobject" not in runtime, "live capture stays optional"
    assert "pytesseract" not in runtime, "the vision model still reads the screen without OCR"
    assert "pywayland" not in runtime, "the frameless overlay stays the fallback without it"


def test_the_dev_requirements_install_the_declared_extras() -> None:
    """One install line for the single venv: dev, packaging and the media tooling."""
    assert REQUIREMENTS_DEV.read_text(encoding="utf-8").strip() == "-e .[dev,packaging,media]"


def test_the_media_extra_is_never_imported_by_the_app() -> None:
    """`media` is harness-only: a single import in coachhud/** would ship a downloader."""
    offenders = [
        path.relative_to(ROOT)
        for path in (ROOT / "coachhud").rglob("*.py")
        if "yt_dlp" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
