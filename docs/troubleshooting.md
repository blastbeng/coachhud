# Troubleshooting

Start with the two commands that answer most questions:

```sh
coachhud --doctor                 # environment, config, capture, providers, no network
coachhud --doctor --live          # provider, and with --search/--memory/--mcp those backends
```

`--doctor` never claims more than it checked. A check that needs a key, a network or a backend
you did not configure prints `SKIP` and exits 0. Read the failing line first: it names the
subsystem, and most entries below are that line explained.

## The window list is empty or misses my game

- Attach the window explicitly from the picker: CoachHUD never guesses a target.
- **Exclusive fullscreen** hides the window from capture and from the overlay. Switch the game
  to borderless window or windowed; the app detects the case and says so instead of pretending.
- On Linux, **X11 uses `mss`** and **Wayland uses the desktop portal**: under Wayland the
  portal's permission dialog must be accepted. The live preview and the fast tick come from the
  `ScreenCast` stream, which needs the optional `[fast-capture]` extra; without it you get one
  screenshot per request and no live preview. `coachhud --doctor` has a `portal` line that names
  the transport in use, or the exact reason the stream is not running.
- Windows 10 1903 or newer is required for Windows Graphics Capture. `--doctor` reports the
  backend and the reason when capture is unavailable.

## The capture is black, stretched or the wrong size

- Only the **client area** is captured: a title bar or a launcher window is not the game.
- A capture that is black usually means the compositor or the game blocks the documented capture
  API, typically under exclusive fullscreen or with a protected video surface. Switch the game to
  borderless window and re-attach the window.
- HDR is captured as-is: colours in the preview can look washed out when the desktop is SDR.
  That is expected and does not affect the advice.

## The overlay does not appear or sits over the game the wrong way

- The panel is a click-through, no-activate window. Check the anchor, monitor and opacity in the
  **Overlay** tab: an anchor on a monitor you do not use is visible but empty.
- Over the game, exclusive fullscreen wins and the overlay is hidden. Borderless window keeps
  both visible.
- The overlay is click-through in every build and has no switch: there is no supported mode where
  the panel receives input. A click that does not reach the game comes from the game's own window
  mode (switch it to borderless window), never from a CoachHUD setting.
- The panel is intentionally not shown when no window is attached.

## The provider answers with 401, 403 or 429

- 401/403: the key is wrong, expired or lacks the model. Test the connection from the Provider
  tab, and remember the key lives in the OS keyring; a key pasted elsewhere is not picked up.
- 429: rate limit or quota. The client retries a 5xx or a timeout once with jitter, never a 4xx:
  a 429 is a real answer and needs a smaller request or a different model.
- Base URL problems show up as 404 on `/chat/completions` or `/v1/models`: check the provider
  entry (gateway and self-hosted providers often want the `/v1` suffix).
- An empty `content` with a `reasoning_content` answer is still used when the model finished its
  turn, so a reasoning model does not show a blank panel. A chain of thought cut off by
  `max_tokens` (`finish_reason` `length`) is never shown as advice: the app refuses it with a typed
  error naming `provider.max_tokens` and the reasoning switch, and `--doctor --live` prints the
  raw reason.

## The model cannot see my screenshot

- Vision is never assumed and never optional. The catalog says `vision = yes/no/unknown` per
  provider and per model preset. An entry that reports `no` is listed with that reason and cannot be
  activated: pick a vision model of the same provider. When the model reports `unknown`, the app
  settles it once at activation with an 8×8 generated image — never a screenshot — and remembers the
  verdict per provider and model in `provider.vision_probed`, so the question is asked once: a model
  that does not accept images is refused then, with a typed error naming it, instead of failing on a
  real frame later.
- Screenshots only go to the selected model, never to a search provider or an MCP tool.

## Prove the coach really reads the game

Three checks, from the cheapest to the real thing. All of them are read-only and none of them is
part of `make check`.

1. **Capture.** `coachhud --capture-probe` opens nothing, takes no game window and asks for
   consent: it lists candidates, uses a synthetic target when no game is open, and prints
   `capture-probe: PASS (window: …)` or `PENDING (<exact reason>)`. It proves the pixels of a
   window can be read, not that the model understands them.
2. **Vision on a real screenshot.** `--frame` sends *your* picture through the **shipped coach
   prompt** instead of the synthetic frame:

   ```sh
   coachhud --doctor --live --vision --frame ~/Pictures/poe2-boss-fight.png --expect "Path of Exile"
   ```

   `--expect` is the assertion: the line is `PASS` only when the answer contains that text
   (a game name, an item, a visible boss); without it the answer is printed and the line is
   `WARN`, because nothing was asserted. `--frame` is repeatable, so a handful of screenshots —
   quest tracker, inventory, a race — can be checked in one run. Take the screenshot with your
   desktop's own tool, or export a single frame from a video you own: the app never downloads
   media and never writes a frame of its own to disk.
3. **The coach loop.** Run the app, attach the window and let it talk. Every answer, its prompt
   size, the frame size and the tool notes land in `<data-dir>/logs/requests.jsonl`, and the
   `Teach the coach` box is how a wrong answer becomes a lesson instead of a repeated mistake.

A vision check that passes on an image and then fails in the game is almost always capture, not
vision: compare the frame size in the doctor line with the window size.

## The coach answers in the wrong language

