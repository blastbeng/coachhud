"""The configuration object: defaults, merge, validation, atomic save, reload."""

from __future__ import annotations

import difflib
import os
import re
import tempfile
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from coachhud.config.migrate import MigrationError, migrate
from coachhud.config.paths import default_config_path
from coachhud.config.schema import (
    CHANNELS,
    PROFILE_FIELDS,
    SCHEMA_VERSION,
    SECTIONS,
    SECTIONS_BY_NAME,
    TABLES,
    TOP_LEVEL_KEYS,
    Field,
    defaults,
    fields_at,
)
from coachhud.config.toml_dump import dumps

PROFILE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")

PROFILE_FIELDS_BY_NAME = {field.name: field for field in PROFILE_FIELDS}


class ConfigError(ValueError):
    """One or more configuration problems, reported together."""

    def __init__(self, problems: str | Iterable[str]) -> None:
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        detail = "\n".join(f"  - {problem}" for problem in self.problems)
        super().__init__(f"invalid configuration:\n{detail}")


#: Settings a reader of the brief — or of a notebook written from it — calls by a name that
#: lives somewhere else in the schema. The schema keeps one name per setting (no aliases, no
#: second key space), so the honest answer to the wrong name is to name the right one instead
#: of stopping at "unknown section", which is a dead end for whoever copied the documented name.
MOVED_KEYS: dict[str, str] = {
    "ui.locale": "app.language",
    "ui.theme": "app.theme",
    "answer_language": "app.answer_language",
    "tts.engine": "delivery.tts_enabled (on/off) together with delivery.tts_backend (system/openai)",
    "tts.backend": "delivery.tts_backend",
    "tts.voice": "delivery.tts_voice",
    "tts.voices": "delivery.tts_voices",
    "tts.rate": "delivery.tts_rate",
    "tts.volume": "delivery.tts_volume",
    "tts.spell_numbers": "delivery.tts_spell_numbers",
    "memory.recall": "memory.enabled (recall and capture are the two halves of one switch here)",
}


def _moved(path: str) -> str:
    """Return the "it moved" note for a key documented under another name, empty otherwise."""
    if path in MOVED_KEYS:
        return f" — {path} is now {MOVED_KEYS[path]}"
    # The whole section: `[ui]` in a file whose two keys live under `[app]`.
    children = {
        legacy[len(path) + 1 :]: target
        for legacy, target in MOVED_KEYS.items()
        if legacy.startswith(f"{path}.")
    }
    if children:
        listed = ", ".join(f"{key} is now {target}" for key, target in children.items())
        return f" — {path}.* moved: {listed}"
    for legacy, target in MOVED_KEYS.items():
        # A child of a moved table (`tts.voices.ru-RU`) keeps its own leaf under the new owner.
        if path.startswith(f"{legacy}.") and " " not in target:
            return f" — {legacy}.* is now {target}{path[len(legacy) :]}"
    return ""


def _closest(subject: str, candidates: Iterable[str], *, cutoff: float = 0.7) -> str:
    """Return the nearest candidate as a "did you mean" note, empty when nothing is close."""
    known = [name for name in candidates if name and name != subject]
    matches = difflib.get_close_matches(subject, known, n=1, cutoff=cutoff)
    return f" — did you mean {matches[0]}?" if matches else ""


def _hint(path: str, candidates: Iterable[str], *, subject: str | None = None) -> str:
    """Return the note appended to an "unknown key" message: where it moved, or the nearest key.

    ``path`` is the key the user wrote and decides the "it moved" note; ``subject`` is the part
    that was actually mistyped, so an unknown *section* is compared against section names while
    an unknown *setting* is compared against full key paths.
    """
    return _moved(path) or _closest(subject or path, candidates)


