# Getting started

CoachHUD is one window: pick the window you want it to read and the coach starts watching it,
giving you the next step as the screen changes; a question box sits beside it for when you want
something specific. This page takes you from a fresh checkout to your first advice, and states what
works today.

## Open the app

```sh
coachhud            # the application window, and the walkthrough on the first run
coachhud --doctor   # the machine report, without a display
```

The first start is a short walkthrough on big cards, and it writes nothing until you finish it:

1. **Fair play** — the position of the app, once. The walkthrough does not continue until the
   notice is acknowledged (`app.fair_play_ack`).
2. **Language** — one button per shipped interface language (the advice follows it, and both can
   change later).
3. **Where does the model run?** — two cards, and the bundled local model is preselected:
   *local* means nothing leaves the machine, needs a strong GPU, and recommends **two GPUs** (the
   game on one, the model on the other); with a single GPU expect frame drops while the advice is
   produced, and a CPU-only machine works but is slow. *External provider* needs no GPU, and sends
   the screenshot and the question to the provider you choose.
4. **The model** — with the local branch, one download of the default model (`Ornith-1.5-9B`,
   GGUF, with its projector) into your user data folder, with the licence stated on the card;
   **Download later** leaves the walkthrough usable. With the external branch, the provider list, the masked key,
   *Test connection*, and the environment variable that wins when it is set. The key goes to the
   OS keyring, never into the configuration file.
5. **Window** — the attachable windows, refreshed on demand. Nothing is preselected: click the
   window you want to attach.
6. **Delivery** — at least one channel: overlay panel, toast, voice, history, clipboard, and
   the **cadence**: how many seconds between two looks at the window (4 by default) and the
   minimum seconds between two pieces of advice (45 by default). Both are floors, not a
   schedule — the coach still says nothing while the screen is unchanged.
7. **Built-in tools** — web search and memory, both **on** by default, with what each one does and
   what leaves the machine, one click to switch either off; MCP tools stay off until you add a
   server, because they run third-party code. The step also says what *on* means right now: a fresh
   install has no search backend and reads `needs setup`, and **Configure SearXNG** opens one URL
   field plus a **Test** button in place, so the first ask can already search. Ticking the MCP
   switch opens **Add an MCP server**: id, transport (`stdio`, `http`, `sse`), command and
   arguments or URL, an **Enable this server** tick and its **Test connection** button. A new
   server is saved disabled and the line under the switch says `needs setup` until you enable
   one; the full screen is still in Settings → Tools.

The window opens on the daily surface: a top bar with what is attached and what answers, the
attached window with its live preview and state, the last answer with **Copy**, one question box
with **Ask now** and the three switches for the next ask (search, memory, tools). 15 settings
screens sit behind one **Settings** button, grouped and listed on the left — **Profiles**,
**Language**, **Theme**, **Window**, **Model**, **Local model**, **Prompt**, **Coaching**,
**Overlay**, **Popup**, **Voice**, **Search**, **Memory**, **Tools**, **Advanced** — and **Save**
writes the configuration; nothing is written behind your back.
The **Log** button opens the in-app log: nothing the app prints needs a console window. The optional
hotkey is an accelerator, never a requirement.

## The Local model page: engine, weights, GPU

Settings → Model → **Local model** is the bundled model's own screen, in five steps: the
`llama-server` engine (one button, digest verified from the release metadata), the models on
disk (*Use this model*, *Delete the files*), Hugging Face search with the cost of the download
and the licence as an explicit tick, the detected GPUs with automatic/manual/split, and the
server with its last log lines. Asking starts it by itself. See
[the local model page](local-models/index.md).

## The Model page: endpoint, model, key

![The Model page: the catalog list and the connection card with the endpoint and the model](assets/screenshots/settings-model.png)

The **Model** page is where the answer comes from. Pick a provider on the left; the card on the
right shows everything that provider needs:

- **Endpoint** — always visible and editable, prefilled with the URL the app would use. Self-hosted
  providers (Ollama, LiteLLM, llama.cpp, vLLM, a custom OpenAI-compatible server) only work with the
  address *you* run: type it here, keep it without a trailing slash, and the app saves it as
  `provider.base_url`. If you type the catalog URL back, **Use default** removes the override, so a
  later catalog update still reaches you. An endpoint that is not `http://` or `https://` blocks the
  save with the reason instead of failing on the first question.
