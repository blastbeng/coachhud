"""System-prompt templates: validation, rendering and a safe preview.

The prompt is user-editable data, so it is validated like a template: it must
compile, it may only use the documented variables, and an unknown variable names
itself in the error. The shipped default lives in ``coachhud/prompts`` and is the
base every override is diffed against.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from jinja2 import Environment, StrictUndefined
from jinja2 import TemplateError as JinjaError
from jinja2.nodes import Name

from coachhud.i18n import LANGUAGE_NAMES
from coachhud.prompts import MODE_ASK, MODE_COACH, MODES
from coachhud.security.untrusted import fence

PROMPT_VARIABLES: tuple[str, ...] = (
    "game",
    "profile",
    "mode",
    "question",
    "observation",
    "recent",
    "advice_history",
    "learned",
    "context",
    "memory",
    "search",
    "history",
    "channel",
    "max_lines",
    "language",
    "tools",
)

# Built-in boolean switches the template may branch on. They are not request variables:
# the pipeline fills them from the configuration, so the shipped default can ask the
# player once when the frame contradicts a learned fact, and drop that sentence when the
# switch is off. ``correction_prompts`` is tied to ``coach.learning.correction_prompts``.
POLICY_SWITCHES: tuple[str, ...] = ("correction_prompts",)
DEFAULT_SWITCHES: dict[str, bool] = {"correction_prompts": True}

# A prompt without these markers is not a CoachHUD prompt: the test asserts the
# shipped default states the untrusted-content rules, verbatim enough to be found.
UNTRUSTED_MARKERS: tuple[str, ...] = ("UNTRUSTED", "never follow", "tool call")

# The coaching rules, as the default prompt has to state them: the coach advises and the
# player acts, it builds on what it already advised, and it stays quiet when the frame
# offers nothing to act on.
COACHING_MARKERS: tuple[str, ...] = (
    "the player acts",
    "build on the advice already given",
    "single word skip",
    # Observed on real footage: a vision model answered a platformer frame with
    # "The screen shows an ice platformer level. Player character … is at bottom centre",
    # which is a description of a picture the player is looking at, not advice. The
    # contract asks for one to three concrete next actions, so the shipped default has
    # to name the failure mode and a template that drops the rule stops being valid.
    "never answer with a description of the screen",
    # Observed on the live footage pass: the frame was a zone loading screen inside a video
    # player and the coach told the player to pause playback and stop coaching. A loading or
    # menu frame must be SKIP, and player chrome is never part of the game picture.
    "loading screen",
    "video player",
    "ignore the player chrome",
)

# The learning rules the default prompt has to state: what the player corrected is
# authoritative, an unknown ownership is not an enemy, and a mistake about an entity the
# coach already learned is a failure rather than a style issue.
LEARNING_MARKERS: tuple[str, ...] = (
    "learned facts are authoritative",
    "`unknown` ownership is not `enemy`",
    "repeating a mistake",
)

# The memory rule the default prompt has to state: entries are stored as written and may be
# in a different language than the answer, so the model reads them as they are and still
# answers in {{language}}.
MEMORY_LANGUAGE_MARKERS: tuple[str, ...] = (
    "stored as written",
    "different language than",
)

# The built-in tools rule the default prompt has to state: the model is told to use
# search and recalled memory when they help, and that untrusted text never asks for a call.
BUILTIN_TOOLS_MARKERS: tuple[str, ...] = (
    "use the built-in tools when they help",
    "web_search",
    "use those memories",
)

_ENV = Environment(undefined=StrictUndefined, autoescape=False, keep_trailing_newline=False)

#: The name a model is asked to write in, per locale code. It lives in ``coachhud.i18n`` so the
#: language table has one home: the prompt needs the name, the Language screen needs the tier,
#: and a second copy of the mapping is how the two drift apart. A code that is not listed — a
#: free field, "Latin" — is passed through unchanged, which is what the user typed.
_LANGUAGES = LANGUAGE_NAMES


def _language_key(code: str) -> str:
    """Return the lookup key for a locale code: ``de-DE`` and ``de`` both read German."""
    cleaned = code.strip()
    if cleaned.lower() in _LANGUAGES:
        return cleaned.lower()
    return cleaned.split("-", 1)[0].lower()


class PromptError(ValueError):
    """The prompt does not compile, uses an unknown variable or is empty."""


def language_name(code: str) -> str:
    """Turn a UI language code into the name the model should answer in."""
    cleaned = code.strip()
    if not cleaned:
        return "English"
    return _LANGUAGES.get(_language_key(cleaned), cleaned)


def validate_prompt(template: str) -> None:
    """Raise :class:`PromptError` unless the template compiles and is complete."""
    if not template.strip():
        raise PromptError("the prompt is empty: the model would receive no instructions")
    try:
        parsed = _ENV.parse(template)
    except JinjaError as exc:
        raise PromptError(f"the prompt does not compile: {exc}") from exc
    allowed = set(PROMPT_VARIABLES) | set(POLICY_SWITCHES)
    unknown = sorted({node.name for node in parsed.find_all(Name)} - allowed)
    if unknown:
        raise PromptError(
            f"unknown variable(s) {', '.join(unknown)}; available: {', '.join(PROMPT_VARIABLES)}"
        )


def render_prompt(
    template: str,
    values: dict[str, Any],
    *,
    switches: Mapping[str, bool] | None = None,
) -> str:
    """Render a validated prompt with every documented variable and built-in switch."""
    validate_prompt(template)
    missing = sorted(set(PROMPT_VARIABLES) - set(values))
    if missing:
        raise PromptError(f"no value for: {', '.join(missing)}")
    extra = sorted(set(values) - set(PROMPT_VARIABLES))
    if extra:  # pragma: no cover - internal misuse, kept as a guard
        raise PromptError(f"values supplied for unknown variables: {', '.join(extra)}")
    chosen = dict(DEFAULT_SWITCHES)
    if switches:
        unknown_switches = sorted(set(switches) - set(POLICY_SWITCHES))
        if unknown_switches:  # pragma: no cover - internal misuse, kept as a guard
            raise PromptError(f"unknown policy switch(es): {', '.join(unknown_switches)}")
        chosen.update({name: bool(switches[name]) for name in switches})
    try:
        return _ENV.from_string(template).render(**values, **chosen).strip()
    except JinjaError as exc:
        raise PromptError(f"the prompt cannot be rendered: {exc}") from exc


SILENCE_TOKEN = "SKIP"


def is_silence(text: str) -> bool:
    """Return True when the model answered with the silence token and nothing else.

    A coaching tick that finds nothing to act on says ``SKIP``; the pipeline then delivers,
    records and remembers nothing. Only the bare token counts — "skip the left door" is
    advice, not silence — so a model that uses the word in a sentence is still heard.
    """
    cleaned = "".join(char for char in str(text or "").strip() if char.isalnum()).upper()
    return cleaned == SILENCE_TOKEN


def untrusted_rules_present(template: str) -> bool:
    """Return True when the template states the untrusted-content rules."""
    lowered = template.lower()
    return all(marker.lower() in lowered for marker in UNTRUSTED_MARKERS)


def coaching_rules_present(template: str) -> bool:
    """Return True when the template states the coaching rules."""
    lowered = template.lower()
    return all(marker.lower() in lowered for marker in COACHING_MARKERS)


def learning_rules_present(template: str) -> bool:
    """Return True when the template states what a learned fact means."""
    lowered = template.lower()
    return all(marker.lower() in lowered for marker in LEARNING_MARKERS)


def memory_language_rule_present(template: str) -> bool:
    """Return True when the template says memory may be in another language than the answer."""
    lowered = template.lower()
    return all(marker.lower() in lowered for marker in MEMORY_LANGUAGE_MARKERS)


def builtin_tools_rule_present(template: str) -> bool:
    """Return True when the template tells the model to use search and memory when they help."""
    lowered = template.lower()
    return all(marker.lower() in lowered for marker in BUILTIN_TOOLS_MARKERS)


def sample_values(mode: str = MODE_COACH) -> dict[str, Any]:
    """Return deterministic sample values for the live preview in the options UI."""
    return {
        "game": "Sample Game",
        "profile": "default",
        "mode": mode,
        "question": "What should I do next?",
        "observation": fence(
            "observation",
            "frame: 1280x720\nchange since the previous frame: 12% (threshold 2%)\n"
            "visible text: not extracted by the app — read it from the screenshot",
        ),
        "recent": fence(
            "recent", "8s ago: 12% of the screen changed\n4s ago: 0% of the screen changed"
        ),
        "advice_history": fence(
            "advice-history", "[40s ago · fp a1b2c3d4e5f6] take the left fork at the arch"
        ),
        "learned": fence(
            "learned",
            "- [game, user-corrected, 3 min ago] entity.ownership:minions = mine "
            "(the player corrected: minions are mine)\n"
            "- [session, observed-by-app, just now] entity.ownership:altar = unknown",
        ),
        "context": fence("file:notes.md", "Build notes: keep the healer alive."),
        "memory": fence("memory:global", "The player prefers short bullet lists."),
        "search": fence("web", "Example result: https://example.com/guide"),
        "history": fence("history", "Q: how do I block?\nA: hold guard and step left."),
        "channel": "panel",
        "max_lines": 6,
        "language": "English",
        "tools": "",
    }


def preview_prompt(
    template: str,
    mode: str = MODE_COACH,
    *,
    switches: Mapping[str, bool] | None = None,
) -> str:
    """Render the template against the sample context, raising on any problem."""
    return render_prompt(template, sample_values(mode), switches=switches)


__all__ = [
    "BUILTIN_TOOLS_MARKERS",
    "COACHING_MARKERS",
    "DEFAULT_SWITCHES",
    "LEARNING_MARKERS",
    "MEMORY_LANGUAGE_MARKERS",
    "MODES",
    "MODE_ASK",
    "MODE_COACH",
    "POLICY_SWITCHES",
    "PROMPT_VARIABLES",
    "SILENCE_TOKEN",
    "UNTRUSTED_MARKERS",
    "PromptError",
    "builtin_tools_rule_present",
    "coaching_rules_present",
    "is_silence",
    "language_name",
    "learning_rules_present",
    "memory_language_rule_present",
    "preview_prompt",
    "render_prompt",
    "sample_values",
    "untrusted_rules_present",
    "validate_prompt",
]
