"""Loading, saving, diffing and resetting the editable system prompt.

Layers, from strongest to weakest: the active profile's ``prompt_override``, the
global ``prompt.override`` in the user configuration, the shipped default. An
override records the app version that saved it; when a new version changes the
default, the app reports "default updated" with a diff and never overwrites the
user's text.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path

from coachhud import __version__
from coachhud.config import Config, ConfigError
from coachhud.pipeline.prompt import validate_prompt
from coachhud.prompts import default_prompt_text

DEFAULT = "default"
GLOBAL_OVERRIDE = "global override"
PROFILE_OVERRIDE = "profile override"


@dataclass(frozen=True)
class PromptState:
    """The prompt in use, where it came from and whether the default moved on."""

    text: str
    origin: str
    version: str = ""
    app_version: str = __version__

    @property
    def is_default(self) -> bool:
        """Return True when no override is in use."""
        return self.origin == DEFAULT

    @property
    def updated(self) -> bool:
        """Return True when the shipped default changed after the override was saved."""
        return not self.is_default and bool(self.version) and self.version != self.app_version

    def describe(self) -> str:
        """Return a one-line status for the CLI, the doctor and the options UI."""
        if self.is_default:
            return f"shipped default ({self.app_version})"
        if self.updated:
            return (
                f"{self.origin} saved with CoachHUD {self.version}; the default changed in "
                f"{self.app_version} — your text is kept, run --prompt-diff to review it"
            )
        return f"{self.origin} (saved with {self.version or 'an unknown version'})"


def _override_fields(config: Config) -> tuple[str, str]:
    """Return the active profile's override text and its version."""
    profile = config.profile()
    return str(profile.get("prompt_override", "") or ""), str(
        profile.get("prompt_override_version", "") or ""
    )


def effective_prompt(config: Config) -> PromptState:
    """Return the prompt that would be sent, validating whichever text wins."""
    text, version = _override_fields(config)
    if text.strip():
        validate_prompt(text)
        return PromptState(text, PROFILE_OVERRIDE, version)

    global_text = str(config.get("prompt.override", "") or "")
    if global_text.strip():
        validate_prompt(global_text)
        return PromptState(
            global_text, GLOBAL_OVERRIDE, str(config.get("prompt.override_version", "") or "")
        )

    return PromptState(default_prompt_text(), DEFAULT, __version__)


def prompt_diff(config: Config, *, context_lines: int = 3) -> str:
    """Return a unified diff of the effective prompt against the shipped default."""
    state = effective_prompt(config)
    if state.is_default:
        return ""
    diff = difflib.unified_diff(
        default_prompt_text().splitlines(),
        state.text.splitlines(),
        fromfile="shipped default",
        tofile=state.origin,
        lineterm="",
        n=max(0, context_lines),
    )
    return "\n".join(diff)


def set_prompt(
    config: Config,
    text: str,
    *,
    target: str = "global",
    path: str | Path | None = None,
) -> Path:
    """Validate and save an override; ``target`` is ``global`` or ``profile``."""
    validate_prompt(text)
    if target == "global":
        config.data.setdefault("prompt", {})["override"] = text
        config.data["prompt"]["override_version"] = __version__
    elif target == "profile":
        profile = config.profile()
        profile["prompt_override"] = text
        profile["prompt_override_version"] = __version__
    else:
        raise ConfigError(f"target must be 'global' or 'profile', got {target!r}")
    config.require_valid()
    return config.save(path)


def reset_prompt(config: Config, *, path: str | Path | None = None) -> Path:
    """Clear the global and the active profile override, back to the shipped default."""
    config.data.setdefault("prompt", {})["override"] = ""
    config.data["prompt"]["override_version"] = ""
    profile = config.profile()
    profile["prompt_override"] = ""
    profile["prompt_override_version"] = ""
    config.require_valid()
    return config.save(path)


__all__ = [
    "DEFAULT",
    "GLOBAL_OVERRIDE",
    "PROFILE_OVERRIDE",
    "PromptState",
    "effective_prompt",
    "prompt_diff",
    "reset_prompt",
    "set_prompt",
]
