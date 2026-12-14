# PyInstaller spec: one onedir tree, `CoachHUD` on Windows and `coachhud` elsewhere.
#
# The whole package is collected (catalog TOMLs, themes, prompts, i18n catalogs) and
# so is sqlite-vec, which loads `vec0.so` from its own folder at run time — miss it
# and the memory store silently falls back to a plain table. The console is kept on
# both platforms: `--doctor`, `--providers` and `--mcp` are documented ways to inspect
# a build, and a windowed executable would print them nowhere. Started as a GUI the app
# detaches that console before the window opens (see `coachhud.ui.app.detach_console`),
# so no black terminal sits behind the game: its lines go to the in-app log viewer and to
# `<data>/logs/coachhud.log` instead.
#
#   .venv/bin/python -m PyInstaller --clean --noconfirm packaging/coachhud.spec
#
# Build it through `scripts/build-linux.sh` or `scripts/build-exe.ps1`, which run the
# self-test on the result.

import importlib.util
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
NAME = "CoachHUD" if sys.platform == "win32" else "coachhud"
ICONS = ROOT / "packaging" / "icons"

#: Extension modules whose private DLLs must travel with the executable. `_ctypes` needs
#: libffi, `_sqlite3` needs sqlite3.dll, `_ssl` needs OpenSSL: on a python.org interpreter
#: PyInstaller finds them in `DLLs`, but an interpreter from conda keeps them in
#: `Library\bin` and the standard hooks miss them. The result is an executable that
#: starts and then dies with "DLL load failed while importing _ctypes" — a build that
#: reports success and a product that cannot run. So the dependants are resolved instead
#: of guessed: whatever DLL one of these modules loads *and* that ships inside this
#: interpreter's own prefix is bundled next to the executable.
_WINDOWS_EXTENSIONS = (
    "_ctypes",
    "_sqlite3",
    "_ssl",
    "_hashlib",
    "_lzma",
    "_bz2",
    "_decimal",
    "_socket",
    "select",
    "unicodedata",
    "zlib",
)


#: Libraries Windows provides: they must never be shipped out of an interpreter prefix.
_SYSTEM_DLL_PATTERNS = ("api-ms-win-", "ucrtbase", "vcruntime", "msvcp", "python3")


def _windows_private_dlls() -> list[tuple[str, str]]:
    """Return the DLLs this interpreter's extension modules need, from its own prefix."""
    if sys.platform != "win32":
        return []
    try:
        from PyInstaller.depend import bindepend
    except Exception:  # a packaging helper that moved must not break the build
        return []
    prefix = Path(sys.base_prefix).resolve()
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve()
    # A conda interpreter keeps every third-party DLL in `Library\bin`, which is not on
    # the search path of a build process: without these hints libffi resolves to None and
    # the bundle silently misses it.
    search_paths = [
        str(path)
        for path in (prefix / "DLLs", prefix / "Library" / "bin", prefix / "bin")
        if path.is_dir()
    ]
    pending: list[str] = []
    for module in _WINDOWS_EXTENSIONS:
        try:
            spec = importlib.util.find_spec(module)
        except Exception:
            continue
        origin = getattr(spec, "origin", None)
        if origin and Path(origin).is_file():
            pending.append(str(origin))
    seen: set[Path] = set()
    found: list[tuple[str, str]] = []
    while pending:
        current = pending.pop()
        try:
            imports = bindepend.get_imports(current, search_paths)
        except TypeError:  # older PyInstaller has no search paths argument
            try:
                imports = bindepend.get_imports(current)
            except Exception:
                continue
        except Exception:
            continue
        for name, path in imports:
            if not path:
                continue
            if name.casefold().startswith(_SYSTEM_DLL_PATTERNS):
                continue
            try:
                resolved = Path(path).resolve()
            except OSError:
                continue
            if resolved in seen or not resolved.is_file():
                continue
            seen.add(resolved)
            # System DLLs stay on the system; only what this interpreter ships is bundled.
            if resolved.is_relative_to(system_root) or not resolved.is_relative_to(prefix):
                continue
            found.append((str(resolved), "."))
            pending.append(str(resolved))
    return found


def _is_runtime_data(entry: tuple[str, str]) -> bool:
    """Return False for a file that is a source, not something the app reads at run time.

    The Qt catalogues exist twice: ``<code>.ts`` is the translation source a translator
    edits, ``<code>.qm`` is what the interface loads. Only the compiled one belongs in a
    build, exactly as `pyproject.toml` already declares for the wheel.
    """
    source = entry[0].replace("\\", "/")
    return not (source.endswith(".ts") and "/i18n/qt/" in source)


datas = [
    entry
    for entry in collect_data_files("coachhud") + collect_data_files("sqlite_vec")
    if _is_runtime_data(entry)
]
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
    binaries=_windows_private_dlls(),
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
