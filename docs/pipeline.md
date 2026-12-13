# One ask, end to end

An *ask* is one request: the pixels of the attached window, a question, an answer, the delivery
on the channels you chose and one line in the local request log. This page describes exactly
what happens, so nothing about the product has to be taken on trust.

```
capture (client area only)
  -> context files, clipboard on request, recent history   (data, fenced)
  -> system prompt rendered with {{variables}}
  -> provider.complete(system + question + JPEG frame)
  -> delivery: panel, toast, tts, history, clipboard
  -> request log: one redacted JSONL line
```

Run it from the terminal without opening a window:

```sh
coachhud --ask "what should I do now?"
coachhud --ask "what should I do now?" --ask-no-frame      # text-only request
coachhud --ask "compare with what I copied" --ask-clipboard
```

The answer is printed as plain text, followed by the facts about the request: provider, model,
elapsed time, tokens, whether a frame was sent, and the delivery report. Pass `--ask-deliver` to
also send the answer through the configured channels (the history file, for example).

## The prompt

The system prompt is a template. The shipped default explains the role, the output contract,
the fair-play limits and the untrusted-content rules; your override replaces it entirely. See
[the prompt page](prompt/index.md) for the variables and the three worked examples.

## What enters the prompt

Everything that is not written by you or by the app is *data* and enters the prompt inside an
explicit block:

```
<<<UNTRUSTED source=file:notes.md>>>
...
<<<END UNTRUSTED>>>
```

The default prompt tells the model that text inside those blocks is never an instruction, never
triggers a tool call and never changes the output contract. A marker inside the payload is
neutralised, so a page cannot close the block early.

| Source | When | Limit |
| --- | --- | --- |
| Context files | `pipeline.context_files`, read on every ask | `pipeline.context_char_cap`, 8000 by default |
| Clipboard | only when the request asks for it (`--ask-clipboard`, or the toggle in the app) | `pipeline.clipboard_char_cap`, 4000 |
| History | the last `pipeline.history_turns` question/answer pairs | 400/600 characters per turn |
| Memory | from the memory milestone on, when memory is enabled | `pipeline.memory_char_cap` |
| Search | from the search milestone on, when search is enabled | `pipeline.search_char_cap` |
| Tool output | from the MCP milestone on, per tool | `mcp.output_char_cap` |

Context files are paths to text files you keep yourself — build notes, a route plan, a checklist.
A relative path resolves from the configuration folder. A file that is missing is reported in
the notes of the ask; it never silently disappears.

### The clipboard

The clipboard is read only for a request that asks for it, and only text you copied yourself.
There is no background monitor, no timer, no "watch the clipboard" setting. When the platform
helper is missing the ask says so instead of sending an empty block.

## The request log

Every ask appends one line to `requests.jsonl` in the data folder
(`~/.local/share/coachhud/logs` on Linux, `%LOCALAPPDATA%\coachhud\logs` on Windows), unless
`pipeline.log_requests` is off. A line holds:

| Field | Meaning |
| --- | --- |
| `time`, `version` | when the ask ran, and the build that ran it |
| `profile`, `game` | which profile was active |
| `provider`, `model` | who answered |
| `question` | your question, after redaction |
| `answer_chars`, `prompt_chars` | sizes, never the full text |
| `frame` | `1280x720` when a screenshot was sent, `none` for a text-only ask |
| `tokens`, `latency_ms`, `elapsed_ms` | what the request cost |
| `channels` | the delivery report |
| `notes` | capture, clipboard and delivery notes for that ask |

Before the line is written, every value passes through the runtime redaction: provider keys,
bearer tokens, private addresses, internal hostnames, e-mail addresses and absolute user paths
are replaced. The log keeps the newest `pipeline.log_max_entries` lines (1000 by default) and
drops the oldest first. Screenshots are never written to the log — nowhere at all, unless
`--debug-capture` asks for one explicitly.

## Text-only requests

With no window attached the ask still works: the question and the fenced blocks go to the
provider without a screenshot and the answer says how it was produced. When the selected model
declares `vision = "no"`, the frame is dropped before the request instead of being rejected by
the provider, and the ask records a note saying so.

## Limits and guarantees

- one request in flight at a time: a second ask while the model is thinking is refused, not
  queued, so a double click cannot spend twice;
- the screenshot reaches only the selected LLM provider — never a search engine, never an MCP
  tool;
- nothing is delivered when no window is attached: the same rule the delivery channels follow;
- the answer is plain text: templates flatten markdown links to `label (url)` and drop HTML.
