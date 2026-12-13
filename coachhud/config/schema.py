"""Declarative configuration schema: every key, its type, default and meaning.

This module is the single source of truth for the config surface. The loader,
the validator, ``--dump-config``, ``--set``, the generated reference page and
the tests all read it, so a new key is added in exactly one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1

TOP_LEVEL_KEYS = ("schema_version", "active_profile")

CHANNELS = ("panel", "toast", "tts", "history", "clipboard")
PROFILE_CONTEXTS = ("singleplayer", "online")


@dataclass(frozen=True)
class Field:
    """One configuration key inside a section."""

    name: str
    kind: str
    default: Any
    doc: str
    choices: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None


@dataclass(frozen=True)
class Section:
    """A TOML table of related keys."""

    name: str
    title: str
    doc: str
    fields: tuple[Field, ...]


SECTIONS: tuple[Section, ...] = (
    Section(
        "app",
        "Application",
        "Language, theme and the safety switch that disables every optional subsystem.",
        (
            Field("language", "enum", "en", "UI language.", choices=("en", "it")),
            Field("answer_language", "str", "", "Answer language; empty follows the UI language."),
            Field("theme", "str", "visual-studio-dark", "Theme id from coachhud/themes."),
            Field(
                "safe_mode",
                "bool",
                False,
                "Force search, memory and MCP off for this run.",
            ),
        ),
    ),
    Section(
        "provider",
        "Provider",
        "Which model answers, how it is reached and how much it may spend.",
        (
            Field("id", "str", "echo", "Provider id from the catalog."),
            Field(
                "model",
                "str",
                "",
                "Model preset used for requests; empty uses the provider default.",
            ),
            Field("base_url", "str", "", "Override the catalog base URL; empty uses the catalog."),
            Field(
                "api_key",
                "str",
                "",
                "Plaintext API key, opt-in only; prefer the keyring or the environment.",
            ),
            Field(
                "api_key_env",
                "str",
                "COACH_API_KEY",
                "Environment variable read when the key is not in the keyring.",
            ),
            Field(
                "api_key_storage",
                "enum",
                "keyring",
                "Where the API key lives: OS keyring, environment only, or local plaintext.",
                choices=("keyring", "env", "plaintext"),
            ),
            Field("region", "str", "", "Cloud region; empty uses the provider default."),
            Field(
                "api_version",
                "str",
                "",
                "API version for providers that require one (Azure OpenAI).",
            ),
            Field(
                "vision",
                "enum",
                "unknown",
                "Whether the selected model accepts images.",
                choices=("yes", "no", "unknown"),
            ),
            Field(
                "max_tokens", "int", 700, "Maximum tokens in one answer.", minimum=1, maximum=8000
            ),
            Field("temperature", "float", 0.4, "Sampling temperature.", minimum=0.0, maximum=2.0),
            Field(
                "timeout_s", "float", 60.0, "Request timeout in seconds.", minimum=1, maximum=600
            ),
            Field(
                "retries",
                "int",
                1,
                "Retries on 5xx and timeouts; never on 4xx.",
                minimum=0,
                maximum=3,
            ),
            Field(
                "budget_tokens_per_session",
                "int",
                200_000,
                "Hard stop for one session, in tokens.",
                minimum=0,
                maximum=10_000_000,
            ),
        ),
    ),
    Section(
        "capture",
        "Capture",
        "Which backend reads the attached window and how much it downsizes.",
        (
            Field(
                "backend",
                "enum",
                "auto",
                "Capture backend: auto, windows_capture, mss or fake.",
                choices=("auto", "windows_capture", "mss", "fake"),
            ),
            Field("target_process", "str", "", "Process name of the attached window."),
            Field("target_title_regex", "regex", "", "Title pattern of the attached window."),
            Field("target_class", "str", "", "Window class of the attached window."),
            Field("target_hwnd", "int", 0, "Native window handle, used as a cache.", minimum=0),
            Field("client_area_only", "bool", True, "Never capture window borders and title bar."),
            Field("max_width", "int", 1280, "Downscale to this width.", minimum=320, maximum=7680),
            Field(
                "jpeg_quality",
                "int",
                80,
                "JPEG quality for images sent to the model.",
                minimum=30,
                maximum=100,
            ),
        ),
    ),
    Section(
        "delivery",
        "Delivery",
        "How an answer reaches the player, and how loud it is.",
        (
            Field(
                "channels",
                "list_str",
                ["panel"],
                "Active channels; no channel ever takes focus from the game.",
            ),
            Field(
                "panel_anchor",
                "enum",
                "top-right",
                "Where the overlay panel sits on the monitor.",
                choices=("top-left", "top-right", "bottom-left", "bottom-right", "top-center"),
            ),
            Field(
                "panel_opacity",
                "float",
                0.85,
                "Overlay opacity, kept readable over gameplay.",
                minimum=0.2,
                maximum=1.0,
            ),
            Field("panel_max_lines", "int", 6, "Line cap for the panel.", minimum=1, maximum=40),
            Field(
                "toast_duration_ms",
                "int",
                6000,
                "How long a toast stays on screen.",
                minimum=1000,
                maximum=60_000,
            ),
            Field("tts_enabled", "bool", False, "Speak answers through the system voice."),
            Field("clipboard_copy", "bool", False, "Keep the last answer on the clipboard."),
        ),
    ),
    Section(
        "triggers",
        "Triggers",
        "Ask now is always a click; the hotkey and continuous mode are optional.",
        (
            Field(
                "ask_hotkey",
                "str",
                "",
                "Optional accelerator for Ask now; empty means no hotkey.",
            ),
            Field(
                "continuous_enabled",
                "bool",
                False,
                "Re-ask on a timer. Off by default, also for online profiles.",
            ),
            Field(
                "continuous_interval_s",
                "int",
                30,
                "Seconds between continuous asks.",
                minimum=5,
                maximum=600,
            ),
        ),
    ),
    Section(
        "search",
        "Web search",
        "Opt-in search chain; snippets are injected as untrusted data.",
        (
            Field("enabled", "bool", False, "Let the model search when you ask it to."),
            Field("searxng_url", "str", "", "SearXNG base URL; empty falls back to the env var."),
            Field(
                "searxng_url_env",
                "str",
                "COACH_SEARXNG_URL",
                "Environment variable holding the SearXNG URL.",
            ),
            Field(
                "max_results",
                "int",
                5,
                "Hits per query; capped at 10.",
                minimum=1,
                maximum=10,
            ),
            Field("timeout_s", "float", 8.0, "Per-query timeout.", minimum=1, maximum=60),
            Field("max_queries", "int", 2, "Queries per request.", minimum=0, maximum=5),
            Field("cache_ttl_s", "int", 900, "How long a cached result stays valid.", minimum=0),
            Field("fetch_top_result", "bool", True, "Fetch the top page as text, size-capped."),
            Field(
                "fetch_char_cap",
                "int",
                4000,
                "Characters kept from a fetched page.",
                minimum=0,
                maximum=40_000,
            ),
        ),
    ),
    Section(
        "memory",
        "Memory",
        "Local-first shared memory; text only, never screenshots.",
        (
            Field("enabled", "bool", False, "Recall memories and allow explicit remembering."),
            Field(
                "backend",
                "enum",
                "sqlite",
                "Memory backend: local sqlite-vec or Chroma over HTTP.",
                choices=("sqlite", "chroma"),
            ),
            Field(
                "chroma_url", "str", "", "Chroma HTTP endpoint; empty falls back to the env var."
            ),
            Field("chroma_url_env", "str", "COACH_CHROMA_URL", "Environment variable for Chroma."),
            Field("top_k", "int", 5, "Memories injected per request.", minimum=1, maximum=20),
            Field(
                "min_similarity",
                "float",
                0.2,
                "Similarity floor for a memory to be used.",
                minimum=0.0,
                maximum=1.0,
            ),
            Field(
                "autocapture",
                "bool",
                False,
                "Store a short summary after each answer.",
            ),
            Field(
                "collections",
                "list_str",
                ["global", "profile:default"],
                "Collections recalled, in order.",
            ),
            Field("max_entries", "int", 5000, "Per-collection cap with eviction.", minimum=10),
        ),
    ),
    Section(
        "mcp",
        "MCP",
        "Client-side MCP support; every server is third-party code and starts disabled.",
        (
            Field("enabled", "bool", False, "Global MCP switch."),
            Field(
                "max_tool_iterations",
                "int",
                3,
                "Tool rounds per request, capped at 8.",
                minimum=0,
                maximum=8,
            ),
            Field(
                "max_calls_per_hour",
                "int",
                60,
                "Tool calls allowed in one hour.",
                minimum=0,
                maximum=10_000,
            ),
            Field("call_timeout_s", "float", 30.0, "Per-call timeout.", minimum=1, maximum=300),
            Field(
                "output_char_cap",
                "int",
                4000,
                "Characters kept from one tool output.",
                minimum=200,
                maximum=40_000,
            ),
        ),
    ),
    Section(
        "prompt",
        "Prompt",
        "System prompt override; empty means the shipped default.",
        (Field("override", "str", "", "Full system prompt replaced by this text when set."),),
    ),
)

PROFILE_FIELDS: tuple[Field, ...] = (
    Field("game", "str", "", "Human name of the game this profile is for."),
    Field(
        "context",
        "enum",
        "singleplayer",
        "Play context; online starts with continuous mode disabled and a warning.",
        choices=PROFILE_CONTEXTS,
    ),
)

SECTIONS_BY_NAME = {section.name: section for section in SECTIONS}


def defaults() -> dict[str, Any]:
    """Return a fresh defaults mapping in schema order."""
    data: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "active_profile": "default"}
    for section in SECTIONS:
        data[section.name] = {field.name: _copy_default(field.default) for field in section.fields}
    data["profiles"] = {
        "default": {field.name: _copy_default(field.default) for field in PROFILE_FIELDS}
    }
    return data


def _copy_default(value: Any) -> Any:
    return list(value) if isinstance(value, list) else value


def all_paths() -> list[str]:
    """Return every dotted key path in schema order, profiles excluded."""
    paths = list(TOP_LEVEL_KEYS)
    for section in SECTIONS:
        paths.extend(f"{section.name}.{field.name}" for field in section.fields)
    paths.append("profiles.<name>")
    return paths


__all__ = [
    "CHANNELS",
    "PROFILE_CONTEXTS",
    "PROFILE_FIELDS",
    "SCHEMA_VERSION",
    "SECTIONS",
    "SECTIONS_BY_NAME",
    "TOP_LEVEL_KEYS",
    "Field",
    "Section",
    "all_paths",
    "defaults",
]
