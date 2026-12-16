"""Loading, saving, diffing and resetting the editable system prompt.

Layers, from strongest to weakest: the active profile's ``prompt_override``, the
global ``prompt.override`` in the user configuration, the shipped default. An
override records the app version that saved it; when a new version changes the
default, the app reports "default updated" with a diff and never overwrites the
user's text.
"""

from __future__ import annotations

import difflib
import hashlib
from dataclasses import dataclass
from pathlib import Path

from coachhud import __version__
from coachhud.config import Config, ConfigError
from coachhud.pipeline.prompt import validate_prompt
from coachhud.prompts import default_prompt_text

DEFAULT = "default"
GLOBAL_OVERRIDE = "global override"
PROFILE_OVERRIDE = "profile override"


def default_fingerprint() -> str:
    """Return a short fingerprint of the shipped default prompt's text.

    The notice the options screen shows is "the default changed", so the question is
    what the default *says*, never which version stamped it: a release that bumps the
    number without touching the prompt must not tell every user with an override that
    something changed.
    """
    return hashlib.sha256(default_prompt_text().encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class PromptState:
    """The prompt in use, where it came from and whether the default moved on."""

    text: str
    origin: str
    version: str = ""
    default_sha: str = ""
    app_version: str = __version__

    @property
    def is_default(self) -> bool:
        """Return True when no override is in use."""
        return self.origin == DEFAULT

    @property
    def updated(self) -> bool:
        """Return True when the shipped default changed after the override was saved.

        The fingerprint is the answer; an override saved before the fingerprint existed
        carries only the version it was saved with, and for those the version is the best
        evidence available.
        """
        if self.is_default:
            return False
        if self.default_sha:
            return self.default_sha != default_fingerprint()
        return bool(self.version) and self.version != self.app_version

    def describe(self) -> str:
        """Return a one-line status for the CLI, the doctor and the options UI."""
        if self.is_default:
            return f"shipped default ({self.app_version})"
        if self.updated:
            return (
                f"{self.origin} saved with CoachHUD {self.version or 'an earlier build'}; "
                f"the default changed since — your text is kept, run --prompt-diff to review it"
            )
        return f"{self.origin} (saved with {self.version or 'an unknown version'})"


def _override_fields(config: Config) -> tuple[str, str, str]:
    """Return the active profile's override text, its version and its fingerprint."""
    profile = config.profile()
    return (
        str(profile.get("prompt_override", "") or ""),
        str(profile.get("prompt_override_version", "") or ""),
        str(profile.get("prompt_override_default_sha", "") or ""),
    )


def effective_prompt(config: Config) -> PromptState:
    """Return the prompt that would be sent, validating whichever text wins."""
    text, version, sha = _override_fields(config)
    if text.strip():
        validate_prompt(text)
        return PromptState(text, PROFILE_OVERRIDE, version, sha)

    global_text = str(config.get("prompt.override", "") or "")
    if global_text.strip():
        validate_prompt(global_text)
        return PromptState(
            global_text,
            GLOBAL_OVERRIDE,
            str(config.get("prompt.override_version", "") or ""),
            str(config.get("prompt.override_default_sha", "") or ""),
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


def stamp_written_overrides(config: Config) -> bool:
    """Record the default's fingerprint on an override that was written raw.

    ``--set prompt.override=…`` writes the text and nothing else. Without the stamp the
    options screen can only compare versions, so it claims the default moved after any
    release. A row that already carries a version or a fingerprint is left alone: that is
    evidence about an older default, and rewriting it would erase the notice.
    """
    sha = default_fingerprint()
    rows: list[tuple[str, str, str, dict[str, object]]] = [
        (
            "override",
            "override_version",
            "override_default_sha",
            config.data.setdefault("prompt", {}),
        )
    ]
    for profile in (config.data.get("profiles") or {}).values():
        if isinstance(profile, dict):
            rows.append(
                (
                    "prompt_override",
                    "prompt_override_version",
                    "prompt_override_default_sha",
                    profile,
                )
            )
    stamped = False
    for text_key, version_key, sha_key, row in rows:
        if not str(row.get(text_key, "") or "").strip():
            continue
        if str(row.get(version_key, "") or "") or str(row.get(sha_key, "") or ""):
            continue
        row[version_key] = __version__
        row[sha_key] = sha
        stamped = True
    return stamped


def set_prompt(
    config: Config,
    text: str,
    *,
    target: str = "global",
    path: str | Path | None = None,
) -> Path:
    """Validate and save an override; ``target`` is ``global`` or ``profile``."""
    validate_prompt(text)
    sha = default_fingerprint()
    if target == "global":
        config.data.setdefault("prompt", {})["override"] = text
        config.data["prompt"]["override_version"] = __version__
        config.data["prompt"]["override_default_sha"] = sha
    elif target == "profile":
        profile = config.profile()
        profile["prompt_override"] = text
        profile["prompt_override_version"] = __version__
        profile["prompt_override_default_sha"] = sha
    else:
        raise ConfigError(f"target must be 'global' or 'profile', got {target!r}")
    config.require_valid()
    return config.save(path)


def reset_prompt(config: Config, *, path: str | Path | None = None) -> Path:
    """Clear the global and the active profile override, back to the shipped default."""
    config.data.setdefault("prompt", {})["override"] = ""
    config.data["prompt"]["override_version"] = ""
    config.data["prompt"]["override_default_sha"] = ""
    profile = config.profile()
    profile["prompt_override"] = ""
    profile["prompt_override_version"] = ""
    profile["prompt_override_default_sha"] = ""
    config.require_valid()
    return config.save(path)


__all__ = [
    "DEFAULT",
    "GLOBAL_OVERRIDE",
    "PROFILE_OVERRIDE",
    "PromptState",
    "default_fingerprint",
    "effective_prompt",
    "prompt_diff",
    "reset_prompt",
    "set_prompt",
    "stamp_written_overrides",
]