- The answer language resolves in one chain: `profiles.<name>.answer_language`, then
  `app.answer_language`, then the interface language. `coachhud --doctor` prints the resolved
  language and the layer that chose it, so a profile override is not mistaken for a global one.
- The Language screen shows a note while the active profile overrides the global answer
  language; clear the profile field on the Profiles screen to inherit again.
- The interface language (`app.language`) and the answer language are two independent axes:
  changing one does not move the other.

## A badge says "needs setup"

- The badge shows what the tool can actually do, not whether the switch is on: `needs setup`
  means the switch is on and something is missing, and the tooltip names it
  (`searxng: no SearXNG URL …`, `mcp.enabled = false`).
- `--doctor` prints the same sentence with more detail, and the note under the answer says what
  the request did without the tool. The ask still completes: a tool in this state is one
  capability fewer, not a broken app.
- `off` is different: the configuration, the active profile or safe mode switched the tool off,
  and nothing is missing.
- Memory is checked by opening its database read-only, not just by looking at the folder: a file
  that is corrupted, written by a newer build or not readable reports `needs setup` with the file
  in the tooltip, and `--doctor` fails the memory line instead of showing zero entries. Delete the
  file (or export first, if it still opens) to start a new store; an absent file is normal and is
  created on the first write.

## Search returns nothing

- Search ships **on**, but on means "asked for": with no usable provider the app reports
  `needs setup` instead of pretending. Point `search.searxng_url` at a SearXNG instance or keep a
  keyless engine in `search.chain`.
- The chain is SearXNG JSON → SearXNG HTML → keyless engines. A private SearXNG must allow the
  JSON output format; otherwise the HTML fallback is used.
- The query budget per request (default 2) and the per-query timeout (default 8 s) are caps, not
  suggestions: a slow backend is abandoned, not waited on forever.
- Cached results are returned until the cache TTL expires; an empty answer is cached too.

## Memory is empty or recall misses what I told it

- Memory ships **on** and local: nothing leaves the machine. `memory.autocapture` is on by
  default, so each answer stores a short, redacted text summary and never a frame; turn it off
  for a store that holds only explicit "remember this" entries. An empty database is still the
  normal state of a fresh install.
- The default backend is `sqlite-vec` in the data directory. `--doctor --memory` reports the
  database and the vector extension state.
- Embeddings reuse a catalog provider with `embeddings = yes`, or the deterministic hashing
  fallback when offline. Recall quality is lower with the fallback: it is a semantic hash, not
  an embedding model.

## An MCP server shows error or no tools

- New servers are added **disabled** and tools start at `ask`. Enable the server, then press
  "test connection".
- `stdio` servers need a command that exists on `PATH` and a working directory; `http`/`sse`
  servers need the URL and headers. Inline validation names the field.
- `--mcp test <server>` runs the same handshake from a terminal; `--mcp tools <server>` prints
  the discovered tools and their policy.
- Tools whose name or schema looks like input synthesis or process control are denied by
  design and cannot be enabled.

## The app misbehaves and I need it to start bare

`--safe-mode` starts this run with the optional subsystems off: web search, memory and MCP are
reported as off with `app.safe_mode` as the reason, and the coaching loop is armed but paused with
the reason `safe-mode`, so nothing is captured and nothing is sent. Capture, the provider and the
prompt are untouched, which is the point — it answers "is the optional machinery the problem?"
without editing your configuration:

```sh
coachhud --safe-mode          # the window, this run only
coachhud --safe-mode --doctor  # the same view in text
```

Nothing is written back: the next start without the flag is the normal one. To make it stick, flip
**Settings → Advanced → Safe mode**, which is a saved key and shows a banner in the window while it
is on.

`--gui` is for shortcuts and launchers: it asks for the window and, when there is no display or no
Qt runtime, prints the real reason and exits non-zero instead of falling back to the help text. A
bare `coachhud` does the same thing when a display exists, which is why the flag is only needed
where the exit code matters.

## Where the logs are

| Platform | Configuration | Data, memory and logs |
| --- | --- | --- |
| Windows | `%APPDATA%\coachhud\config.toml` | `%LOCALAPPDATA%\coachhud\` — `memory.db`, `logs\requests.jsonl`, `logs\mcp-calls.jsonl` |
| Linux | `~/.config/coachhud/config.toml` | `~/.local/share/coachhud/` — `memory.db`, `logs/requests.jsonl`, `logs/mcp-calls.jsonl` |

The app writes one rolling `logs/coachhud.log` for everything it prints, and the same lines are in
the **Log** panel of the window (the button in the top bar), together with the two JSONL logs:
the Source selector switches between Application log, Request log (`requests.jsonl`) and MCP call
log (`mcp-calls.jsonl`). The panel has a level filter for the application log, Copy, Open the file
and Clear for the selected source, and its status line names the active file and its size. No
console window stays open behind the game: a packaged build detaches the console it
inherits as soon as the window opens, and `llama-server` and the MCP servers are started without one.
If the log file cannot be written the panel still works and says so in memory.

Logs are JSONL, size-capped, and pass through runtime redaction: keys, e-mail addresses, private
IPs and absolute user paths are removed before a line is written. `coachhud --dump-config` prints
the effective configuration with secrets masked. For a one-off capture debug run, start with
`--debug-capture`: it is the only mode that writes an image to disk.

## Still stuck

Run `coachhud --doctor` (plus `--live` when you have a key) and open an issue with its output,
your OS, the game, the capture backend and the exact steps. See
[Support](support.md). Never paste an API key into an issue.
