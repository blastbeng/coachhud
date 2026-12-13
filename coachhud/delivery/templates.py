"""Per-channel templates, plain-text sanitisation and brevity limits.

Every channel renders the answer through its own template and then through its own
limit: a panel can show six lines, a toast four, a spoken answer a few hundred
characters. The answer itself is model output and therefore untrusted data: it is
flattened to plain text, markdown links become "label (url)", HTML tags disappear
and anything cut off says so.
"""

from __future__ import annotations

import re
from typing import Any

from jinja2 import Environment, StrictUndefined
from jinja2 import TemplateError as JinjaError
from jinja2.nodes import Name

from coachhud.delivery.base import Answer

ALLOWED_VARIABLES: tuple[str, ...] = (
    "answer",
    "question",
    "game",
    "profile",
    "provider",
    "model",
    "channel",
    "max_lines",
    "time",
)

CHARS_PER_LINE = 160

_ENV = Environment(undefined=StrictUndefined, autoescape=False, keep_trailing_newline=False)

_HTML_TAG = re.compile(r"</?[A-Za-z][^>]*>")
_MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\(\s*([^)\s]+)\s*\)")
_AUTOLINK = re.compile(r"<((?:https?|mailto):[^>\s]+)>")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BLANK_RUN = re.compile(r"\n{3,}")


class TemplateError(ValueError):
    """A channel template does not compile or uses an unknown variable."""


def validate_template(template: str) -> None:
    """Raise :class:`TemplateError` unless the template compiles and is complete."""
    if not template.strip():
        raise TemplateError("the template is empty: it would show nothing")
    try:
        parsed = _ENV.parse(template)
    except JinjaError as exc:
        raise TemplateError(f"the template does not compile: {exc}") from exc
    unknown = sorted({node.name for node in parsed.find_all(Name)} - set(ALLOWED_VARIABLES))
    if unknown:
        raise TemplateError(
            f"unknown variable(s) {', '.join(unknown)}; available: {', '.join(ALLOWED_VARIABLES)}"
        )


def render(template: str, values: dict[str, Any]) -> str:
    """Render a validated template with the given values."""
    validate_template(template)
    missing = [name for name in values if name not in ALLOWED_VARIABLES]
    if missing:  # pragma: no cover - internal misuse, kept as a guard
        raise TemplateError(f"values supplied for unknown variables: {', '.join(missing)}")
    try:
        return _ENV.from_string(template).render(**values).strip()
    except JinjaError as exc:
        raise TemplateError(f"the template cannot be rendered: {exc}") from exc


def sanitize(text: str) -> str:
    """Flatten untrusted text to plain text: no tags, no markdown links."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "  ")
    cleaned = _CONTROL.sub("", cleaned)
    cleaned = _AUTOLINK.sub(r"\1", cleaned)
    cleaned = _MARKDOWN_LINK.sub(lambda match: f"{match.group(1)} ({match.group(2)})", cleaned)
    cleaned = _HTML_TAG.sub("", cleaned)
    cleaned = _BLANK_RUN.sub("\n\n", cleaned)
    return cleaned.strip()


def brief(text: str, max_lines: int | None, *, max_chars: int | None = None) -> str:
    """Cut text to a channel's limit, always with a visible notice."""
    limit = max_chars if max_chars is not None else (max_lines or 0) * CHARS_PER_LINE
    if limit > 0 and len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.") + " … (truncated)"
    if max_lines is not None and max_lines > 0:
        lines = text.splitlines()
        if len(lines) > max_lines:
            hidden = len(lines) - max_lines
            text = "\n".join(lines[:max_lines]) + f"\n… ({hidden} more lines not shown)"
    return text


def prepare(
    template: str,
    answer: Answer,
    *,
    channel: str,
    max_lines: int | None = None,
    max_chars: int | None = None,
) -> str:
    """Render one channel's view of an answer: sanitised, rendered, capped."""
    values: dict[str, Any] = {
        "answer": sanitize(answer.text),
        "question": sanitize(answer.question),
        "game": sanitize(answer.game),
        "profile": answer.profile,
        "provider": answer.provider,
        "model": answer.model,
        "channel": channel,
        "max_lines": max_lines or 0,
        "time": answer.created_at,
    }
    return brief(render(template, values), max_lines, max_chars=max_chars)


__all__ = [
    "ALLOWED_VARIABLES",
    "CHARS_PER_LINE",
    "TemplateError",
    "brief",
    "prepare",
    "render",
    "sanitize",
    "validate_template",
]