- **Model** — the catalog presets for that provider, editable: a server that hosts models the
  catalog has never heard of needs its id typed in.
- **API key** — masked, stored in the OS keyring by default; the source line says where the app is
  reading it from and which environment variable wins when it is set. Providers with no key
  (Ollama, llama.cpp, vLLM) hide the field.
- **Test connection** — asks the endpoint for its model list on a worker thread, fills the model
  list when it succeeds and shows the real error when it does not. Nothing is saved by the test.

**Limits and capabilities** under the card is the rest of `provider.*`: vision, tokens, temperature,
timeout and retries.

## Requirements

- Windows 10/11, or Linux with an X11 session or a Wayland session that exposes the
  desktop portal (see [Capture](capture/index.md)).
- Python 3.12 or newer when running from source. The packaged build bundles its
  own interpreter.

## From source

```sh
git clone https://github.com/blastbeng/coachhud
cd coachhud
scripts/dev-env.sh            # Windows: pwsh scripts/dev-env.ps1
```

`dev-env.sh` creates **one** virtual environment at `.venv` and installs the
project plus the dev extras into it. No Python package is installed globally, ever. Use the
environment through `make` or directly:

```sh
make deps                     # Linux: the system libraries in scripts/system-deps.txt
make check                    # deps → i18n → lint → test → selftest → doctor → config → gendocs → hygiene → qa → visual → docs
.venv/bin/python -m coachhud --version
.venv/bin/python -m coachhud --self-test
```

On Windows the same chain is `pwsh scripts/check.ps1`, and the venv is the whole dependency.
`make deps` installs exactly the packages `scripts/system-deps.txt` names — nothing upgraded,
removed or installed globally, and no Python package — so the first step of the gate is a check
that reports what is missing. See [system dependencies](development/system-dependencies.md).

To produce the self-contained tree instead of running from source, see
[building the binaries](building.md): `scripts/build-linux.sh` and `scripts/build-exe.ps1` build
it inside the same `.venv` and smoke-test the result with `--self-test`.

## Check the machine

```sh
coachhud --doctor
```

Typical output on a fresh, headless Linux checkout, before any configuration exists (`<version>` is the build speaking, the paths are yours):

```text
CoachHUD <version> doctor
PASS python: 3.13.5 on Linux x86_64
PASS runtime: source checkout in .../.venv
WARN config: no file at ~/.config/coachhud/config.toml: built-in defaults are in use
PASS config dir: ~/.config/coachhud
PASS data dir: ~/.local/share/coachhud
WARN keyring: no OS keyring backend available; keys fall back to the environment variable
PASS provider: echo/echo-1 — offline, no key required
PASS budget: 200,000 tokens, unlimited requests per session (per provider, reset when the app starts)
SKIP capture: mss region, no window attached, downscaled to 1920px wide at most; unavailable: no X11 display (DISPLAY is unset): headless session; privacy: 0 redaction region(s)
WARN portal: Wayland screenshot portal unavailable: the session bus could not be reached: no session bus (DBUS_SESSION_BUS_ADDRESS is unset): the portal needs the graphical session, not a bare SSH login; live stream unavailable: the [fast-capture] extra (PyGObject + GStreamer) is not installed: pip install -e '.[fast-capture]' (ModuleNotFoundError) — Wayland capture uses this portal; on a session without it use the X11 backend or the fake backend
SKIP windows: x11: no X11 display (DISPLAY is unset): headless session
SKIP probe: not acknowledged: one real frame is only read on request — run --capture-probe --probe-window <substring>
PASS coach: Ask now button; hotkey: none configured (Ask now button only); stop hotkey: none configured (Stop control only); continuous: on (coaching loop), waits for an attached window (4s, no ask cap, change threshold 0.02, min gap 45s, 6/min and 60/h advice caps, 6 frame(s)/min to the model, stuck after 90s, profile singleplayer)
WARN ocr: needs setup: the [ocr] extra (pytesseract) is not installed; install it with pip install -e ".[ocr]"; the model still reports what it reads on screen
PASS delivery: channels: panel; theme: coachhud-dark; panel top-right at 1456,24; panel theme follows the app; toast theme follows the app; overlay: frameless click-through window
PASS prompt: shipped default (<version>)
PASS language: English (en) from interface language (app.language); interface: en
WARN search: needs setup: only keyless engines are configured, and they answer a bot challenge instead of results: set search.searxng_url or a keyed provider; asks continue without search
PASS memory: backend sqlite at .../memory.db, 0 entries, 0.0 KB, top 5 at >= 0.20, local hashing (256 dimensions); collections global, game; autocapture on; ttl 30 d
PASS learning: nothing learned yet for default; a correction is stored in .../learning.db; carry at most 12 per request
SKIP mcp: disabled: MCP is opt-in
doctor: 12 PASS, 5 WARN, 0 FAIL, 4 SKIP
```

