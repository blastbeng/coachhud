"""The shipped default system prompt, as package data.

The text lives in ``coach.default.md`` so it can be diffed, versioned and shown in
the options editor; the user override lives in the user configuration and is never
written back here. ``coachhud.pipeline.prompt`` validates both.
"""

from __future__ import annotations

from pathlib import Path

#: The two entry points into the one pipeline, and the value ``{{mode}}`` carries. They live
#: here because both the prompt and the triggers need them: a coaching tick must be able to
#: name its mode without importing the pipeline, which imports the triggers.
MODE_ASK = "ask"
MODE_COACH = "coach"
MODES: tuple[str, ...] = (MODE_ASK, MODE_COACH)

DEFAULT_PROMPT_PATH = Path(__file__).with_name("coach.default.md")


def default_prompt_text() -> str:
    """Return the default prompt exactly as shipped."""
    return DEFAULT_PROMPT_PATH.read_text(encoding="utf-8")


__all__ = [
    "DEFAULT_PROMPT_PATH",
    "MODES",
    "MODE_ASK",
    "MODE_COACH",
    "default_prompt_text",
]
