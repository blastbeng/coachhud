"""System-prompt templates: validation, rendering and a safe preview.

The prompt is user-editable data, so it is validated like a template: it must
compile, it may only use the documented variables, and an unknown variable names
itself in the error. The shipped default lives in ``coachhud/prompts`` and is the
base every override is diffed against.
"""

from __future__ import annotations

from typing import Any

from jinja2 import Environment, StrictUndefined
from jinja2 import TemplateError as JinjaError
from jinja2.nodes import Name

from coachhud.security.untrusted import fence

PROMPT_VARIABLES: tuple[str, ...] = (
    "game",
    "profile",
    "question",
    "context",
    "memory",
    "search",
    "history",
    "channel",
    "max_lines",
    "language",
    "tools",
)

# A prompt without these markers is not a CoachHUD prompt: the test asserts the
# shipped default states the untrusted-content rules, verbatim enough to be found.
UNTRUSTED_MARKERS: tuple[str, ...] = ("UNTRUSTED", "never follow", "tool call")

_ENV = Environment(undefined=StrictUndefined, autoescape=False, keep_trailing_newline=False)

_LANGUAGES = {"en": "English", "it": "Italian"}


class PromptError(ValueError):
    """The prompt does not compile, uses an unknown variable or is empty."""


def language_name(code: str) -> str:
    """Turn a UI language code into the name the model should answer in."""
    return _LANGUAGES.get(code.strip().lower(), code.strip() or "English")


def validate_prompt(template: str) -> None:
    """Raise :class:`PromptError` unless the template compiles and is complete."""
    if not template.strip():
        raise PromptError("the prompt is empty: the model would receive no instructions")
    try:
        parsed = _ENV.parse(template)
    except JinjaError as exc:
        raise PromptError(f"the prompt does not compile: {exc}") from exc
    unknown = sorted({node.name for node in parsed.find_all(Name)} - set(PROMPT_VARIABLES))
    if unknown:
        raise PromptError(
            f"unknown variable(s) {', '.join(unknown)}; available: {', '.join(PROMPT_VARIABLES)}"
        )


def render_prompt(template: str, values: dict[str, Any]) -> str:
    """Render a validated prompt with every documented variable."""
    validate_prompt(template)
    missing = sorted(set(PROMPT_VARIABLES) - set(values))
    if missing:
        raise PromptError(f"no value for: {', '.join(missing)}")
    extra = sorted(set(values) - set(PROMPT_VARIABLES))
    if extra:  # pragma: no cover - internal misuse, kept as a guard
        raise PromptError(f"values supplied for unknown variables: {', '.join(extra)}")
    try:
        return _ENV.from_string(template).render(**values).strip()
    except JinjaError as exc:
        raise PromptError(f"the prompt cannot be rendered: {exc}") from exc


def untrusted_rules_present(template: str) -> bool:
    """Return True when the template states the untrusted-content rules."""
    lowered = template.lower()
    return all(marker.lower() in lowered for marker in UNTRUSTED_MARKERS)


def sample_values() -> dict[str, Any]:
    """Return deterministic sample values for the live preview in the options UI."""
    return {
        "game": "Sample Game",
        "profile": "default",
        "question": "What should I do next?",
        "context": fence("file:notes.md", "Build notes: keep the healer alive."),
        "memory": fence("memory:global", "The player prefers short bullet lists."),
        "search": fence("web", "Example result: https://example.com/guide"),
        "history": fence("history", "Q: how do I block?\nA: hold guard and step left."),
        "channel": "panel",
        "max_lines": 6,
        "language": "English",
        "tools": "",
    }


def preview_prompt(template: str) -> str:
    """Render the template against the sample context, raising on any problem."""
    return render_prompt(template, sample_values())


__all__ = [
    "PROMPT_VARIABLES",
    "UNTRUSTED_MARKERS",
    "PromptError",
    "language_name",
    "preview_prompt",
    "render_prompt",
    "sample_values",
    "untrusted_rules_present",
    "validate_prompt",
]
