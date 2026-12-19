"""Qt bootstrap shared by the overlay channels.

A delivery channel is created on demand, so the app never opens a window for a
channel it does not use, and a build with no display reports why instead of
crashing.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

_APPLICATION: Any = None

#: System font families per shipped script, in preference order. No font file ships with the
#: app: these are the names Windows, macOS and the Debian/Ubuntu packages in
#: ``scripts/system-deps.txt`` install. Naming them explicitly matters on Windows, where Qt's
#: script-based fallback leaves a script-neutral codepoint such as the prolonged sound mark
#: (U+30FC) in the primary face and draws the missing-glyph box even though a CJK font is
#: installed. The chain is built per locale because a Windows Server image that carries Malgun
#: Gothic, SimSun and MS Gothic has no single Han face covering both Chinese and Japanese, and
#: the first Han family in the chain wins.
SCRIPT_FAMILIES: dict[str, tuple[str, ...]] = {
    "Japanese": (
        "Noto Sans CJK JP",
        "Yu Gothic UI",
        "Yu Gothic",
        "Meiryo",
        "MS Gothic",
        "Hiragino Sans",
    ),
    "SimplifiedChinese": (
        "Noto Sans CJK SC",
        "Microsoft YaHei UI",
        "Microsoft YaHei",
        "SimSun",
        "PingFang SC",
    ),
    "TraditionalChinese": (
        "Noto Sans CJK TC",
        "Microsoft JhengHei UI",
        "Microsoft JhengHei",
        "MingLiU",
    ),
    "Korean": (
        "Noto Sans CJK KR",
        "Malgun Gothic",
        "Apple SD Gothic Neo",
    ),
    "Thai": (
        "Noto Sans Thai",
        "Leelawadee UI",
        "Thonburi",
    ),
}

#: Symbol faces that back the remaining scripts once the script-specific faces are in place.
SYMBOL_FAMILIES: tuple[str, ...] = (
    "Segoe UI Symbol",
    "Apple Symbols",
)

#: Every named fallback family, flattened in the default preference order.
FALLBACK_FAMILIES: tuple[str, ...] = tuple(
    dict.fromkeys(
        [family for families in SCRIPT_FAMILIES.values() for family in families]
        + list(SYMBOL_FAMILIES)
    )
)

#: The script a locale reads and writes, mapped to the key of ``SCRIPT_FAMILIES``.
LOCALE_SCRIPTS: dict[str, str] = {
    "ja-JP": "Japanese",
    "zh-CN": "SimplifiedChinese",
    "zh-TW": "TraditionalChinese",
    "zh-HK": "TraditionalChinese",
    "ko-KR": "Korean",
    "th-TH": "Thai",
}


def _script_order(locale: str | None) -> list[str]:
    """Return the script preference order with the locale's script first."""
    order = list(SCRIPT_FAMILIES)
    wanted = LOCALE_SCRIPTS.get(str(locale or "").strip())
    if wanted and wanted in order:
        order.remove(wanted)
        order.insert(0, wanted)
    return order


@lru_cache(maxsize=1)
def _installed_supports() -> dict[str, frozenset[str]]:
    """Return which shipped scripts each installed font family draws, scanned once.

    Reading a family's writing systems makes Qt open the font it belongs to; on a Windows
    image with hundreds of installed faces that scan is slow enough to dominate window
    construction when repeated for every launch, and a running process never changes the
    fonts installed on the machine.
    """
    from PySide6.QtGui import QFontDatabase

    writing_systems = {key: getattr(QFontDatabase.WritingSystem, key) for key in SCRIPT_FAMILIES}
    supports: dict[str, frozenset[str]] = {}
    for family in set(QFontDatabase.families()):
        drawn = frozenset(
            key
            for key, system in writing_systems.items()
            if system in QFontDatabase.writingSystems(family)
        )
        if drawn:
            supports[family] = drawn
    return supports


def install_font_fallbacks(application: Any, locale: str | None = None) -> list[str]:
    """Install the CJK, Thai and symbol faces in the application font's family chain.

    ``locale`` puts the face for that language's script ahead of the others, so Japanese
    text never lands in a Korean or Chinese Han face that lacks its glyphs (and vice
    versa). Every named family is kept once in the chain; installed faces that cover a
    script no named face covers yet are added in that script's group, so a minimal Windows
    image reaches every script it can draw without the chain becoming a list of every
    installed font.
    """
    from PySide6.QtGui import QFontInfo

    font = application.font()
    # The platform default may be a generic alias (``Sans Serif`` on Linux): leading the
    # chain with the family Qt actually resolved keeps every Latin page on the same face
    # and bitmap it had before, while the named faces still back the missing glyphs.
    primary = QFontInfo(font).family() or font.family()
    families: list[str] = [primary] if primary else []
    seen_supports = _installed_supports()
    covered: set[str] = set()

    def add(family: str) -> None:
        if family and family not in families:
            families.append(family)
            covered.update(seen_supports.get(family, ()))

    for script in _script_order(locale):
        for family in SCRIPT_FAMILIES[script]:
            add(family)
        if script not in covered:
            for family in sorted(seen_supports):
                if script in seen_supports[family]:
                    add(family)
                    if script in covered:
                        break
    for family in SYMBOL_FAMILIES:
        add(family)
    font.setFamilies(families)
    application.setFont(font)
    return families


def ensure_app() -> tuple[Any | None, str]:
    """Return the running QApplication, or ``(None, reason)`` when Qt cannot start."""
    global _APPLICATION
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:  # pragma: no cover - Qt is a runtime dependency
        return None, f"Qt is not available: {exc}"

    application = QApplication.instance()
    if application is not None:
        install_font_fallbacks(application)
        return application, ""
    try:
        application = QApplication([])
    except Exception as exc:
        return None, f"cannot open a Qt application: {exc}"
    _APPLICATION = application
    install_font_fallbacks(application)
    return application, ""


__all__ = [
    "FALLBACK_FAMILIES",
    "LOCALE_SCRIPTS",
    "SCRIPT_FAMILIES",
    "SYMBOL_FAMILIES",
    "ensure_app",
    "install_font_fallbacks",
]
