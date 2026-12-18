"""Qt bootstrap shared by the overlay channels.

A delivery channel is created on demand, so the app never opens a window for a
channel it does not use, and a build with no display reports why instead of
crashing.
"""

from __future__ import annotations

from typing import Any

_APPLICATION: Any = None

#: System font families tried, in order, after the platform's UI font for glyphs it lacks.
#: No font file ships with the app: these are the names Windows, macOS and the Debian/Ubuntu
#: packages in ``scripts/system-deps.txt`` install. Naming them explicitly matters on Windows,
#: where Qt's script-based fallback leaves a script-neutral codepoint such as the prolonged
#: sound mark (U+30FC) in the primary face and draws the missing-glyph box even though a CJK
#: font is installed. A family the machine does not have is skipped by Qt.
FALLBACK_FAMILIES: tuple[str, ...] = (
    "Noto Sans CJK JP",
    "Noto Sans CJK KR",
    "Noto Sans CJK SC",
    "Noto Sans Thai",
    "Yu Gothic UI",
    "Yu Gothic",
    "Meiryo",
    "Malgun Gothic",
    "Microsoft YaHei UI",
    "Microsoft YaHei",
    "SimSun",
    "MS Gothic",
    "Leelawadee UI",
    "Segoe UI Symbol",
    "Hiragino Sans",
    "Apple SD Gothic Neo",
    "PingFang SC",
    "Thonburi",
)


def install_font_fallbacks(application: Any) -> list[str]:
    """Append the CJK, Thai and symbol faces to the application font's family chain."""
    from PySide6.QtGui import QFontDatabase, QFontInfo

    font = application.font()
    # The platform default may be a generic alias (``Sans Serif`` on Linux): leading the
    # chain with the family Qt actually resolved keeps every Latin page on the same face
    # and bitmap it had before, while the named faces still back the missing glyphs.
    primary = QFontInfo(font).family() or font.family()
    families = [primary] if primary else []
    for family in FALLBACK_FAMILIES:
        if family not in families:
            families.append(family)
    # Server and minimal Windows images ship their CJK faces under different names than a
    # desktop SKU (MS Gothic, SimSun, ...). Add the installed faces that cover a shipped
    # script no installed named face covers yet, so the chain reaches every script the
    # platform can draw without growing a long list on machines that already ship Noto.
    scripts = {
        QFontDatabase.WritingSystem.Japanese,
        QFontDatabase.WritingSystem.SimplifiedChinese,
        QFontDatabase.WritingSystem.TraditionalChinese,
        QFontDatabase.WritingSystem.Korean,
        QFontDatabase.WritingSystem.Thai,
    }
    installed = set(QFontDatabase.families())
    covered: set[Any] = set()
    for family in families:
        if family in installed:
            covered |= scripts.intersection(QFontDatabase.writingSystems(family))
    if covered != scripts:
        for family in sorted(installed):
            if family in families:
                continue
            supports = scripts.intersection(QFontDatabase.writingSystems(family))
            if supports - covered:
                families.append(family)
                covered |= supports
                if covered == scripts:
                    break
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


__all__ = ["FALLBACK_FAMILIES", "ensure_app", "install_font_fallbacks"]
