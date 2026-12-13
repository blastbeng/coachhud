"""Themes as data: complete tokens, valid colours, readable contrast, no strays."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from coachhud.theme import (
    DEFAULT_THEME_ID,
    TOKEN_NAMES,
    ThemeError,
    available_theme_ids,
    load_theme,
    resolve_theme,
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


def test_every_shipped_theme_is_valid() -> None:
    ids = available_theme_ids()
    assert "visual-studio-dark" in ids
    assert "high-contrast" in ids
    for theme_id in ids:
        theme = load_theme(theme_id)
        assert theme.id == theme_id


@pytest.mark.parametrize("theme_id", ["visual-studio-dark", "high-contrast"])
@pytest.mark.parametrize(
    ("foreground", "background"),
    [("text", "surface"), ("text_strong", "background"), ("text_muted", "surface")],
)
def test_body_text_is_readable(theme_id: str, foreground: str, background: str) -> None:
    theme = load_theme(theme_id)
    assert contrast(theme.color(foreground), theme.color(background)) >= 4.5


@pytest.mark.parametrize("theme_id", ["visual-studio-dark", "high-contrast"])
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


def test_no_module_hardcodes_a_colour() -> None:
    offenders = [
        str(path.relative_to(ROOT))
        for path in (ROOT / "coachhud").rglob("*.py")
        if path.name != "theme.py" and HEX_COLOUR.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