Read it as a promise: `PASS` is observed, `WARN` is degraded but usable, `SKIP`
is a subsystem that is not part of this build or is disabled, `FAIL` is the only
status that makes the command exit non-zero.

`--self-test` is the other half: it runs deterministic, headless checks of the
configuration, the echo provider, the fake grabber and the picker model, so a
packaged binary can prove it is sane without a display or a key.

## Configure the app

Everything has a default; the file only needs the keys you change. Create it with
one command instead of editing by hand:

```sh
coachhud --set app.language=it
coachhud --set provider.max_tokens=900
coachhud --dump-config          # print the complete effective configuration
```

`--set` validates before writing, writes atomically, and refuses typos: an
unknown key is an error, not a silent no-op. Add `--dump-config` (or
`--dump-theme`) to the same command to see the tree it just wrote. See
[Configuration](configuration/index.md) for the format, the profiles and the
[schema reference](configuration/reference.md) for every key.

## Point it at a model

Providers are data files in `coachhud/catalog/providers/`, grouped in four request
families. This build ships:

| Provider id | Family | Vision | Notes |
| --- | --- | --- | --- |
| `echo` | echo | no | Offline, deterministic, the factory default |
| `openai` | openai_compatible | yes | Bearer token, `/chat/completions` |
| `anthropic` | anthropic | yes | Messages API, system prompt as a field |
| `gemini` | gemini | yes | `:generateContent`, inline image parts |
| `bedrock` | bedrock | yes | InvokeModel signed with AWS SigV4 |
| `litellm-hybrid` | openai_compatible | yes | The gateway used for live checks |

```toml
[provider]
id = "litellm-hybrid"
model = "hybrid-model"
base_url = "http://<litellm-host>:4000/v1"
api_key_env = "COACH_API_KEY"
```

Keep the real host and key out of the repository: put them in a repo-local
`config.local.toml` (gitignored) and pass it with `--config config.local.toml`, or in the
environment, or in the OS keyring. Keys are resolved in that order — keyring first,
environment second, a plaintext key in the config only if you explicitly choose
`provider.api_key_storage = "plaintext"`.

Then ask the machine to prove it:

```sh
coachhud --doctor --live            # /v1/models, the model, a minimal completion
coachhud --doctor --live --vision   # plus a synthetic frame, to prove images work
coachhud --doctor --live --vision --frame shot.png --expect "Path of Exile"   # the real coach prompt on your screenshot
```

Without a key both commands report `SKIP` and exit 0, so CI and a fresh checkout
stay green while still telling the truth.

## What works today, and what does not

| Area | Today | Next |
| --- | --- | --- |
| Window and tabs | the Ask page with the attached preview, the coach state and its pause button, the teach row; 15 settings screens; History, Learned, log viewer | — |
| First run | seven-step walkthrough with the fair-play notice, the local model preselected, the cadence and the built-in tools disclosure | — |
| Themes | `coachhud-dark` and `high-contrast`, token editor with preview | — |
| Prompt | editable per profile or globally, preview, diff, reset | — |
| Providers | 45 catalog entries, four request families, keyring keys, editable endpoints | — |
| Capture, delivery, triggers | real and synthetic backends, five channels, guards | — |
| Search and memory | on by default, each with its own tab and offline tests; MCP stays off until configured | — |
| Packaging | onedir archives for Windows and Linux, smoke-tested with `--self-test` | signed installers |

Nothing here is claimed as working before it works: every page states the same truth as
`--doctor`.
