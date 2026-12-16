"""Load and validate provider catalog files."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from typing import Any

from coachhud.catalog.model import (
    AUTH_KINDS,
    CAPABILITY_STATES,
    FAMILIES,
    STREAMING_STATES,
    TIERS,
    CatalogError,
    ModelPreset,
    ProviderSpec,
)

DEFAULT_DIRECTORY = Path(__file__).resolve().parent / "providers"
PROVIDER_ID = re.compile(r"[a-z0-9][a-z0-9._-]*")

REQUIRED_KEYS = ("id", "label", "family", "tier", "base_url", "docs_url")
OPTIONAL_KEYS = (
    "auth",
    "chat_path",
    "models_path",
    "embeddings_path",
    "speech_path",
    "api_key_env",
    "api_version",
    "region",
    "headers",
    "vision",
    "streaming",
    "embeddings",
    "tts",
    "notes",
)


def _problem(problems: list[str], path: Path, message: str) -> None:
    problems.append(f"{path.name}: {message}")


def _string(data: dict[str, Any], key: str, problems: list[str], path: Path) -> str:
    value = data.get(key, "")
    if not isinstance(value, str):
        _problem(problems, path, f"{key} must be a string")
        return ""
    return value


def load_toml(path: Path) -> ProviderSpec:
    """Parse one provider file and validate it completely."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise CatalogError(f"{path.name}: invalid TOML: {exc}") from exc
    except OSError as exc:  # pragma: no cover - filesystem problem
        raise CatalogError(f"{path.name}: cannot read: {exc}") from exc

    problems: list[str] = []
    for key in REQUIRED_KEYS:
        if key not in data:
            _problem(problems, path, f"missing required key {key}")
    known = set(REQUIRED_KEYS) | set(OPTIONAL_KEYS) | {"capabilities", "models"}
    problems.extend(f"{path.name}: unknown key {key}" for key in data if key not in known)

    provider_id = _string(data, "id", problems, path)
    if provider_id and not PROVIDER_ID.fullmatch(provider_id):
        _problem(problems, path, f"id {provider_id!r} must be lowercase letters, digits, '.', '-'")
    if provider_id and provider_id != path.stem:
        _problem(problems, path, f"id {provider_id!r} does not match the file name")

    family = _string(data, "family", problems, path)
    if family and family not in FAMILIES:
        _problem(problems, path, f"family {family!r} is not one of {', '.join(FAMILIES)}")

    tier = _string(data, "tier", problems, path)
    if tier and tier not in TIERS:
        _problem(problems, path, f"tier {tier!r} is not one of {', '.join(TIERS)}")

    auth = _string(data, "auth", problems, path) or "api_key"
    if auth not in AUTH_KINDS:
        _problem(problems, path, f"auth {auth!r} is not one of {', '.join(AUTH_KINDS)}")

    base_url = _string(data, "base_url", problems, path)
    if base_url and not base_url.startswith(("http://", "https://")):
        _problem(problems, path, "base_url must start with http:// or https://")

    docs_url = _string(data, "docs_url", problems, path)
    if docs_url and not docs_url.startswith("https://"):
        _problem(problems, path, "docs_url must be a public https:// URL")

    headers = data.get("headers", {})
    if not isinstance(headers, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in headers.items()
    ):
        _problem(problems, path, "headers must be a table of strings")
        headers = {}

    capabilities = data.get("capabilities", {})
    if not isinstance(capabilities, dict):
        _problem(problems, path, "capabilities must be a table")
        capabilities = {}
    vision = str(capabilities.get("vision", data.get("vision", "unknown")))
    streaming = str(capabilities.get("streaming", data.get("streaming", "native")))
    embeddings = str(capabilities.get("embeddings", data.get("embeddings", "no")))
    tts = str(capabilities.get("tts", data.get("tts", "unknown")))
    if vision not in CAPABILITY_STATES:
        _problem(problems, path, f"capabilities.vision {vision!r} is not yes/no/unknown")
    if embeddings not in CAPABILITY_STATES:
        _problem(problems, path, f"capabilities.embeddings {embeddings!r} is not yes/no/unknown")
    if tts not in CAPABILITY_STATES:
        _problem(problems, path, f"capabilities.tts {tts!r} is not yes/no/unknown")
    if streaming not in STREAMING_STATES:
        _problem(problems, path, f"capabilities.streaming {streaming!r} is not native/aggregated")

    models = _load_models(data.get("models", []), problems, path)

    if problems:
        raise CatalogError(problems)

    return ProviderSpec(
        id=provider_id,
        label=_string(data, "label", problems, path),
        family=family,
        tier=tier,
        base_url=base_url,
        auth=auth,
        chat_path=_string(data, "chat_path", problems, path),
        models_path=_string(data, "models_path", problems, path),
        embeddings_path=_string(data, "embeddings_path", problems, path) or "/embeddings",
        speech_path=_string(data, "speech_path", problems, path) or "/audio/speech",
        api_key_env=_string(data, "api_key_env", problems, path),
        api_version=_string(data, "api_version", problems, path),
        region=_string(data, "region", problems, path),
        headers=dict(headers),
        models=models,
        vision=vision,
        streaming=streaming,
        embeddings=embeddings,
        tts=tts,
        docs_url=docs_url,
        notes=_string(data, "notes", problems, path),
        source=str(path),
    )


