"""The ask pipeline: capture, prompt, provider, delivery, log.

``Pipeline.ask`` is the single entry point every caller uses — the Ask now button,
the optional hotkey, continuous mode and ``coachhud --ask``. It reads the pixels of
the attached window, wraps every foreign text in an untrusted block, asks the
configured provider, delivers the answer through the configured channels and
appends one redacted line to the request log.
"""

from __future__ import annotations

from coachhud.pipeline.context import (
    ClipboardReader,
    ClipboardReadError,
    build_context,
    create_clipboard_reader,
    history_block,
)
from coachhud.pipeline.log import RequestLog, default_request_log_path
from coachhud.pipeline.prompt import (
    MODE_ASK,
    MODE_COACH,
    MODES,
    POLICY_SWITCHES,
    PROMPT_VARIABLES,
    SILENCE_TOKEN,
    PromptError,
    builtin_tools_rule_present,
    coaching_rules_present,
    is_silence,
    learning_rules_present,
    memory_language_rule_present,
    preview_prompt,
    render_prompt,
    untrusted_rules_present,
    validate_prompt,
)
from coachhud.pipeline.runner import (
    DEFAULT_QUESTION,
    AskOutcome,
    Pipeline,
    PipelineBudgetSpent,
    PipelineBusy,
    PipelineCancelled,
    PipelineError,
    answer_language,
    channel_line_limit,
)
from coachhud.pipeline.seen import Seen, parse_seen, split_seen
from coachhud.pipeline.store import (
    PromptState,
    effective_prompt,
    prompt_diff,
    reset_prompt,
    set_prompt,
)

__all__ = [
    "DEFAULT_QUESTION",
    "MODES",
    "MODE_ASK",
    "MODE_COACH",
    "POLICY_SWITCHES",
    "PROMPT_VARIABLES",
    "SILENCE_TOKEN",
    "AskOutcome",
    "ClipboardReadError",
    "ClipboardReader",
    "Pipeline",
    "PipelineBudgetSpent",
    "PipelineBusy",
    "PipelineCancelled",
    "PipelineError",
    "PromptError",
    "PromptState",
    "RequestLog",
    "Seen",
    "answer_language",
    "build_context",
    "builtin_tools_rule_present",
    "channel_line_limit",
    "coaching_rules_present",
    "create_clipboard_reader",
    "default_request_log_path",
    "effective_prompt",
    "history_block",
    "is_silence",
    "learning_rules_present",
    "memory_language_rule_present",
    "parse_seen",
    "preview_prompt",
    "prompt_diff",
    "render_prompt",
    "reset_prompt",
    "set_prompt",
    "split_seen",
    "untrusted_rules_present",
    "validate_prompt",
]
