"""Declarative configuration schema: every key, its type, default and meaning.

This module is the single source of truth for the config surface. The loader,
the validator, ``--dump-config``, ``--set``, the generated reference page and
the tests all read it, so a new key is added in exactly one place.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any

from coachhud.i18n import PSEUDO_LOCALE as _PSEUDO_LOCALE
from coachhud.i18n import available_languages

SCHEMA_VERSION = 8

TOP_LEVEL_KEYS = ("schema_version", "active_profile")

CHANNELS = ("panel", "toast", "tts", "history", "clipboard")
PROFILE_CONTEXTS = ("singleplayer", "online")
PROFILE_SEARCH_MODES = ("inherit", "on", "off")

#: The synthetic windows the test harness may create, so the capture path can be validated
#: without a game being open: ``notepad`` on Windows, ``xterm`` on Linux. They are the only
#: windows the harness is allowed to put on screen, they are never a game, and the live
#: probe always offers them — which is why the probe never ends in "no candidate window"
#: just because no game is running.
SYNTHETIC_TARGETS: tuple[str, ...] = ("notepad",) if sys.platform == "win32" else ("xterm",)


@dataclass(frozen=True)
class Field:
    """One configuration key inside a section.

    ``kind = "table"`` makes it a nested TOML table instead of a scalar: the brief names
    ``coach.learning.enabled``, and a flat ``[learning]`` table could not express that
    path. ``fields`` holds the sub-keys, which is the whole difference — the loader, the
    validator, ``--set``, the form and the reference page all treat them as ordinary keys
    one level deeper.
    """

    name: str
    kind: str
    default: Any
    doc: str
    choices: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    fields: tuple[Field, ...] = ()
    #: The Default cell when the default differs by platform. The generated reference page
    #: is committed once and checked on both runners, so it must read the same on Windows
    #: and on Linux instead of being rendered from whichever machine ran the generator.
    default_doc: str = ""


@dataclass(frozen=True)
class Section:
    """A TOML table of related keys."""

    name: str
    title: str
    doc: str
    fields: tuple[Field, ...]


LEARNING_FIELDS: tuple[Field, ...] = (
    Field(
        "enabled",
        "bool",
        True,
        "Learn from the session and from the player's corrections. On by default on "
        "every profile: a coach that cannot learn from the session is not this product.",
    ),
    Field(
        "game_fact_cap",
        "int",
        200,
        "Facts kept per game. Above it the weakest and oldest are dropped.",
        minimum=1,
        maximum=5000,
    ),
    Field(
        "session_ttl_days",
        "int",
        7,
        "Days a session fact survives; 0 keeps it for the whole sitting.",
        minimum=0,
        maximum=365,
    ),
    Field(
        "prompt_facts",
        "int",
        12,
        "Facts carried by the prompt of one request, strongest first.",
        minimum=1,
        maximum=100,
    ),
    Field(
        "correction_prompts",
        "bool",
        True,
        "When the frame contradicts a learned fact, drop the contradicting advice and ask "
        "the player once instead of flipping silently between ticks.",
    ),
    Field(
        "db_path",
        "str",
        "",
        "Where the learned facts live; empty means learning.db in the data directory.",
    ),
)

SECTIONS: tuple[Section, ...] = (
    Section(
        "app",
        "Application",
        "Language, theme and the safety switch that disables every optional subsystem.",
        (
            Field(
                "language",
                "enum",
                "en",
                "UI language; a catalog is required for every value, and en-XA is the "
                "pseudo-locale the visual gate renders.",
                choices=(*available_languages(), _PSEUDO_LOCALE),
            ),
            Field("answer_language", "str", "", "Answer language; empty follows the UI language."),
            Field("theme", "str", "coachhud-dark", "Theme id from coachhud/themes."),
            Field(
                "onboarded",
                "bool",
                False,
                "The first-run walkthrough was completed; the window opens without it.",
            ),
            Field(
                "fair_play_ack",
                "bool",
                False,
                "The fair-play notice was acknowledged; it is shown once until it is.",
            ),
            Field(
                "safe_mode",
                "bool",
                False,
                "Force search, memory and MCP off for this run.",
            ),
            Field(
                "reduced_motion",
                "bool",
                False,
                "Disable fade-ins and animations across the app and the overlay.",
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
                "Whether the selected model accepts images; 'no' is listed with its reason "
                "but cannot be activated, because the coach reads the screen.",
                choices=("yes", "no", "unknown"),
            ),
            Field(
                "vision_probed",
                "map_str",
                {},
                "Vision probe results, as 'provider:model' mapped to yes or no, so an "
                "unknown capability is checked once with a tiny generated image instead "
                "of being discovered by the first request that carries a screenshot.",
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
                "Hard stop for one session, in tokens; 0 is unlimited. The counter is per "
                "provider and resets when the app starts.",
                minimum=0,
                maximum=10_000_000,
            ),
            Field(
                "budget_requests_per_session",
                "int",
                0,
                "Hard stop for one session, in model requests; 0 is unlimited. The counter is "
                "per provider and resets when the app starts.",
                minimum=0,
                maximum=100_000,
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
                "Capture backend: auto, windows_capture, mss, wayland_portal or fake.",
                choices=("auto", "windows_capture", "mss", "wayland_portal", "fake"),
            ),
            Field("target_process", "str", "", "Process name of the attached window."),
            Field("target_title_regex", "regex", "", "Title pattern of the attached window."),
            Field("target_class", "str", "", "Window class of the attached window."),
            Field("target_hwnd", "int", 0, "Native window handle, used as a cache.", minimum=0),
            Field(
                "target_handle",
                "str",
                "",
                "Native handle of the attached window or screen source, as a cache.",
            ),
            Field(
                "region",
                "str",
                "",
                "Crop of the output on a full-screen capture: 'x,y,width,height'; empty is the whole output.",
            ),
            Field(
                "portal_timeout",
                "int",
                20,
                "Seconds to wait for the desktop portal to answer one screenshot request.",
                minimum=1,
                maximum=120,
            ),
            Field(
                "stream",
                "bool",
                True,
                "On Wayland, open the ScreenCast portal stream when the optional "
                "[fast-capture] extra is importable, so the preview and a fast tick get live "
                "frames; without it the portal hands one screenshot per request.",
            ),
            Field(
                "max_width",
                "int",
                1920,
                "Downscale the frame to this width; 1920 keeps HUD and quest text readable "
                "on a 1440p window, and a lower value buys tokens by blurring small text. "
                "Never upscales.",
                minimum=320,
                maximum=7680,
            ),
            Field(
                "jpeg_quality",
                "int",
                80,
                "JPEG quality for images sent to the model.",
                minimum=30,
                maximum=100,
            ),
            Field(
                "probe_allowlist",
                "list_str",
                [],
                "Process names or title substrings the live capture probe may offer; empty "
                "offers every ordinary application window.",
            ),
            Field(
                "probe_consent",
                "bool",
                False,
                "A live capture probe was confirmed on this machine; each run still asks.",
            ),
            Field(
                "redaction",
                "list_str",
                [],
                "Rectangles painted over on every frame before anything sees it, so a chat "
                "overlay, a webcam or a name tag never reaches the model. Each entry is "
                "'left,top,width,height' as fractions of the frame (0..1), for example "
                "'0.72,0,0.28,0.20' for the top-right corner; the mask is in memory only.",
            ),
        ),
    ),
    Section(
        "probe",
        "Live probe",
        "The opportunistic live capture validation: the windows it may be pointed at. Never "
        "a gate, never automatic, never a game the app opens by itself.",
        (
            Field(
                "synthetic_targets",
                "list_str",
                list(SYNTHETIC_TARGETS),
                "Process names of the synthetic windows the test harness may create so "
                "capture can be validated with no game open. A window owned by one of them "
                "is always offered by the live probe, allowlist or not; the default is "
                "'notepad' on Windows and 'xterm' on Linux, and those are the only windows "
                "the harness itself is allowed to open. Empty means no declared target: the "
                "probe then offers ordinary windows and allowlist matches only.",
                default_doc='`["xterm"]` on Linux, `["notepad"]` on Windows',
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
                "coach_muted",
                "list_str",
                [],
                "Channels the coach never pushes advice on, while an explicit ask still "
                "uses them. Empty means the coach speaks on every active channel.",
            ),
            Field(
                "panel_anchor",
                "enum",
                "top-right",
                "Where the overlay panel sits on the monitor.",
                choices=(
                    "top-left",
                    "top-right",
                    "bottom-left",
                    "bottom-right",
                    "top-center",
                    "bottom-center",
                ),
            ),
            Field(
                "panel_monitor",
                "int",
                0,
                "Zero-based index of the monitor the panel opens on.",
                minimum=0,
                maximum=8,
            ),
            Field(
                "panel_offset_x",
                "int",
                -1,
                "Custom x in pixels from the monitor's left edge; -1 follows the anchor.",
                minimum=-1,
                maximum=16_000,
            ),
            Field(
                "panel_offset_y",
                "int",
                -1,
                "Custom y in pixels from the monitor's top edge; -1 follows the anchor.",
                minimum=-1,
                maximum=16_000,
            ),
            Field(
                "panel_width",
                "int",
                440,
                "Panel width in logical pixels; the height follows the text.",
                minimum=240,
                maximum=2000,
            ),
            Field(
                "panel_safe_margin",
                "int",
                24,
                "Distance kept from the monitor edges, below the app bar and taskbar.",
                minimum=0,
                maximum=200,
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
                "panel_font_family",
                "str",
                "",
                "Panel font family; empty follows the platform UI font.",
            ),
            Field(
                "panel_font_size",
                "int",
                14,
                "Panel font size in points; Qt scales it with the monitor DPI.",
                minimum=8,
                maximum=48,
            ),
            Field(
                "panel_theme",
                "theme",
                "",
                "Theme id for the overlay; empty follows app.theme, so the panel can stay "
                "readable over a bright scene while the window keeps its palette.",
            ),
            Field("panel_border", "bool", True, "Draw the panel border and outline."),
            Field("panel_shadow", "bool", False, "Draw a soft shadow under the panel."),
            Field(
                "panel_fade_in_ms",
                "int",
                180,
                "Fade-in duration; ignored when reduced motion is on.",
                minimum=0,
                maximum=2000,
            ),
            Field(
                "panel_auto_hide_s",
                "int",
                0,
                "Hide the panel after this many seconds; 0 keeps it on screen.",
                minimum=0,
                maximum=600,
            ),
            Field(
                "panel_always_on_top",
                "bool",
                True,
                "Keep the panel above the attached window.",
            ),
            Field(
                "panel_no_activate",
                "bool",
                True,
                "Never take focus from the game when the panel appears.",
            ),
            Field(
                "panel_template",
                "str",
                "{{answer}}",
                "Panel text; variables: answer, question, game, profile, provider, channel.",
            ),
            Field(
                "toast_monitor",
                "int",
                0,
                "Zero-based index of the monitor the toasts open on; the panel has its own.",
                minimum=0,
                maximum=8,
            ),
            Field(
                "toast_corner",
                "enum",
                "bottom-right",
                "Corner the toast stack grows from.",
                choices=(
                    "top-left",
                    "top-right",
                    "bottom-left",
                    "bottom-right",
                    "top-center",
                    "bottom-center",
                ),
            ),
            Field(
                "toast_duration_ms",
                "int",
                6000,
                "How long a toast stays on screen.",
                minimum=1000,
                maximum=60_000,
            ),
            Field(
                "toast_max_queue",
                "int",
                3,
                "Toasts kept on screen at once; the oldest leaves first.",
                minimum=1,
                maximum=10,
            ),
            Field("toast_stack", "bool", True, "Stack queued toasts instead of replacing them."),
            # A popup that vanishes on its own carries one or two lines; a longer advice
            # belongs to the panel, which is why the toast default is not the panel's six.
            Field("toast_max_lines", "int", 2, "Line cap for one toast.", minimum=1, maximum=20),
            Field(
                "toast_opacity",
                "float",
                0.95,
                "Toast background opacity, kept readable over gameplay.",
                minimum=0.2,
                maximum=1.0,
            ),
            Field(
                "toast_font_family",
                "str",
                "",
                "Toast font family; empty follows the panel font family and then the platform "
                "UI font.",
            ),
            Field(
                "toast_font_size",
                "int",
                0,
                "Toast font size in points; 0 follows the panel font size, and values under 8 "
                "render at 8. Qt scales it with the monitor DPI.",
                minimum=0,
                maximum=48,
            ),
            Field(
                "toast_margin",
                "int",
                24,
                "Distance kept from the monitor edges.",
                minimum=0,
                maximum=200,
            ),
            Field(
                "toast_width",
                "int",
                360,
                "Toast width in logical pixels.",
                minimum=200,
                maximum=1200,
            ),
            Field(
                "toast_theme",
                "theme",
                "",
                "Theme id for the popups; empty follows app.theme, independently of the overlay.",
            ),
            Field("toast_sound", "bool", False, "Play a short system sound with each toast."),
            Field(
                "toast_template",
                "str",
                "{{answer}}",
                "Toast text; the same variables as the panel template.",
            ),
            Field(
                "tts_enabled",
                "bool",
                False,
                "Speak answers through the chosen voice; switching it off mutes the voice "
                "at once and stays off across sessions.",
            ),
            Field(
                "tts_backend",
                "enum",
                "system",
                "Voice backend: the platform voice or an OpenAI-compatible /audio/speech.",
                choices=("system", "openai"),
            ),
            Field("tts_model", "str", "tts-1", "Speech model used by the openai backend."),
            Field(
                "tts_voice",
                "str",
                "alloy",
                "Default voice id: the openai voice name, or the last fallback of the chain.",
            ),
            Field(
                "tts_voices",
                "map_str",
                {},
                "Voice per locale: a locale code (ru-RU) or a base language (ru) mapped to the "
                "id the backend understands. The exact locale wins over the base language, "
                "which wins over tts_voice.",
            ),
            Field(
                "tts_rate",
                "float",
                1.0,
                "Speaking rate; 1.0 is the backend default.",
                minimum=0.5,
                maximum=2.0,
            ),
            Field(
                "tts_volume",
                "float",
                1.0,
                "Speaking volume from 0.0 to 1.0.",
                minimum=0.0,
                maximum=1.0,
            ),
            Field(
                "tts_max_chars",
                "int",
                600,
                "Characters spoken from one answer.",
                minimum=50,
                maximum=4000,
            ),
            Field(
                "tts_template",
                "str",
                "{{answer}}",
                "Spoken text; keep it short, the voice reads it aloud.",
            ),
            Field(
                "tts_sentences",
                "int",
                2,
                "Sentences the voice reads: the answer is cut here, because nobody follows "
                "a monologue while playing.",
                minimum=1,
                maximum=6,
            ),
            Field(
                "tts_spell_numbers",
                "bool",
                False,
                "Read every digit of a number one by one, for the languages in which the "
                "voice gets a number wrong.",
            ),
            Field(
                "history_max_entries",
                "int",
                500,
                "Answers kept in the local history file.",
                minimum=10,
                maximum=10_000,
            ),
            Field(
                "history_template",
                "str",
                "{{answer}}",
                "Text stored in the history for each answer.",
            ),
            Field(
                "clipboard_copy",
                "bool",
                False,
                "Allow the clipboard channel to keep the last answer on the clipboard.",
            ),
            Field(
                "clipboard_template",
                "str",
                "{{answer}}",
                "Text copied to the clipboard.",
            ),
        ),
    ),
    Section(
        "coach",
        "Coaching",
        "The continuous coach: armed by default, optional hotkeys, and what it learns.",
        (
            Field(
                "ask_hotkey",
                "hotkey",
                "",
                "Optional accelerator for Ask now, e.g. Ctrl+Alt+H; empty means no hotkey.",
            ),
            Field(
                "stop_hotkey",
                "hotkey",
                "",
                "Optional accelerator that silences the voice, e.g. Ctrl+Alt+S; empty means no "
                "hotkey, and the Stop control in the window always works.",
            ),
            Field(
                "ask_min_interval_s",
                "float",
                2.0,
                "Minimum seconds between two asks; extra clicks and key presses are ignored.",
                minimum=0.0,
                maximum=120.0,
            ),
            Field(
                "enabled",
                "bool",
                True,
                "Coach the player on a timer: look at the window again and say what to do next. "
                "On by default, on every profile, and switched off from the main window.",
            ),
            Field(
                "paused_profiles",
                "list_str",
                [],
                "Profiles whose coach the player paused. A pause is remembered across "
                "restarts and is per profile, so resuming one game never resumes another.",
            ),
            Field(
                "tick_interval_s",
                "int",
                4,
                "Seconds between two looks at the window. The coach only speaks when the "
                "screen changed and the advice is worth it.",
                minimum=1,
                maximum=600,
            ),
            Field(
                "max_asks",
                "int",
                0,
                "Stop the coach after this many advisories; 0 means it never stops on its "
                "own and only the player (or a typed pause) can end it.",
                minimum=0,
                maximum=1000,
            ),
            Field(
                "stop_on_error",
                "bool",
                False,
                "Stop the coach after a failed ask instead of pausing, backing off and "
                "retrying alone. Off by default: an unreachable provider is a typed pause.",
            ),
            Field(
                "change_threshold",
                "float",
                0.02,
                "Share of the downscaled frame that must change, or the visible text read "
                "by the local OCR pass that must differ, before the coach speaks. Under "
                "it the screen counts as static and the coach stays quiet.",
                minimum=0.0,
                maximum=1.0,
            ),
            Field(
                "debounce_ticks",
                "int",
                2,
                "Consecutive observations a change must persist before the coach speaks, "
                "so a transient flicker that returns to the previous screen is ignored. "
                "1 disables debounce.",
                minimum=1,
                maximum=60,
            ),
            Field(
                "advice_min_gap_s",
                "int",
                45,
                "Minimum seconds between two pieces of advice: the cooldown floor.",
                minimum=0,
                maximum=3600,
            ),
            Field(
                "advice_per_minute",
                "int",
                6,
                "Ceiling on advice per minute, whatever the screen does.",
                minimum=1,
                maximum=60,
            ),
            Field(
                "advice_per_hour",
                "int",
                60,
                "Ceiling on advice per hour, whatever the screen does.",
                minimum=1,
                maximum=600,
            ),
            Field(
                "frames_per_minute",
                "int",
                6,
                "Hard ceiling on frames sent to a remote model per minute.",
                minimum=1,
                maximum=120,
            ),
            Field(
                "fingerprint_ttl_s",
                "int",
                900,
                "Seconds during which an advice identical to a previous one is suppressed.",
                minimum=0,
                maximum=86_400,
            ),
            Field(
                "warmup_frames",
                "int",
                2,
                "Frames observed before the first advice, so a loading screen or a fade-in "
                "gets no advice.",
                minimum=0,
                maximum=60,
            ),
            Field(
                "stuck_after_s",
                "int",
                90,
                "Seconds without a change after which the log calls the player stuck. It "
                "lowers the cadence; it never invents advice.",
                minimum=5,
                maximum=3600,
            ),
            Field(
                "observation_window",
                "int",
                60,
                "Thumbnails kept in the rolling observation window (memory only, bounded).",
                minimum=1,
                maximum=600,
            ),
            Field(
                "ocr_enabled",
                "bool",
                True,
                "Read the frame's visible text with the optional local OCR pass (the [ocr] "
                "extra). On by default; when the engine is missing --doctor reports needs "
                "setup and the vision model still reads the screen.",
            ),
            Field(
                "ocr_languages",
                "str",
                "eng",
                "Languages the local OCR pass reads, as tesseract language codes separated "
                'by spaces, e.g. "eng" or "eng ita"; empty means eng.',
            ),
            Field(
                "session_persist",
                "bool",
                False,
                "Write the facts of this sitting to disk. Off by default, so a session "
                "leaves no trace unless the player asks for it.",
            ),
            Field(
                "learning",
                "table",
                {},
                "What the coach learned about this game and this session: on by default, "
                "local, inspectable and deletable.",
                fields=LEARNING_FIELDS,
            ),
        ),
    ),
    Section(
        "search",
        "Web search",
        "Search chain, on by default; snippets are injected as untrusted data.",
        (
            Field(
                "enabled",
                "bool",
                True,
                "Let the model search when you ask it to; on by default, off per request or here.",
            ),
            Field(
                "chain",
                "list_str",
                ["searxng", "searxng-html", "duckduckgo"],
                "Providers tried in order until one returns hits.",
            ),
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
            Field(
                "budget_s",
                "float",
                20.0,
                "Total time one request may spend searching, page fetch included.",
                minimum=2,
                maximum=120,
            ),
            Field("max_queries", "int", 2, "Queries per request.", minimum=0, maximum=5),
            Field("cache_ttl_s", "int", 900, "How long a cached result stays valid.", minimum=0),
            Field(
                "cache_max_mb",
                "int",
                16,
                "On-disk search cache cap in megabytes; 0 disables trimming.",
                minimum=0,
                maximum=512,
            ),
            Field("fetch_top_result", "bool", True, "Fetch the top page as text, size-capped."),
            Field(
                "fetch_char_cap",
                "int",
                4000,
                "Characters kept from a fetched page.",
                minimum=0,
                maximum=40_000,
            ),
            Field(
                "fetch_max_bytes",
                "int",
                400_000,
                "Bytes downloaded at most when fetching a page.",
                minimum=1_000,
                maximum=5_000_000,
            ),
            Field(
                "tavily_api_key_env",
                "str",
                "COACH_TAVILY_KEY",
                "Environment variable holding a Tavily key; empty key skips the provider.",
            ),
            Field(
                "brave_api_key_env",
                "str",
                "COACH_BRAVE_KEY",
                "Environment variable holding a Brave Search key.",
            ),
            Field(
                "serper_api_key_env",
                "str",
                "COACH_SERPER_KEY",
                "Environment variable holding a Serper key.",
            ),
            Field(
                "google_cse_api_key_env",
                "str",
                "COACH_GOOGLE_CSE_KEY",
                "Environment variable holding a Google CSE key.",
            ),
            Field(
                "google_cse_cx",
                "str",
                "",
                "Google Programmable Search engine id; required for google-cse.",
            ),
        ),
    ),
    Section(
        "memory",
        "Memory",
        "Local-first shared memory, on by default; text only, never screenshots.",
        (
            Field(
                "enabled",
                "bool",
                True,
                "Recall memories and allow explicit remembering; on by default.",
            ),
            Field(
                "backend",
                "enum",
                "sqlite",
                "Memory backend: local sqlite-vec or Chroma over HTTP.",
                choices=("sqlite", "chroma"),
            ),
            Field(
                "db_path",
                "str",
                "",
                "Memory database; empty uses the data folder memory.db.",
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
                True,
                "Store a short, redacted summary after each answer; TTL and the entry cap apply.",
            ),
            Field(
                "collections",
                "list_str",
                ["global", "game"],
                "Collections recalled, in order; 'game' means the active game profile.",
            ),
            Field(
                "weights",
                "list_str",
                [],
                "Per-collection ranking weights as name=weight; unlisted collections use 1.0.",
            ),
            Field("max_entries", "int", 5000, "Per-collection cap with eviction.", minimum=10),
            Field(
                "ttl_days",
                "int",
                30,
                "Memories older than this are dropped on write; 0 keeps them forever.",
                minimum=0,
                maximum=3650,
            ),
            Field(
                "ttl_confirmed",
                "bool",
                True,
                "The TTL has been accepted. While false — which is what an upgraded "
                "configuration with no expiry gets — old entries are counted and reported, "
                "never deleted, until the user confirms the limit once.",
            ),
            Field(
                "dedupe",
                "bool",
                True,
                "Drop a repetition of a memory already stored in the same collection.",
            ),
            Field(
                "embeddings",
                "enum",
                "local",
                "Local deterministic hashing, or the selected provider's embeddings endpoint.",
                choices=("local", "provider"),
            ),
            Field(
                "embeddings_model",
                "str",
                "",
                "Embeddings model when memory.embeddings is provider; empty reuses provider.model.",
            ),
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
            Field(
                "servers",
                "table_list",
                [],
                "MCP servers, one [[mcp.servers]] table each; see docs/mcp. They start "
                "disabled and every tool starts at 'ask'.",
            ),
        ),
    ),
    Section(
        "pipeline",
        "Ask pipeline",
        "What one ask reads, how much is kept and whether it is logged.",
        (
            Field(
                "context_files",
                "list_str",
                [],
                "Text files injected as untrusted context; relative paths resolve "
                "from the config folder.",
            ),
            Field(
                "context_char_cap",
                "int",
                8000,
                "Characters kept from the context files, in total.",
                minimum=0,
                maximum=200_000,
            ),
            Field(
                "history_turns",
                "int",
                4,
                "Previous question/answer pairs injected as untrusted history.",
                minimum=0,
                maximum=20,
            ),
            Field(
                "include_clipboard",
                "bool",
                False,
                "Ask includes the clipboard text you copied yourself; there is no "
                "background clipboard monitor.",
            ),
            Field(
                "clipboard_char_cap",
                "int",
                4000,
                "Characters kept from the clipboard text.",
                minimum=0,
                maximum=40_000,
            ),
            Field(
                "memory_char_cap",
                "int",
                3000,
                "Characters kept from the recalled memory block.",
                minimum=0,
                maximum=40_000,
            ),
            Field(
                "search_char_cap",
                "int",
                4000,
                "Characters kept from the search block.",
                minimum=0,
                maximum=40_000,
            ),
            Field("log_requests", "bool", True, "Append one redacted JSONL line per ask."),
            Field(
                "log_max_entries",
                "int",
                1000,
                "Request-log lines kept; the oldest lines are dropped first.",
                minimum=10,
                maximum=100_000,
            ),
        ),
    ),
    Section(
        "llamacpp",
        "Local model (llama.cpp)",
        "The managed llama-server: download, device, lifecycle. Weights are never shipped.",
        (
            Field(
                "binary_mode",
                "enum",
                "managed",
                "managed downloads a pinned llama-server; external points at your own binary.",
                choices=("managed", "external"),
            ),
            Field(
                "binary_path",
                "str",
                "",
                "Path of the llama-server executable when binary_mode is external.",
            ),
            Field(
                "binary_update",
                "enum",
                "notify",
                "off never checks, notify reports a newer build, auto updates when stopped.",
                choices=("off", "notify", "auto"),
            ),
            Field(
                "backend",
                "enum",
                "auto",
                "Build to download: auto picks the vendor's own (CUDA on NVIDIA, Vulkan on "
                "AMD and Intel); on an NVIDIA card both cuda and vulkan are accepted, while "
                "a build the cards cannot run is replaced by that default and reported.",
                choices=("auto", "cuda", "vulkan", "rocm", "metal", "cpu"),
            ),
            Field(
                "device_policy",
                "enum",
                "auto",
                "auto picks the GPU with the most free VRAM, manual uses device_index, "
                "split spreads the layers over several GPUs.",
                choices=("auto", "manual", "split"),
            ),
            Field("device_index", "int", -1, "GPU index for the manual policy.", minimum=-1),
            Field(
                "tensor_split",
                "list_str",
                [],
                "Layer proportions for the split policy, one weight per GPU.",
            ),
            Field(
                "vram_headroom_mb",
                "int",
                2048,
                "VRAM left to the game when a model is measured against a device.",
                minimum=0,
            ),
            Field(
                "coexistence",
                "bool",
                True,
                "With one usable GPU, apply the coexistence preset: fewer GPU layers, a "
                "smaller context, an unload after five idle minutes and a server below "
                "normal priority. Never applied when two GPUs are detected.",
            ),
            Field(
                "coexistence_notice",
                "bool",
                True,
                "Show the single-GPU cost notice on the Local model page until the user "
                "dismisses it; the same card keeps a button to show it again.",
            ),
            Field(
                "port",
                "int",
                0,
                "Loopback port; 0 asks the kernel for a free one on every start.",
                minimum=0,
                maximum=65535,
            ),
            Field(
                "startup_timeout_s",
                "int",
                60,
                "How long /health may take to answer before the start is reported as failed.",
                minimum=5,
                maximum=900,
            ),
            Field(
                "idle_unload_s",
                "int",
                0,
                "Stop the server after this many idle seconds; 0 keeps it resident.",
                minimum=0,
            ),
            Field(
                "reasoning",
                "enum",
                "off",
                "Thinking mode of the local model: off answers directly, auto lets the chat "
                "template decide, on thinks the request through before answering.",
                choices=("off", "auto", "on"),
            ),
            Field(
                "models_dir",
                "str",
                "",
                "Where the weights live; empty means <data>/models. Never inside the repository.",
            ),
            Field(
                "models",
                "table_list",
                [],
                "Local models, one [[llamacpp.models]] table each (id, repo or url or "
                "path, mmproj, context, gpu_layers, sampling, projector); empty means the "
                "shipped default entry.",
            ),
            Field("extra_args", "list_str", [], "Extra llama-server arguments, append only."),
        ),
    ),
    Section(
        "prompt",
        "Prompt",
        "System prompt override; empty means the shipped default.",
        (
            Field("override", "str", "", "Full system prompt replaced by this text when set."),
            Field(
                "override_version",
                "str",
                "",
                "App version that saved the override, reported next to it and never "
                "overwritten by a new default.",
            ),
            Field(
                "override_default_sha",
                "str",
                "",
                "Fingerprint of the shipped default when the override was saved: the window "
                "reports 'default updated' only when the default's text really differs.",
            ),
        ),
    ),
)

#: Coaching keys that stay global: the hotkeys are accelerators for the window, ``enabled``
#: is the one switch the player owns, the pause list is already keyed by profile, and what
#: the sitting persists and learns is a property of the coach itself, not of a game.
COACH_GLOBAL_ONLY: tuple[str, ...] = (
    "ask_hotkey",
    "stop_hotkey",
    "enabled",
    "paused_profiles",
    "session_persist",
    "learning",
)

#: The coaching keys a profile may override: cadence, threshold, caps and the stuck window.
#: An absent key inherits the global ``[coach]`` value; the profile table is a sparse layer.
COACH_OVERRIDE_FIELDS: tuple[Field, ...] = tuple(
    field
    for section in SECTIONS
    if section.name == "coach"
    for field in section.fields
    if field.name not in COACH_GLOBAL_ONLY
)

#: The voice keys a profile may override: the voice itself and the speech rate. An absent key
#: inherits the global ``delivery.tts_voice`` / ``delivery.tts_rate`` value; the table is a
#: sparse layer, exactly like ``coach``. TTS is the low-vision path, so the voice a player
#: relies on is remembered per profile and not re-chosen on every game switch.
TTS_OVERRIDE_FIELDS: tuple[Field, ...] = (
    Field(
        "voice",
        "str",
        "",
        "Voice for this profile; empty inherits the voice resolved for the answer language.",
    ),
    Field(
        "rate",
        "float",
        1.0,
        "Speech rate for this profile; absent inherits delivery.tts_rate.",
        minimum=0.5,
        maximum=2.0,
    ),
)

PROFILE_FIELDS: tuple[Field, ...] = (
    Field("game", "str", "", "Human name of the game this profile is for."),
    Field(
        "answer_language",
        "str",
        "",
        "Answer language for this profile; empty inherits app.answer_language.",
    ),
    Field(
        "context",
        "enum",
        "singleplayer",
        "Play context; online keeps the coach armed, shows a one-time warning about the "
        "game's terms and is excluded from every automated validation.",
        choices=PROFILE_CONTEXTS,
    ),
    Field(
        "prompt_override",
        "str",
        "",
        "System prompt for this profile; empty inherits the global override or the default.",
    ),
    Field(
        "prompt_override_version",
        "str",
        "",
        "App version that saved the profile override.",
    ),
    Field(
        "prompt_override_default_sha",
        "str",
        "",
        "Fingerprint of the shipped default when the profile override was saved.",
    ),
    Field(
        "search",
        "enum",
        "inherit",
        "Web search for this profile: follow the global switch, force it on, or force it off.",
        choices=PROFILE_SEARCH_MODES,
    ),
    Field(
        "coach",
        "table",
        {},
        "Coaching cadence and cap overrides for this profile; an unset key inherits the "
        "global [coach] value.",
        fields=COACH_OVERRIDE_FIELDS,
    ),
    Field(
        "tts",
        "table",
        {},
        "Voice and speech rate overrides for this profile; an unset key inherits the "
        "global [delivery] value.",
        fields=TTS_OVERRIDE_FIELDS,
    ),
)

SECTIONS_BY_NAME = {section.name: section for section in SECTIONS}

# Nested tables: a dotted path and its sub-keys, in schema order. `coach.learning` is the
# only one the brief names, and `fields_at()` is what makes the loader, `--set`, the form
# and the reference page treat it as a section one level deeper instead of a special case.
TABLES: dict[str, tuple[Field, ...]] = {
    f"{section.name}.{field.name}": field.fields
    for section in SECTIONS
    for field in section.fields
    if field.kind == "table" and field.fields
}

TABLE_CHOICES: dict[str, tuple[str, ...]] = {
    f"{section.name}.{field.name}": field.choices
    for section in SECTIONS
    for field in section.fields
    if field.kind == "table"
}


def fields_at(path: str) -> tuple[Field, ...]:
    """Return the fields one section or nested table owns, empty for an unknown path.

    ``"app"`` is a section; ``"coach.learning"`` is a table inside one. Both answer with
    their own keys, so a caller never has to know which of the two it holds.
    """
    if path in TABLES:
        return TABLES[path]
    section = SECTIONS_BY_NAME.get(path)
    return section.fields if section is not None else ()


def _table_default(field: Field) -> dict[str, Any]:
    """Return the default table of a ``kind = "table"`` field, sub-keys in schema order."""
    return {sub.name: _copy_default(sub.default) for sub in field.fields}


def defaults() -> dict[str, Any]:
    """Return a fresh defaults mapping in schema order."""
    data: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "active_profile": "default"}
    for section in SECTIONS:
        data[section.name] = {
            field.name: _table_default(field)
            if field.kind == "table"
            else _copy_default(field.default)
            for field in section.fields
        }
    data["profiles"] = {
        "default": {field.name: _copy_default(field.default) for field in PROFILE_FIELDS}
    }
    return data


def _copy_default(value: Any) -> Any:
    """Return a default the caller may mutate: containers are copied, scalars are shared.

    A ``{}`` in the schema is a single object, so without this the map of every
    ``Config.defaults()`` was the schema's own: writing ``delivery.tts_voices`` in one
    configuration rewrote the default, and every other configuration in the process saw
    the change. Lists are copied item by item for the same reason — a list of tables
    would otherwise share its dicts.
    """
    if isinstance(value, dict):
        return {key: _copy_default(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy_default(item) for item in value]
    return value


def all_paths() -> list[str]:
    """Return every dotted key path in schema order, profiles excluded."""
    paths = list(TOP_LEVEL_KEYS)
    for section in SECTIONS:
        for field in section.fields:
            if field.kind == "table":
                paths.extend(f"{section.name}.{field.name}.{sub.name}" for sub in field.fields)
                continue
            paths.append(f"{section.name}.{field.name}")
    paths.append("profiles.<name>")
    return paths


__all__ = [
    "CHANNELS",
    "COACH_OVERRIDE_FIELDS",
    "PROFILE_CONTEXTS",
    "PROFILE_FIELDS",
    "PROFILE_SEARCH_MODES",
    "SCHEMA_VERSION",
    "SECTIONS",
    "SECTIONS_BY_NAME",
    "TOP_LEVEL_KEYS",
    "TTS_OVERRIDE_FIELDS",
    "Field",
    "Section",
    "all_paths",
    "defaults",
]
