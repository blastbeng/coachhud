"""Themes as data: complete tokens, valid colours, readable contrast, no strays."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from coachhud.theme import (
    DEFAULT_THEME_ID,
    THEMES_DIR,
    TOKEN_NAMES,
    Theme,
    ThemeError,
    available_theme_ids,
    delete_user_theme,
    load_theme,
    report,
    resolve_theme,
    save_theme,
    theme_path,
    user_themes_dir,
    validate_theme,
)

ROOT = Path(__file__).resolve().parents[1]
HEX_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")


def _channels(value: str) -> tuple[float, float, float]:
    text = value.strip().lstrip("#")
    return tuple(int(text[index : index + 2], 16) / 255 for index in (0, 2, 4))  # type: ignore[return-value]


def _luminance(value: str) -> float:
    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(channel) for channel in _channels(value))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    """WCAG contrast ratio between two theme tokens."""
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_default_theme_loads_with_every_token() -> None:
    theme = load_theme()
    assert theme.id == DEFAULT_THEME_ID
    assert theme.label
    assert set(theme.tokens) == set(TOKEN_NAMES)


#: The blueprint names the exact tokens of the factory default: the dark Visual Studio
#: blue palette. They are asserted here so a palette drifting away from the contract is a
#: red test, not a taste change nobody notices.
CONTRACT_DARK_TOKENS = {
    "background": "#1E1E1E",
    "surface": "#252526",
    "elevated": "#2D2D30",
    "activity_bar": "#333333",
    "border": "#3C3C3C",
    "focus": "#007FD4",
    "accent": "#007ACC",
    "accent_hover": "#1177BB",
    "selection": "#094771",
    "text": "#CCCCCC",
    "text_strong": "#FFFFFF",
    "text_muted": "#9D9D9D",
    "link": "#3794FF",
    "error": "#F48771",
    "warning": "#CCA700",
    "success": "#89D185",
    "shadow": "#00000033",
}


def test_the_default_theme_carries_the_contract_palette() -> None:
    theme = load_theme(DEFAULT_THEME_ID)
    assert theme.tokens == CONTRACT_DARK_TOKENS


def test_the_documentation_theme_uses_the_contract_palette() -> None:
    css = (ROOT / "docs" / "assets" / "theme.css").read_text(encoding="utf-8")
    colours = {colour.upper() for colour in HEX_COLOUR.findall(css)}
    palette = {value.upper() for value in CONTRACT_DARK_TOKENS.values()}
    assert colours <= palette
    for expected in ("#1E1E1E", "#252526", "#007ACC", "#CCCCCC", "#9D9D9D", "#3794FF"):
        assert expected in css.upper()


def test_the_legacy_theme_id_is_not_a_shipped_file() -> None:
    assert available_theme_ids() == ("coachhud-dark", "high-contrast")
    assert not (THEMES_DIR / "visual-studio-dark.json").exists()


def test_the_legacy_theme_id_paints_the_default_and_says_so() -> None:
    theme, warning = resolve_theme("visual-studio-dark")
    assert theme.id == DEFAULT_THEME_ID
    assert theme.tokens == CONTRACT_DARK_TOKENS
    assert "visual-studio-dark" in warning
    assert "coachhud-dark" in warning


def test_every_shipped_theme_is_valid() -> None:
    ids = available_theme_ids()
    assert "coachhud-dark" in ids
    assert "high-contrast" in ids
    for theme_id in ids:
        theme = load_theme(theme_id)
        assert theme.id == theme_id


@pytest.mark.parametrize("theme_id", ["coachhud-dark", "high-contrast"])
@pytest.mark.parametrize(
    ("foreground", "background"),
    [("text", "surface"), ("text_strong", "background"), ("text_muted", "surface")],
)
def test_body_text_is_readable(theme_id: str, foreground: str, background: str) -> None:
    theme = load_theme(theme_id)
    assert contrast(theme.color(foreground), theme.color(background)) >= 4.5


@pytest.mark.parametrize("theme_id", ["coachhud-dark", "high-contrast"])
@pytest.mark.parametrize("token", ["error", "warning", "success", "accent"])
def test_status_colours_are_visible(theme_id: str, token: str) -> None:
    theme = load_theme(theme_id)
    assert contrast(theme.color(token), theme.color("surface")) >= 3.0


def test_unknown_theme_falls_back_to_the_default_with_a_reason() -> None:
    theme, warning = resolve_theme("does-not-exist")
    assert theme.id == DEFAULT_THEME_ID
    assert "does-not-exist" in warning


def test_an_invalid_theme_is_rejected() -> None:
    problems = validate_theme({"id": "x", "label": "X", "tokens": {"text": "not-a-colour"}})
    assert any("tokens.surface" in problem for problem in problems)
    assert any("tokens.text" in problem for problem in problems)


def test_an_unknown_token_is_rejected() -> None:
    payload = {
        "id": "x",
        "label": "X",
        "tokens": {name: "#000000" for name in TOKEN_NAMES} | {"neon": "#FF00FF"},
    }
    problems = validate_theme(payload)
    assert any("unknown token" in problem for problem in problems)


def test_loading_a_missing_file_explains_the_alternatives() -> None:
    with pytest.raises(ThemeError) as error:
        load_theme("nope")
    assert "available" in str(error.value)


@pytest.fixture
def user_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point every config-directory override at a temporary folder."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("COACHHUD_CONFIG_HOME", str(tmp_path / "coachhud"))
    return user_themes_dir()


def test_the_user_theme_folder_lives_in_the_configuration_folder(user_config: Path) -> None:
    assert user_config.name == "themes"
    assert user_config.parent.name == "coachhud"
    assert not user_config.exists()


def test_an_edited_theme_is_saved_beside_the_configuration(user_config: Path) -> None:
    tokens = dict(load_theme().tokens)
    tokens["accent"] = "#123456"
    path = save_theme(Theme(id="custom", label="Custom", tokens=tokens))
    assert path == user_config / "custom.json"
    assert load_theme("custom").color("accent") == "#123456"
    assert "custom" in available_theme_ids()


def test_a_user_theme_shadows_a_shipped_one(user_config: Path) -> None:
    shipped = load_theme("high-contrast")
    tokens = dict(shipped.tokens)
    tokens["surface"] = "#101010"
    save_theme(Theme(id="high-contrast", label="Tweaked", tokens=tokens))
    assert theme_path("high-contrast").parent == user_config
    assert load_theme("high-contrast").label == "Tweaked"
    assert theme_path(DEFAULT_THEME_ID).parent == THEMES_DIR


def test_a_user_theme_can_be_deleted(user_config: Path) -> None:
    save_theme(Theme(id="custom", label="Custom", tokens=dict(load_theme().tokens)))
    assert delete_user_theme("custom") is True
    assert delete_user_theme("custom") is False
    assert "custom" not in available_theme_ids()
    # A shipped theme is never removed by that call.
    assert delete_user_theme(DEFAULT_THEME_ID) is False
    assert load_theme(DEFAULT_THEME_ID).label


def test_an_invalid_theme_is_never_written(user_config: Path) -> None:
    broken = dict(load_theme().tokens) | {"accent": "blue"}
    with pytest.raises(ThemeError) as error:
        save_theme(Theme(id="custom", label="Custom", tokens=broken))
    assert "accent" in str(error.value)
    assert not (user_config / "custom.json").exists()


def test_the_report_lists_the_source_and_every_token() -> None:
    text = report(load_theme())
    assert text.startswith(f"id: {DEFAULT_THEME_ID}\n")
    assert f"source: {THEMES_DIR / f'{DEFAULT_THEME_ID}.json'}" in text
    for name in TOKEN_NAMES:
        assert f"{name}: #" in text


def test_no_module_hardcodes_a_colour() -> None:
    offenders = [
        str(path.relative_to(ROOT))
        for path in (ROOT / "coachhud").rglob("*.py")
        if path.name != "theme.py" and HEX_COLOUR.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