def _clone(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _clone(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clone(item) for item in value]
    return value


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged = {key: _clone(value) for key, value in base.items()}
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = _deep_merge(current, value)
        else:
            merged[key] = _clone(value)
    return merged


def _coerce(field: Field, value: Any) -> Any:
    """Convert a string from the command line into the field's own type."""
    if field.kind == "list_str" and isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if field.kind == "bool" and isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
        raise ConfigError(f"{field.name}: expected a boolean, got {value!r}")
    if field.kind == "int" and isinstance(value, str):
        try:
            return int(value.strip(), 10)
        except ValueError as exc:
            raise ConfigError(f"{field.name}: expected an integer, got {value!r}") from exc
    if field.kind == "float" and isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError as exc:
            raise ConfigError(f"{field.name}: expected a number, got {value!r}") from exc
    if field.kind == "map_str" and isinstance(value, str):
        # One key per pair, `locale=voice`, because `--set` carries a single value:
        # `--set delivery.tts_voices=ru-RU=Irina,ru=Milena`.
        pairs: dict[str, str] = {}
        for pair in value.split(","):
            if not pair.strip():
                continue
            key, separator, item = pair.partition("=")
            if not separator or not key.strip():
                raise ConfigError(f"{field.name}: expected pairs like ru-RU=Irina, got {pair!r}")
            pairs[key.strip()] = item.strip()
        return pairs
    return value


def _validate_field(path: str, field: Field, value: Any) -> list[str]:
    problems: list[str] = []
    kind = field.kind

    if kind == "bool":
        if not isinstance(value, bool):
            return [f"{path}: expected true or false, got {value!r}"]
        return problems

    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            return [f"{path}: expected an integer, got {value!r}"]
        if field.minimum is not None and value < field.minimum:
            problems.append(f"{path}: {value} is below the minimum {field.minimum}")
        if field.maximum is not None and value > field.maximum:
            problems.append(f"{path}: {value} is above the maximum {field.maximum}")
        return problems

    if kind == "float":
        if isinstance(value, bool) or not isinstance(value, int | float):
            return [f"{path}: expected a number, got {value!r}"]
        if field.minimum is not None and value < field.minimum:
            problems.append(f"{path}: {value} is below the minimum {field.minimum}")
        if field.maximum is not None and value > field.maximum:
            problems.append(f"{path}: {value} is above the maximum {field.maximum}")
        return problems

    if kind == "enum":
        if not isinstance(value, str) or value not in field.choices:
            allowed = ", ".join(field.choices)
            problems.append(f"{path}: expected one of {allowed}, got {value!r}")
        return problems

    if kind == "list_str":
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            problems.append(f"{path}: expected a list of strings, got {value!r}")
        return problems

    if kind == "map_str":
        if not isinstance(value, dict):
            return [f"{path}: expected a table of strings, got {value!r}"]
        for key, item in value.items():
            if not isinstance(key, str) or not isinstance(item, str):
                problems.append(f"{path}: every entry is a string pair, got {key!r} = {item!r}")
        return problems

    if kind == "table_list":
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            return [f"{path}: expected a list of tables, got {value!r}"]
        # Each list of tables has its own rules, and they live with the subsystem that
        # owns them: an MCP server is not a model entry, and neither is a tool policy.
        if path.startswith("llamacpp.models"):
            from coachhud.llamacpp.models import validate_models

            return validate_models(value)
        from coachhud.mcpclient.spec import validate_servers

        return validate_servers(value)

    if kind == "regex":
        if not isinstance(value, str):
            return [f"{path}: expected a string, got {value!r}"]
        if value:
            try:
                re.compile(value)
            except re.error as exc:
                problems.append(f"{path}: invalid regular expression ({exc})")
        return problems

    if kind == "hotkey":
        if not isinstance(value, str):
            return [f"{path}: expected a string, got {value!r}"]
        from coachhud.triggers.hotkey import HotkeyError, parse

        try:
            parse(value)
        except HotkeyError as exc:
            problems.append(f"{path}: {exc}")
        return problems

    if not isinstance(value, str):
        problems.append(f"{path}: expected a string, got {value!r}")
    return problems


def _validate_table(path: str, fields: tuple[Field, ...], value: Any) -> list[str]:
    """Validate one nested table: its keys, then each sub-field with its own rules."""
    if not isinstance(value, dict):
        return [f"{path}: expected a table, got {value!r}"]
    problems: list[str] = []
    known = {field.name for field in fields}
    problems.extend(
        f"{path}.{key}: unknown setting"
        + _hint(f"{path}.{key}", [f"{path}.{name}" for name in known])
        for key in value
        if key not in known
    )
    for field in fields:
        if field.name not in value:
            problems.append(f"{path}.{field.name}: missing setting")
            continue
        problems.extend(_validate_field(f"{path}.{field.name}", field, value[field.name]))
    return problems


def _validate_sparse_table(path: str, fields: tuple[Field, ...], value: Any) -> list[str]:
    """Validate a sparse profile table: an absent key inherits the global value."""
    if not isinstance(value, dict):
        return [f"{path}: expected a table, got {value!r}"]
    problems: list[str] = []
    known = {field.name for field in fields}
    problems.extend(
        f"{path}.{key}: unknown setting"
        + _hint(f"{path}.{key}", [f"{path}.{name}" for name in known])
        for key in value
        if key not in known
    )
    for field in fields:
        if field.name not in value:
            continue
        problems.extend(_validate_field(f"{path}.{field.name}", field, value[field.name]))
    return problems


class Config:
    """A loaded and validated configuration tree."""

    def __init__(
        self,
        data: dict[str, Any],
        source_path: Path | None = None,
        mtime_ns: int | None = None,
    ) -> None:
        self.data = data
        self.source_path = source_path
        self._mtime_ns = mtime_ns

    # ---------------------------------------------------------------- constructors
    @classmethod
    def defaults(cls) -> Config:
        """Return the complete default configuration."""
        return cls(defaults())

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Config:
        """Merge a partial mapping onto the defaults without touching the disk."""
        return cls(_deep_merge(defaults(), data))

    # ------------------------------------------------------------------- accessors
    def get(self, path: str, default: Any = None) -> Any:
        """Read a dotted key path, e.g. ``provider.max_tokens``."""
        node: Any = self.data
        for part in path.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def section(self, name: str) -> dict[str, Any]:
        """Return one section mapping (mutable, used by the UI bindings).

        ``name`` may be a nested table's dotted path (``coach.learning``), because a table
        is a section one level deeper and every caller treats the two the same way.
        """
        table: Any = self.data
        for part in name.split("."):
            if not isinstance(table, dict) or not isinstance(table.get(part), dict):
                raise ConfigError(f"{name}: missing section")
            table = table[part]
        return table

    def profiles(self) -> dict[str, dict[str, Any]]:
        """Return the profile table."""
        table = self.data.get("profiles")
        return table if isinstance(table, dict) else {}

    @property
    def active_profile(self) -> str:
        """Name of the profile in use."""
        return str(self.data.get("active_profile", "default"))

    def profile(self, name: str | None = None) -> dict[str, Any]:
        """Return the fields of a profile, defaulting to the active one."""
        table = self.profiles().get(name or self.active_profile)
        if not isinstance(table, dict):
            raise ConfigError(f"profiles.{name or self.active_profile}: not defined")
        return table

    def activate_profile(self, name: str) -> None:
        """Switch the active profile after checking that it exists."""
        if name not in self.profiles():
            available = ", ".join(sorted(self.profiles())) or "none"
            raise ConfigError(f"profile {name!r} does not exist (available: {available})")
        self.data["active_profile"] = name

    def answer_language_code(self, name: str | None = None) -> str:
        """Return the answer language code: profile override, then app setting, then UI.

        ``profiles.<name>.answer_language`` is a free field over the global
        ``app.answer_language``; an empty value inherits the global field, and an empty
        global field follows the interface language. One resolver keeps the prompt, the
        voice channel, the spoken sample and the contradiction question in agreement.
        """
        table = self.profiles().get(name or self.active_profile)
        if isinstance(table, dict):
            code = str(table.get("answer_language", "") or "").strip()
            if code:
                return code
        code = str(self.get("app.answer_language", "") or "").strip()
        return code or str(self.get("app.language", "en"))

    def profile_coach(self, name: str | None = None) -> dict[str, Any]:
        """Return the sparse ``profiles.<name>.coach`` overrides of one profile."""
        table = self.profiles().get(name or self.active_profile)
        if not isinstance(table, dict):
            return {}
        overrides = table.get("coach")
        return overrides if isinstance(overrides, dict) else {}

    def coach_value(self, key: str, default: Any = None, profile: str | None = None) -> Any:
        """Read one coaching setting: the profile override wins, then the global value."""
        overrides = self.profile_coach(profile)
        if key in overrides:
            return overrides[key]
        return self.get(f"coach.{key}", default)

    def set_profile_coach(self, key: str, value: Any, profile: str | None = None) -> None:
        """Write one sparse coaching override for the active (or named) profile."""
        name = profile or self.active_profile
        table = self.profile(name)
        field = next(
            (item for item in PROFILE_FIELDS_BY_NAME["coach"].fields if item.name == key),
            None,
        )
        if field is None:
            allowed = [item.name for item in PROFILE_FIELDS_BY_NAME["coach"].fields]
            raise ConfigError(f"profiles.{name}.coach.{key}: unknown setting" + _hint(key, allowed))
        overrides = table.setdefault("coach", {})
        if not isinstance(overrides, dict):
            raise ConfigError(f"profiles.{name}.coach: expected a table")
        overrides[key] = _coerce(field, value)

    def clear_profile_coach(self, key: str, profile: str | None = None) -> None:
        """Remove one override, so the profile inherits the global ``[coach]`` value again."""
        name = profile or self.active_profile
        table = self.profile(name)
        overrides = table.get("coach")
        if not isinstance(overrides, dict):
            return
        overrides.pop(key, None)
        if not overrides:
            table.pop("coach", None)

    def profile_tts(self, name: str | None = None) -> dict[str, Any]:
        """Return the sparse ``profiles.<name>.tts`` voice overrides of one profile."""
        table = self.profiles().get(name or self.active_profile)
        if not isinstance(table, dict):
            return {}
        overrides = table.get("tts")
        return overrides if isinstance(overrides, dict) else {}

    def tts_value(self, key: str, default: Any = None, profile: str | None = None) -> Any:
        """Read one voice setting: the profile override wins, then ``delivery.tts_<key>``."""
        overrides = self.profile_tts(profile)
        if key in overrides:
            return overrides[key]
        return self.get(f"delivery.tts_{key}", default)

    def set_profile_tts(self, key: str, value: Any, profile: str | None = None) -> None:
        """Write one sparse voice override for the active (or named) profile."""
        name = profile or self.active_profile
        table = self.profile(name)
        fields = PROFILE_FIELDS_BY_NAME["tts"].fields
        field = next((item for item in fields if item.name == key), None)
        if field is None:
            allowed = [item.name for item in fields]
            raise ConfigError(f"profiles.{name}.tts.{key}: unknown setting" + _hint(key, allowed))
        overrides = table.setdefault("tts", {})
        if not isinstance(overrides, dict):
            raise ConfigError(f"profiles.{name}.tts: expected a table")
        overrides[key] = _coerce(field, value)

    def clear_profile_tts(self, key: str, profile: str | None = None) -> None:
        """Remove one voice override, so the profile inherits ``[delivery]`` again."""
        name = profile or self.active_profile
        table = self.profile(name)
        overrides = table.get("tts")
        if not isinstance(overrides, dict):
            return
        overrides.pop(key, None)
        if not overrides:
            table.pop("tts", None)

    # ----------------------------------------------------------------------- edits
    def set(self, path: str, value: Any) -> None:
        """Set one dotted key path, coercing command-line strings to the right type."""
        parts = path.split(".")
        if not all(parts):
            raise ConfigError(f"{path}: empty key")

        if parts[0] == "profiles":
            if len(parts) not in (3, 4):
                raise ConfigError(f"{path}: expected profiles.<name>.<field>")
            name, field_name, nested = parts[1], parts[2], (parts[3] if len(parts) == 4 else None)
            field = PROFILE_FIELDS_BY_NAME.get(field_name)
            if field is None:
                raise ConfigError(
                    f"{path}: unknown profile setting {field_name}"
                    + _hint(path, PROFILE_FIELDS_BY_NAME, subject=field_name)
                )
            if not PROFILE_NAME.fullmatch(name):
                raise ConfigError(
                    f"{path}: profile names use lowercase letters, digits, '-' and '_'"
                )
            if nested is not None:
                if field.kind != "table":
                    raise ConfigError(f"{path}: {field_name} is not a table")
                sub = next((item for item in field.fields if item.name == nested), None)
                if sub is None:
                    raise ConfigError(
                        f"{path}: unknown profile setting {nested}"
                        + _hint(
                            path,
                            [f"profiles.{name}.{field_name}.{item.name}" for item in field.fields],
                            subject=nested,
                        )
                    )
                profile = self.data.setdefault("profiles", {}).setdefault(
                    name, {item.name: _clone(item.default) for item in PROFILE_FIELDS}
                )
                table = profile.setdefault(field_name, {})
                if not isinstance(table, dict):
                    raise ConfigError(f"{path}: {field_name}: expected a table")
                table[nested] = _coerce(sub, value)
                return
            if field.kind == "table":
                raise ConfigError(
                    f"{path}: a table is edited key by key, e.g. {path}.{field.fields[0].name}"
                )
            profile = self.data.setdefault("profiles", {}).setdefault(
                name, {item.name: _clone(item.default) for item in PROFILE_FIELDS}
            )
            profile[field_name] = _coerce(field, value)
            return

        if len(parts) == 1:
            if path not in TOP_LEVEL_KEYS:
                raise ConfigError(f"{path}: unknown setting" + _hint(path, TOP_LEVEL_KEYS))
            if path == "schema_version":
                raise ConfigError("schema_version is managed by migrations, not --set")
            self.data[path] = str(value)
            return

        # A nested table is addressed by its own dotted path: `coach.learning.enabled`
        # has three parts and its owner is `coach.learning`, a section-shaped thing that
        # is not a top-level section. Any depth works, and `fields_at` answers for the
        # ones the schema knows, so an unknown owner is refused just below.
        owner = ".".join(parts[:-1])
        field_name = parts[-1]
        held = fields_at(owner)
        if not held:
            # A map holds free-form keys (`delivery.tts_voices.ru-RU`), so one of its entries
            # is addressed by its own key and is not a section. The docs and the migration
            # hint both spell the key that way, and refusing it sent the reader from a hint
            # straight into a dead end.
            parent, _, leaf = owner.rpartition(".")
            mapped = next(
                (
                    item
                    for item in fields_at(parent)
                    if item.name == leaf and item.kind == "map_str"
                ),
                None,
            )
            if mapped is not None and field_name:
                entries = self.section(parent).setdefault(leaf, {})
                entries[field_name] = str(value)
                return
            raise ConfigError(
                f"{path}: unknown section {owner}"
                + _hint(path, [*SECTIONS_BY_NAME, *TABLES], subject=owner)
            )
        field = next((item for item in held if item.name == field_name), None)
        if field is None:
            raise ConfigError(
                f"{path}: unknown setting {field_name}"
                + _hint(path, [f"{owner}.{item.name}" for item in held])
            )
        if field.kind == "table_list":
            screen = "Local model" if path.startswith("llamacpp.") else "MCP"
            raise ConfigError(
                f"{path}: a list of tables is edited in the file or in the {screen} settings screen"
            )
        if field.kind == "table":
            raise ConfigError(
                f"{path}: a table is edited key by key, e.g. {path}.{field.fields[0].name}"
            )
        self.section(owner)[field_name] = _coerce(field, value)

    # ------------------------------------------------------------------ validation
    def validate(self) -> list[str]:
        """Return every problem with this configuration, in schema order."""
        problems: list[str] = []
        data = self.data

        allowed = {*TOP_LEVEL_KEYS, *SECTIONS_BY_NAME, "profiles"}
        problems.extend(
            f"{key}: unknown top-level setting" + _hint(key, allowed)
            for key in data
            if key not in allowed
        )

        version = data.get("schema_version")
        if version != SCHEMA_VERSION:
            problems.append(
                f"schema_version: expected {SCHEMA_VERSION}, got {version!r} "
                "(run the loader so migrations can apply)"
            )

        for section in SECTIONS:
            table = data.get(section.name)
            if not isinstance(table, dict):
                problems.append(f"{section.name}: missing section")
                continue
            known = {field.name for field in section.fields}
            problems.extend(
                f"{section.name}.{key}: unknown setting"
                + _hint(f"{section.name}.{key}", [f"{section.name}.{name}" for name in known])
                for key in table
                if key not in known
            )
            for field in section.fields:
                if field.name not in table:
                    problems.append(f"{section.name}.{field.name}: missing setting")
                    continue
                path = f"{section.name}.{field.name}"
                if field.kind == "table":
                    problems.extend(_validate_table(path, field.fields, table[field.name]))
                    continue
                problems.extend(_validate_field(path, field, table[field.name]))

        channels = self.get("delivery.channels")
        if isinstance(channels, list):
            if not channels:
                problems.append("delivery.channels: at least one channel is required")
            problems.extend(
                f"delivery.channels: unknown channel {channel!r} (allowed: {', '.join(CHANNELS)})"
                for channel in channels
                if channel not in CHANNELS
            )

        muted = self.get("delivery.coach_muted")
        if isinstance(muted, list):
            problems.extend(
                f"delivery.coach_muted: unknown channel {channel!r} "
                f"(allowed: {', '.join(CHANNELS)})"
                for channel in muted
                if channel not in CHANNELS
            )

        problems.extend(self._validate_profiles())
        return problems

    def _validate_profiles(self) -> list[str]:
        problems: list[str] = []
        profiles = self.data.get("profiles")
        if not isinstance(profiles, dict) or not profiles:
            return ["profiles: at least one profile is required"]

        known = set(PROFILE_FIELDS_BY_NAME)
        for name, table in profiles.items():
            if not PROFILE_NAME.fullmatch(name):
                problems.append(
                    f"profiles.{name}: profile names use lowercase letters, digits, '-' and '_'"
                )
            if not isinstance(table, dict):
                problems.append(f"profiles.{name}: expected a table")
                continue
            problems.extend(
                f"profiles.{name}.{key}: unknown setting" for key in table if key not in known
            )
            for field in PROFILE_FIELDS:
                if field.name not in table:
                    if field.kind == "table":
                        continue
                    problems.append(f"profiles.{name}.{field.name}: missing setting")
                    continue
                if field.kind == "table":
                    problems.extend(
                        _validate_sparse_table(
                            f"profiles.{name}.{field.name}", field.fields, table[field.name]
                        )
                    )
                    continue
                problems.extend(
                    _validate_field(f"profiles.{name}.{field.name}", field, table[field.name])
                )

        if self.active_profile not in profiles:
            problems.append(f"active_profile: {self.active_profile!r} is not defined in profiles")
        return problems

    def require_valid(self) -> None:
        """Raise :class:`ConfigError` unless the configuration is valid."""
        problems = self.validate()
        if problems:
            raise ConfigError(problems)

    # -------------------------------------------------------------------- effective
    def effective(self) -> Config:
        """Return the configuration after safe mode is applied.

        Safe mode is a promise, not a hint: it disables every optional subsystem
        before anything else reads the config. It also stops the coach: a safe-mode
        run asks nothing on a timer. The ``online`` context no longer forces
        continuous mode off — the window shows the risk warning instead, and the
        player keeps the switch.
        """
        data = _clone(self.data)
        if data.get("app", {}).get("safe_mode"):
            for section in ("search", "memory", "mcp"):
                if isinstance(data.get(section), dict):
                    data[section]["enabled"] = False
            # Safe mode is a promise about what runs, not only about what is sent: the
            # coaching loop stops too, so a diagnostic session asks nothing on a timer.
            coach = data.get("coach")
            if isinstance(coach, dict):
                coach["enabled"] = False
                # The local OCR pass is optional too: safe mode disables it with the
                # other optional subsystems, and --doctor names safe mode as the reason.
                coach["ocr_enabled"] = False
        return Config(data, self.source_path, self._mtime_ns)

    # ---------------------------------------------------------------------- persist
    def to_dict(self) -> dict[str, Any]:
        """Return a deep copy of the tree for dumping."""
        return _clone(self.data)

    def to_toml(self) -> str:
        """Serialise the tree as TOML.

        An empty array of tables is dropped rather than written as ``servers = []``:
        the flattened form would make a later ``[[mcp.servers]]`` block in the same
        file unparsable, and the default (empty) is restored on load anyway.
        """
        self.require_valid()
        data = _clone(self.data)
        for section in SECTIONS:
            table = data.get(section.name)
            if not isinstance(table, dict):
                continue
            for field in section.fields:
                if field.kind == "table_list" and not table.get(field.name):
                    table.pop(field.name, None)
        return dumps(data)

    def save(self, path: str | Path | None = None) -> Path:
        """Write the configuration atomically and remember the file as the source."""
        target = Path(path).expanduser() if path else (self.source_path or default_config_path())
        target.parent.mkdir(parents=True, exist_ok=True)
        text = self.to_toml()
        handle_fd, temp_name = tempfile.mkstemp(
            prefix=".config-", suffix=".toml", dir=target.parent
        )
        try:
            with os.fdopen(handle_fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, target)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise
        self.source_path = target
        self._mtime_ns = target.stat().st_mtime_ns
        return target

    def reload_if_changed(self) -> bool:
        """Hot-reload from the source file when it changed on disk."""
        if self.source_path is None or not self.source_path.exists():
            return False
        mtime = self.source_path.stat().st_mtime_ns
        if self._mtime_ns is not None and mtime == self._mtime_ns:
            return False
        fresh = load(self.source_path, profile=self.active_profile)
        self.data = fresh.data
        self._mtime_ns = fresh._mtime_ns
        return True


def load(
    path: str | Path | None = None,
    profile: str | None = None,
    *,
    require_exists: bool = False,
) -> Config:
    """Load, migrate, merge with defaults and validate a configuration file."""
    target = Path(path).expanduser() if path else default_config_path()

    if not target.exists():
        if require_exists:
            raise ConfigError(f"configuration file {target} does not exist")
        config = Config(defaults(), target, None)
        if profile:
            config.activate_profile(profile)
        config.require_valid()
        return config

    try:
        raw = tomllib.loads(target.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{target}: invalid TOML: {exc}") from exc

    try:
        migrated = migrate(raw)
    except MigrationError as exc:
        raise ConfigError(f"{target}: {exc}") from exc

    config = Config(_deep_merge(defaults(), migrated), target, target.stat().st_mtime_ns)
    if profile:
        config.activate_profile(profile)
    config.require_valid()
    return config


def load_effective(path: str | Path | None = None, profile: str | None = None) -> Config:
    """Load a configuration and return it with safe-mode/profile rules applied."""
    return load(path, profile).effective()


__all__ = [
    "SCHEMA_VERSION",
    "Config",
    "ConfigError",
    "load",
    "load_effective",
]
