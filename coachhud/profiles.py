"""Game profiles: the small layer between the shared configuration and one game.

A profile is not a copy of the configuration. It holds the documented fields the schema
declares — the game's name, the answer language, the play context, the prompt override and
its version, and the per-profile search mode — and everything else (provider, capture
target, channels, memory) stays shared. That is what keeps one attached window and one set of channels, and
what makes switching a profile a cheap, honest operation instead of a second configuration.

``context`` is the fair-play lever, so this module is the only place that writes it: an
``online`` profile keeps the coach armed — it is the main feature and the app never switches
it off — shows a one-time warning about the game's terms, is excluded from every automated
validation, and the screen asks for confirmation before the flag is set.

The functions here are pure configuration edits: no Qt, no disk. The window applies them to
its in-memory tree and persists with the normal save path, which is why a test can exercise
every rule without a display.
"""

from __future__ import annotations

from dataclasses import dataclass

from coachhud.config.model import PROFILE_NAME, Config, ConfigError
from coachhud.config.schema import PROFILE_CONTEXTS

#: The profile nobody can remove or rename: it is the fallback the app starts on.
ROOT_PROFILE = "default"

#: How many profiles the window lists before it stops explaining and starts warning about
#: a configuration nobody can read. Not a limit: a corridor, not a wall.
MANY_PROFILES = 32


class ProfileError(ValueError):
    """A profile action the user has to read: a bad name, or one that would lose a game."""


@dataclass(frozen=True)
class Profile:
    """One profile as the screen shows it: name, game, play context, and whether it is live."""

    name: str
    game: str
    context: str
    search: str
    active: bool
    answer_language: str = ""
    coach_keys: tuple[str, ...] = ()
    tts_keys: tuple[str, ...] = ()

    @property
    def online(self) -> bool:
        return self.context == "online"

    @property
    def label(self) -> str:
        """Return the name a user reads: the game when it exists, the key otherwise."""
        return self.game or self.name

    def describe(self) -> str:
        parts = [self.context]
        if self.answer_language:
            parts.append(f"answers in {self.answer_language}")
        if self.coach_keys:
            parts.append(f"coach overrides: {', '.join(self.coach_keys)}")
        if self.tts_keys:
            parts.append(f"voice overrides: {', '.join(self.tts_keys)}")
        if self.active:
            parts.append("active")
        return f"{self.name}: {self.label} ({', '.join(parts)})"


def _table(config: Config) -> dict[str, dict[str, object]]:
    table = config.data.setdefault("profiles", {})
    if not isinstance(table, dict):
        raise ProfileError("profiles: the configuration table is not a table")
    return table


def check_name(name: str) -> str:
    """Return the validated profile name, or raise with the rule in the message."""
    candidate = name.strip()
    if not candidate:
        raise ProfileError("a profile needs a name")
    if not PROFILE_NAME.fullmatch(candidate):
        raise ProfileError(
            f"{candidate!r}: profile names use lowercase letters, digits, '-' and '_'"
        )
    return candidate


def _override_keys(table: object) -> tuple[str, ...]:
    """Return the set override keys of one sparse profile table, sorted for a stable print."""
    if not isinstance(table, dict):
        return ()
    return tuple(sorted(str(key) for key in table))


def summaries(config: Config) -> tuple[Profile, ...]:
    """Return every profile in the order the user reads them: ``default`` first."""
    active = config.active_profile
    rows: list[Profile] = []
    for name, fields in _table(config).items():
        if not isinstance(fields, dict):  # pragma: no cover - validation refuses this
            continue
        rows.append(
            Profile(
                name=str(name),
                game=str(fields.get("game", "") or ""),
                context=str(fields.get("context", "singleplayer") or "singleplayer"),
                search=str(fields.get("search", "inherit") or "inherit"),
                active=str(name) == active,
                answer_language=str(fields.get("answer_language", "") or ""),
                coach_keys=_override_keys(fields.get("coach")),
                tts_keys=_override_keys(fields.get("tts")),
            )
        )
    rows.sort(key=lambda row: (row.name != ROOT_PROFILE, row.name))
    return tuple(rows)


