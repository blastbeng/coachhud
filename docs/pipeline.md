# One request, end to end

An *ask* or a coaching tick is one request: the pixels of the attached window, the prompt, an
answer, the delivery on the channels you chose and one line in the local request log. Both
entry points run through this same pipeline and record their `mode` (`ask` or `coach`). This
page describes exactly what happens, so nothing about the product has to be taken on trust.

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
coachhud --ask "compare with what I copied" --ask-clipboard
```

The answer is printed as plain text, followed by the facts about the request: provider, model,
elapsed time, tokens, whether a frame was sent, and the delivery report. Pass `--ask-deliver` to
also send the answer through the configured channels (the history file, for example).

There is no switch to drop the screenshot: an ask on an attached window always sends the frame,
because a model that cannot see the screen has nothing to answer from. With nothing attached the
request says `no frame` and the answer is honestly narrower, rather than pretending a text-only
mode exists.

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

### Switching a tool off for one request

The per-request toggles of the window have a CLI form, one pair per tool, and they apply to the
request they are typed on — never to the saved configuration:

```sh
coachhud --ask --ask-search "which patch is live?"     # or --ask-no-search
coachhud --ask --ask-memory "what did I try last run?" # or --ask-no-memory
coachhud --ask --ask-tools  "ask the gateway about it" # or --ask-no-tools
```

`--ask-clipboard` is the fourth: it attaches what you copied. The positive and the negative form
of the same tool are refused together, and both are refused without `--ask`, because a toggle that
silently applies to nothing is the kind of no-op this command line does not ship.

### The clipboard

The clipboard is read only for a request that asks for it, and only text you copied yourself.
There is no background monitor, no timer, no "watch the clipboard" setting. When the platform
helper is missing the ask says so instead of sending an empty block.

## The request log

Every request — an ask or a coaching tick — appends one line to `requests.jsonl` in the data
folder (`~/.local/share/coachhud/logs` on Linux, `%LOCALAPPDATA%\coachhud\logs` on Windows),
unless `pipeline.log_requests` is off. A line holds:

| Field | Meaning |
| --- | --- |
| `time`, `version` | when the request ran, and the build that ran it |
| `profile`, `game` | which profile was active |
| `mode` | `ask` for a question you typed, `coach` for a tick the loop pushed |
| `advice_id` | the advisory fingerprint, also the id the prompt and the history use |
| `provider`, `model` | who answered |
| `question` | your question, after redaction |
| `answer_chars`, `prompt_chars` | sizes, never the full text |
| `frame` | `1280x720` when a screenshot was sent, `none` for a request with no frame |
| `tokens`, `latency_ms`, `elapsed_ms` | what the request cost |
| `channels` | the delivery report |
| `searches` | the queries the model ran through web search |
| `mcp` | the MCP tool calls made, and their count |
| `memory` | memories injected per collection and entries written |
| `learning` | the learned facts carried into the prompt, by key |
| `notes` | capture, clipboard, tool and delivery notes for that request |

A cancelled request writes a line with `"state": "cancelled"` and no answer or prompt text.

Before the line is written, every value passes through the runtime redaction: provider keys,
bearer tokens, private addresses, internal hostnames, e-mail addresses and absolute user paths
are replaced. The log keeps the newest `pipeline.log_max_entries` lines (1000 by default) and
drops the oldest first. Screenshots are never written to the log — nowhere at all, unless
`--debug-capture` asks for one explicitly. The in-app **Log** panel reads this file too: pick
**Request log** in its Source selector.

## A tool that is on is not a tool that works

Search, memory and MCP are three independent switches, and each of them can be switched on
while having nothing to answer with: a search chain with no configured provider, a memory
folder that cannot be written, an MCP switch with no server. That state is resolved once, by
`coachhud/pipeline/availability.py`, and three surfaces read the same answer:

| Surface | What it shows |
| --- | --- |
| the top bar | `Search · on`, `Search · needs setup` or `Search · off`, with the reason in the tooltip |
| the ask | a note under the answer: `search: needs setup (searxng: no SearXNG URL …)` |
| `--doctor` | `WARN search needs setup: …`, or `SKIP` when the tool is off |

The three states are exactly these: `on` (the tool can answer), `needs_setup` (switched on,
something is missing, the ask still completes without it) and `off` (switched off by the
configuration, the profile or safe mode). There is no fourth state and no second opinion: a
badge that said `on` while the answer said `needs setup` was a defect, not a display choice.

Resolving availability is free of side effects — it reads the configuration, never the
network, never a file — so the top bar can do it on every repaint without starting anything.

## Vision is required

There is no text-only mode and no degraded-vision fallback: a model that cannot see the screen
has nothing to coach from. A model whose catalog entry or remembered probe says it cannot accept
images is refused with a typed error before any request is made; the frame is never silently
removed to turn the ask or the coaching tick into a text request. When no window is attached
(for example `--ask` from the terminal without a target), the ask still runs without a
screenshot, records the note `no window attached: the question has no screen behind it`, and
the answer is honestly narrower.

## Limits and guarantees

- one request in flight at a time: a second ask while the model is thinking is refused, not
  queued, so a double click cannot spend twice;
- the request in flight can be stopped: **Stop** sits beside **Ask now** while a request runs
  and ends it at the next boundary the app owns — before the capture, before and after every
  model request, between tool rounds, before delivery and before the memory write. A cancelled
  ask is an outcome, not an error: the panel says it was cancelled, nothing is shown, spoken,
  written to the history or remembered, one line with `"state": "cancelled"` reaches the request
  log, and a request that was already on the wire is abandoned when the provider answers
  instead of being delivered late;
- the screenshot reaches only the selected LLM provider — never a search engine, never an MCP
  tool;
- nothing is delivered when no window is attached: the same rule the delivery channels follow;
- the answer is plain text: templates flatten markdown links to `label (url)` and drop HTML.
