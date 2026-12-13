# PyInstaller spec: one onedir tree, `CoachHUD` on Windows and `coachhud` elsewhere.
#
# The whole package is collected (catalog TOMLs, themes, prompts, i18n catalogs) and
# so is sqlite-vec, which loads `vec0.so` from its own folder at run time — miss it
# and the memory store silently falls back to a plain table. The console is kept on
# both platforms: `--doctor`, `--providers` and `--mcp` are documented ways to inspect
# a build, and a windowed executable would print them nowhere.
#
#   .venv/bin/python -m PyInstaller --clean --noconfirm packaging/coachhud.spec
#
# Build it through `scripts/build-linux.sh` or `scripts/build-exe.ps1`, which run the
# self-test on the result.

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
NAME = "CoachHUD" if sys.platform == "win32" else "coachhud"
ICONS = ROOT / "packaging" / "icons"

datas = collect_data_files("coachhud") + collect_data_files("sqlite_vec")
hiddenimports = (
    collect_submodules("coachhud")
    + collect_submodules("sqlite_vec")
    # Imported inside functions in mcpclient/session.py, so the static analysis
    # of that module does not reach them on its own.
    + [
        "mcp.client.stdio",
        "mcp.client.sse",
        "mcp.client.streamable_http",
    ]
)

a = Analysis(
    [str(ROOT / "coachhud" / "__main__.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    icon=str(ICONS / "coachhud.ico") if sys.platform == "win32" else str(ICONS / "coachhud.png"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=NAME,
)