def find(config: Config, name: str) -> Profile:
    """Return one profile, or raise :class:`ProfileError` with the list of the real ones."""
    for profile in summaries(config):
        if profile.name == name:
            return profile
    available = ", ".join(profile.name for profile in summaries(config)) or "none"
    raise ProfileError(f"profile {name!r} does not exist (available: {available})")


def create(config: Config, name: str, *, game: str = "", context: str = "singleplayer") -> Profile:
    """Add a profile, or raise when the name is taken or the context is not a real one."""
    candidate = check_name(name)
    if candidate in _table(config):
        raise ProfileError(f"profile {candidate!r} already exists")
    if len(_table(config)) >= MANY_PROFILES:  # pragma: no cover - a guard, not a path
        raise ProfileError(f"{MANY_PROFILES} profiles are enough: remove one first")
    config.set(f"profiles.{candidate}.game", game)
    config.set(f"profiles.{candidate}.context", _context(context))
    return find(config, candidate)


def rename(config: Config, old: str, new: str) -> Profile:
    """Move a profile and its fields to a new key, keeping it active when it was."""
    source = find(config, old)
    if source.name == ROOT_PROFILE:
        raise ProfileError(f"{ROOT_PROFILE!r} cannot be renamed: it is the fallback profile")
    target = check_name(new)
    if target == source.name:
        return source
    if target in _table(config):
        raise ProfileError(f"profile {target!r} already exists")
    table = _table(config)
    fields = dict(table[source.name])
    table[target] = fields
    del table[source.name]
    if config.active_profile == source.name:
        config.activate_profile(target)
    return find(config, target)


def remove(config: Config, name: str) -> None:
    """Delete a profile. The fallback cannot go, and neither can the one in use."""
    profile = find(config, name)
    if profile.name == ROOT_PROFILE:
        raise ProfileError(f"{ROOT_PROFILE!r} cannot be removed: it is the fallback profile")
    if profile.active:
        raise ProfileError(
            f"{profile.name!r} is the active profile: switch to another one before removing it"
        )
    del _table(config)[profile.name]


def switch(config: Config, name: str) -> Profile:
    """Make a profile active. The caller decides whether the change is persisted."""
    profile = find(config, name)
    config.activate_profile(profile.name)
    return find(config, profile.name)


def set_context(config: Config, name: str, context: str) -> Profile:
    """Set the play context of a profile: the fair-play flag, with its two real values."""
    profile = find(config, name)
    config.set(f"profiles.{profile.name}.context", _context(context))
    return find(config, profile.name)


def set_game(config: Config, name: str, game: str) -> Profile:
    """Set the human name of the game a profile is for."""
    profile = find(config, name)
    config.set(f"profiles.{profile.name}.game", game.strip())
    return find(config, profile.name)


def set_answer_language(config: Config, name: str, language: str) -> Profile:
    """Set the answer language of a profile; empty inherits the global answer language."""
    profile = find(config, name)
    config.set(f"profiles.{profile.name}.answer_language", language.strip())
    return find(config, profile.name)


def _context(value: str) -> str:
    text = str(value or "").strip()
    if text not in PROFILE_CONTEXTS:
        options = " or ".join(PROFILE_CONTEXTS)
        raise ProfileError(f"{text!r} is not a play context: use {options}")
    return text


def ensure_root(config: Config) -> None:
    """Make sure the fallback profile exists; a hand-edited file may have dropped it."""
    try:
        config.profile(ROOT_PROFILE)
    except ConfigError:
        config.set(f"profiles.{ROOT_PROFILE}.game", "")


__all__ = [
    "MANY_PROFILES",
    "ROOT_PROFILE",
    "Profile",
    "ProfileError",
    "check_name",
    "create",
    "ensure_root",
    "find",
    "remove",
    "rename",
    "set_answer_language",
    "set_context",
    "set_game",
    "summaries",
    "switch",
]
