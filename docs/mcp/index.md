# MCP tools

CoachHUD can be the client of an [MCP](https://modelcontextprotocol.io) server you already run:
the model asks for a tool, CoachHUD calls it, and the answer comes back as **data**, never as an
instruction. MCP is **off by default**, every server is added **disabled**, and every tool starts
at `ask`.

An MCP server is third-party code running with your privileges. CoachHUD ships no server and
cannot vouch for one, so the client is built to keep a bad server from becoming a way to touch
the game.

## What happens on a request

```
mcp.enabled and "tools" on for this ask
  -> the enabled servers are discovered (tools/list), results cached
  -> the fair-play denylist drops anything that looks like input or process control
  -> the allowlist, the exclude list and a `deny` rule drop the rest
  -> the remaining tools are offered to the model, next to `web_search`
  -> the model asks for one -> policy -> approval -> budget -> timeout -> call
  -> the output is truncated and wrapped in <<<UNTRUSTED source=mcp-<server>>>
  -> one redacted JSONL line in mcp-calls.jsonl
```

A tool never receives the screenshot, and a tool output is never rendered as clickable content
in the overlay. A tool call is only started from the model's reasoning over your question, not
because a page, a screenshot or another tool output asked for it.

## Configuration

On the first run, the **Tools** step of the setup offers **Add an MCP server**: the id, the
transport, the command and arguments or the URL, an enable tick and a **Test connection** button
that completes the handshake before the server is kept. A server added there is stored disabled,
like everywhere else, and the settings screen below is where you edit, test or remove servers
later.

Servers live in `mcp.servers`, one `[[mcp.servers]]` table each. Reference secrets through
`${NAME}` instead of writing them in the file:

```toml
[mcp]
enabled = true

# A local stdio server
[[mcp.servers]]
id = "local"
label = "Local notes"
transport = "stdio"
command = "python"
args = ["-m", "my_mcp_server", "--db", "${HOME}/notes.db"]
startup = "on_demand"
timeout_s = 30
enabled = true

[mcp.servers.tools.echo]
policy = "auto"

[mcp.servers.tools.store_note]
policy = "ask"
note = "writes to my local notes database"

# A streamable HTTP server
[[mcp.servers]]
id = "gateway"
transport = "http"
url = "http://<mcp-gateway-url>:8080/mcp"
headers = { Authorization = "Bearer ${MCP_TOKEN}" }
enabled = false
```

`transport` is `stdio`, `http` (streamable HTTP) or `sse`. A stdio server needs `command`; an
HTTP/SSE one needs an `http(s)://` URL. `startup = "manual"` means the app never starts it on
demand: you do it from the MCP tab or with `coachhud --mcp test <id>`.

A stdio server is started through CoachHUD's single process chokepoint, and only a command that
appears in the validated `[[mcp.servers]]` table can be launched; no other code path starts a
child process.

`headers` is also how HTTP/SSE authentication works: write the header your server expects
(`Authorization = "Bearer ${MCP_TOKEN}"`, or an API-key header) and `${NAME}` is expanded from
the environment when the session starts, so the secret itself never lands in the config file.
There is no separate `auth` key; a missing environment variable leaves the `${NAME}` placeholder
literal, so the server's own error names what is missing.

## The tool matrix

Every discovered tool is listed with its description, whether it looks read-only or mutating,
and a policy:

| Policy | Meaning |
| --- | --- |
| `auto` | runs without asking, still capped by the guards |
| `ask` | the default: the call needs your approval, otherwise it is refused |
| `deny` | never offered to the model |

A tool whose read-only hint is missing counts as **mutating**, and a mutating tool cannot be set
to `auto` without a confirmation dialog. The same table holds per-tool `description` and `note`
overrides (appended to the declaration the model sees), a `read_only` override and a per-tool
`max_output_chars`.

Two more switches narrow what is offered:

- `allowlist_mode = true` — only the tools listed under `[mcp.servers.tools]` are offered.
- `exclude = ["tool_a", "tool_b"]` — always dropped.

## Fair play: the denylist

Some tools cannot be enabled at all. The name and the JSON-schema property names are matched
against the fair-play policy; a match is refused whatever the configuration says, and the
settings screen shows the row as `denied` with the policy fixed to `deny`. The patterns cover
input synthesis and automated play (`send_input`, `send_key`, `key_press`, `keystroke`,
`keyboard`, `mouse`, `click`, `inject`, `autopilot`, `macro`, `gamepad`, `virtual_key`),
process and memory access (`memory_read`, `read_memory`, `process_*`) and screen control
(`window_*`, `screen_control`), plus a few exact reserved names that are the operating system's
own input entry points.

This exists because the product is a second monitor with a language model behind it: an MCP
server must never become the path by which input reaches a game. See [Fair play](../fair-play.md).

## Guards

| Key | Default | What it bounds |
| --- | --- | --- |
| `mcp.max_tool_iterations` | `3` | tool rounds per request, capped at 8 |
| `mcp.max_calls_per_hour` | `60` | tool calls per sliding hour, every server together |
| `mcp.call_timeout_s` | `30` | one call; a timeout fails the call, never the app |
| `mcp.output_char_cap` | `4000` | characters kept from one output |

The effective timeout of a call is the smaller of `mcp.call_timeout_s` and the server's own
`timeout_s`, so the global guard is a hard ceiling and a server can only ask for less. An output
longer than the cap is truncated with a visible notice that names how many characters
existed and how many were kept. A server that fails or times out is reported as a note on the
answer: the model is told the tool failed and answers with what it has.

## Settings screen

The MCP tab is a real editor, not a JSON box: the server list with status badges
(`running`, `stopped`, `error`), add/duplicate/remove, a "test connection" button, transport-
specific fields with inline validation, the enable toggle, startup mode and timeout, the tool
matrix with the policy selector, and the global guards.

"Test connection" and "Refresh tools" go through the same manager the answers use, so the
session a test starts is the session the next tool call reuses instead of a second copy of the
same server. Saving the screen re-reads that manager's server table: the table you just wrote is
the one the next request resolves, without restarting the app. Nothing is started by opening the
screen — only by pressing one of the two buttons.

## Command line

```sh
coachhud --mcp list                 # configured servers, transport, state
coachhud --mcp tools local          # one server's tools with their policy
coachhud --mcp test local           # start, handshake, list tools, stop
coachhud --doctor                   # offline: servers, guards, denied tools
coachhud --doctor --live --mcp      # handshake every enabled server
```

`--mcp tools` and `--mcp test` take the server id as the next word (`--mcp tools local`), or
with `--mcp-server local`. `--doctor --live --mcp` is
the only check that starts a real server from the doctor, and it reports `SKIP` with exit 0 when
MCP is off or no server is enabled.

## Logging

Every call appends one line to `mcp-calls.jsonl` in the logs folder: time, server, tool, policy,
status (`ok`, `error`, `timeout`, `denied`), the argument **keys** with a short digest — never
the values — the duration, the result size and whether it was truncated. The whole record still
passes through runtime redaction, so a key or a private address that slipped into a field is
removed before it is written. The same file is a source of the in-app **Log** panel: pick **MCP
call log** in its Source selector to read the newest calls there, redacted exactly as written,
and **Clear** empties only the selected source.

## Approving a call

An `ask`-policy tool never runs on its own. The request stops and a dialog names the server, the
tool and the arguments it is about to receive — redacted with the same rules as the log, and
truncated at 1200 characters — with `Run once` and `Do not run`, the second one set as the
default, so a stray Enter is a refusal. There is no "allow always" in the dialog: a tool that
should stop asking is an `auto` policy chosen in the matrix, with the confirmation that comes with
it.

The answer belongs to the request that asked: one call at a time, and a dialog nobody answers is a
refusal after two minutes rather than a request that hangs. A coaching tick is not your turn — it
may search and read memory, and a tool that needs approval simply does not run, so the advice is
produced without it and the notes say `mcp: <server>/<tool> needs your approval before it runs`.
Nothing is approved on your behalf while the coach is talking.

## Limits and manual checks

- Discovery is cached until you refresh it; a restart clears it.
- The screenshot is never sent to a tool or a search provider.
- A tool that asks for approval and gets none is refused, and the model is told so.
- Live checks against a real gateway are manual: point `url` at `<mcp-gateway-url>`, run
  `coachhud --mcp test <id>`, then `coachhud --doctor --live --mcp`. CI and the unit tests stay
  offline, on the fake stdio server in `tests/fixtures/fake_mcp_server.py`.