def _load_models(raw: object, problems: list[str], path: Path) -> tuple[ModelPreset, ...]:
    if not isinstance(raw, list) or not raw:
        _problem(problems, path, "at least one [[models]] entry is required")
        return ()

    presets: list[ModelPreset] = []
    for index, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict):
            _problem(problems, path, f"models[{index}] must be a table")
            continue
        model_id = entry.get("id")
        if not isinstance(model_id, str) or not model_id:
            _problem(problems, path, f"models[{index}].id is required")
            continue
        vision = str(entry.get("vision", "unknown"))
        if vision not in CAPABILITY_STATES:
            _problem(problems, path, f"models[{index}].vision must be yes/no/unknown")
        presets.append(
            ModelPreset(
                id=model_id,
                label=str(entry.get("label", "")),
                vision=vision,
                default=bool(entry.get("default", False)),
            )
        )

    if presets and not any(preset.default for preset in presets):
        first = presets[0]
        presets[0] = ModelPreset(first.id, first.label, first.vision, default=True)
    defaults = [preset for preset in presets if preset.default]
    if len(defaults) > 1:
        _problem(problems, path, "only one model may be marked default")
    return tuple(presets)


def load_catalog(directory: Path | None = None) -> dict[str, ProviderSpec]:
    """Load every ``*.toml`` in ``directory``, keyed by provider id."""
    root = Path(directory) if directory else DEFAULT_DIRECTORY
    if not root.is_dir():
        raise CatalogError(f"provider directory {root} does not exist")

    catalog: dict[str, ProviderSpec] = {}
    for path in sorted(root.glob("*.toml")):
        spec = load_toml(path)
        if spec.id in catalog:
            raise CatalogError(f"duplicate provider id {spec.id!r} in {path.name}")
        catalog[spec.id] = spec

    if not catalog:
        raise CatalogError(f"no provider files in {root}")
    return catalog


@cache
def catalog_ids() -> tuple[str, ...]:
    """Return the sorted ids of the bundled catalog."""
    return tuple(sorted(load_catalog()))


def get_spec(provider_id: str, directory: Path | None = None) -> ProviderSpec:
    """Return one bundled provider, or raise with the available ids."""
    catalog = load_catalog(directory)
    try:
        return catalog[provider_id]
    except KeyError:
        available = ", ".join(sorted(catalog))
        raise CatalogError(f"unknown provider {provider_id!r} (available: {available})") from None


def specs(directory: Path | None = None) -> Iterable[ProviderSpec]:
    """Return the catalog entries sorted by id."""
    catalog = load_catalog(directory)
    return [catalog[key] for key in sorted(catalog)]


__all__ = ["catalog_ids", "get_spec", "load_catalog", "load_toml", "specs"]
