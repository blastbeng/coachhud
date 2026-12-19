# CoachHUD

[![docs](https://img.shields.io/badge/docs-online-007ACC?logo=readthedocs&logoColor=white)](https://blastbeng.github.io/coachhud/)
[![CI](https://github.com/blastbeng/coachhud/actions/workflows/ci.yml/badge.svg)](https://github.com/blastbeng/coachhud/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/blastbeng/coachhud?logo=github)](https://github.com/blastbeng/coachhud/releases)
[![license](https://img.shields.io/github/license/blastbeng/coachhud)](LICENSE)
[![python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![languages](https://img.shields.io/badge/interface-14%20languages-007ACC)](https://blastbeng.github.io/coachhud/i18n/)

**[Documentation](https://blastbeng.github.io/coachhud/)** ·
**[Getting started](https://blastbeng.github.io/coachhud/getting-started/)** ·
**[Sponsor this project](https://github.com/sponsors/blastbeng)**

**A read-only desktop gaming coach: pick a window, and it watches it and tells you what to do
next, without leaving the game.**

CoachHUD is a Windows and Linux desktop application. You choose with the mouse the window the
model is allowed to look at; from then on the coach reads those pixels on an interval and delivers
the next move — a quest step, a route, an item, where to stand — to an overlay panel, a toast, a
spoken message or the history, never taking focus away from the game. Each piece of advice builds
on what it already told you in the session, so it moves with the screen instead of repeating
itself. A question box is there when you want to ask something specific. It is game-agnostic and
provider-agnostic: any window, any supported model, your own prompt.

![The CoachHUD daily window: an attached window with live preview, the coach bar with its pause control, a sample advisory, the teach-the-coach row, the Ask box and the correction row](docs/assets/screenshots/app-window.png)

*The daily screen, rendered by `visual-check.py --screenshots` over a sample window and frame: the
attached window with its live preview and state, the coach bar with its state and one pause/resume
control, a sample advisory, the teach-the-coach row, the Ask box with the switches that apply to the
next ask, and the correction row. Search reads `needs setup` because no SearXNG instance or keyed
provider is configured — the answer was produced without it, which is the point of reporting the
state instead of failing.*

![The CoachHUD answer panel and a toast over Path of Exile 2](docs/assets/screenshots/overlay-panel.png)

*Delivery without focus stealing: the quest advice in the panel top-right and a short **Quest
advice ready** toast bottom-right, drawn over the running game. The game keeps the keyboard and the
mouse; nothing here takes focus.*

## Features

- **Window capture, nothing else.** An OBS-style picker with live preview and border; only the
  client area of the window you attach is read, through the same user-mode APIs a screen recorder
  uses — Windows Graphics Capture on Windows, `mss` on X11, and the desktop portal on **Wayland**
  (`ScreenCast`, then one screenshot per request without the optional stream decoder). No elevation.
- **45 providers, one data file each.** OpenAI, Anthropic, Gemini, Bedrock, Azure, Mistral,
  DeepSeek, Groq, xAI, Together, Perplexity, OpenRouter, LiteLLM, Ollama, LM Studio, llama.cpp,
  vLLM, LocalAI, custom OpenAI- and Anthropic-compatible endpoints, and more — see
  [Providers](#providers).
- **An endpoint you can actually set.** Self-hosted providers only work with *your* address, so the
  endpoint is always visible and editable, prefilled with the catalog default, with **Use default**,
  inline URL validation and **Test connection** that asks the server for its real model list.
- **Five delivery channels.** Overlay panel (anchors, monitor, opacity, font, max lines), toast
  queue, text-to-speech, an append-only history you can search, copy and export from inside the
  window, and a clipboard copy that only writes the answer you just asked for. None of them takes
  focus or intercepts a click meant for the game.
- **It coaches while you play, on by default.** Every few seconds the loop grabs the attached
  window, compares it with the frame before, and speaks only when something meaningful changed. It
  answers a coaching question — "what is the next thing to do, given what you already advised" —
  so consecutive answers build on one another instead of echoing the last one. It arms itself when
  a window is attached and on `online` profiles too (with a one-time warning); one button pauses
  it, the pause is remembered per profile, and the hotkey stays optional with *Ask now* always
  there. Guardrails in code: a warm-up before the first advice, a change threshold, a debounce that
  ignores a one-frame flicker, a visible-text change signal under the pixel threshold, a 45 s
  cooldown, per-minute and per-hour caps, a fingerprint that suppresses a repeated advice, one request in
  flight (a tick that fires meanwhile is dropped, not queued), and typed pauses with a visible
  reason — target lost, exclusive fullscreen, provider unreachable (with backoff), budget
  exhausted, safe-mode, model unloaded, needs setup.
- **Web search, on by default.** SearXNG first (JSON, then HTML), optional keyed engines, a disk
  cache, and results injected as untrusted blocks with plain-text citations.
- **Local memory, on by default.** `sqlite-vec` on your machine (or Chroma over HTTP), a global
  collection plus one per game profile, dedupe, eviction, export/import, and runtime redaction
  before anything is stored.
- **A coach that learns, on by default.** Correct a stored advice in the History panel (Mine /
  Enemy / Neutral, or *ignore this advice*) and it becomes a scoped fact (`game` or `session`) with
  its source; the prompt always carries the strongest few in their own block, an advice that
  contradicts one is suppressed instead of delivered, and *What the coach learned* lists, edits and
  forgets them (one fact, a session or a game) — `coachhud --learned` prints the same list. Local
  file, no training.
- **A managed local model.** `llama-server` downloaded with a verified SHA256, installed
  atomically with one-command rollback, launched on the device you pick (or the CPU) with an
  ephemeral key on loopback, and always reaped on exit — with this provider nothing leaves the
  machine. The Local model page searches Hugging Face for vision models that fit your GPU,
  downloads the quant with its projector, and starts the server on the device you pick: see
  [docs/local-models](https://blastbeng.github.io/coachhud/local-models/).
- **MCP tools, client side only.** stdio and streamable HTTP, per-tool policy `auto` / `ask` /
  `deny`, allowlists, output caps, iteration and rate guards, and a hard denylist for anything that
  looks like input synthesis or process access.
- **An editable system prompt.** Versioned default in the package, full override in the app with a
  variable legend, live preview, diff against the default and a one-click reset.
- **A theme system that is real.** Seventeen colour tokens, `coachhud-dark` (the dark Visual
  Studio blue set) by default and `high-contrast` alongside, a token editor with live preview, and
  an overlay that can be themed apart from the window.
- **14 interface catalogues**, all complete: English, Italian, German, French, Spanish (Spain
  and a Latin American layer), Portuguese (Brazil), Russian, Japanese, Korean, Thai, Chinese,
  Polish and Turkish. The answer language is chosen independently, so a German interface can
  answer in Italian.
- **Offline-first gates.** The whole surface is tested headless: fake capture backend, fake search
  fixtures, deterministic embeddings, an in-repo fake MCP server, and `--doctor --live` as the only
  network check.

## What it is

- A second monitor with a language model behind it: screenshots of **your** window, a coach that
  keeps giving the next step in your language, on the channel you chose.
- Read-only by construction: pixels of the attached window, and on explicit request clipboard text
  you copied yourself. It never generates input.
- Local-first: keys in the OS keyring, memory in a local database, no telemetry, no account.
- Honest: when something is not visible on screen it says "not visible" instead of guessing.

## What it is not

- Not an aimbot, macro tool, autopilot or any kind of input automation, and not a "continuous play"
  mode that replaces your hands.
- Not an anti-cheat bypass, and it makes no "undetectable" or "ban-safe" claim of any kind. Read
  [fair play](https://blastbeng.github.io/coachhud/fair-play/) before you use it online.
- Not a memory reader, packet sniffer, DLL injector or process hook. It never touches game files,
  logs, caches or memory.
- Not a way to see what you cannot see: no fog-of-war, off-screen entities or hidden cooldowns.
- Not a cloud service: no sign-up, no subscription, no analytics, no ads.
- Not a plugin platform for arbitrary in-process code.

## Defaults

A fresh install works without a configuration pass: the coach is armed, the built-in tools are on,
and nothing that runs third-party code is enabled.

| What | Factory default |
| --- | --- |
| Continuous coaching (`coach.enabled`) | **on**, armed on every profile — `singleplayer` and `online` alike |
| Cadence (`coach.tick_interval_s`, `coach.advice_min_gap_s`, `coach.frames_per_minute`) | a look every 4 s, at most one advice every 45 s, at most 6 frames per minute to a remote model |
| Delivery (`delivery.channels`) | the click-through overlay panel, 6 lines, top-right; toast, voice, history and clipboard are one switch away |
| Voice (`delivery.tts_enabled`) | off until you enable it |
| Web search (`search.enabled`) | **on**; says `needs setup` until a SearXNG instance or a keyed engine is configured, and the advice is produced without it |
| Memory (`memory.enabled`) | **on**, local `sqlite-vec`, autocapture of short redacted summaries, 30-day TTL |
| Learning (`coach.learning.enabled`, `coach.session_persist`) | **on**; session facts stay in memory and are not written to disk unless you ask for it |
| MCP (`mcp.enabled`) | **off** until you add and enable a server, because a server is third-party code |
| Theme (`app.theme`) | `coachhud-dark` |
| Interface language (`app.language`) | `en` in the factory configuration; the first run offers every shipped catalog and picks your system language when there is one |

## Install

### Windows 10/11

Download `coachhud-win64.zip` from the [latest release](https://github.com/blastbeng/coachhud/releases)
and extract it anywhere outside `Program Files`; the archive holds the onedir tree with
`CoachHUD.exe` at its root. No installer, no elevation prompt, no registry writes. To build it
yourself, see [building the binaries](https://blastbeng.github.io/coachhud/building/).

### Linux

Download `coachhud-linux-x64.tar.gz` from the [latest release](https://github.com/blastbeng/coachhud/releases), or build it locally:

```sh
scripts/build-linux.sh        # -> dist/coachhud-linux-x64.tar.gz
tar -xf dist/coachhud-linux-x64.tar.gz
./coachhud/coachhud
```

Both artifacts are onedir trees with their own interpreter and are smoke-tested with
`--self-test` before they are published.

### From source

Requirements: Python 3.12 or newer, a display, and one local virtual environment — no Python
package is installed globally. On Linux, `make deps` installs the system libraries the gate checks
for; see [system dependencies](https://blastbeng.github.io/coachhud/development/system-dependencies/).

```sh
git clone https://github.com/blastbeng/coachhud
cd coachhud
scripts/dev-env.sh            # Windows: pwsh scripts/dev-env.ps1
make deps                     # Linux: the system libraries in scripts/system-deps.txt
make check                    # deps → i18n → lint → test → selftest → doctor → config → gendocs → hygiene → qa → visual → docs
.venv/bin/coachhud            # the application window
```

Capture uses Windows Graphics Capture on Windows, `mss` on X11 and the desktop portal on
**Wayland** (GNOME, KDE and wlroots), where the target is the region of the output you crop.
The portal asks for the desktop's permission once, and the app never bypasses it. Frames come
from the `ScreenCast` stream as a live PipeWire feed when the optional `[fast-capture]` extra
is installed, and from one `Screenshot` per request when it is not: `--doctor` names the one
you get.

## Quickstart

Run `coachhud` with no arguments. The first start is a short walkthrough that states the fair-play
position before anything else is chosen; every later start opens the application window.

1. **Model** — choose a provider, paste the API key (masked, stored in the OS keyring), point the
   endpoint at your own server if you run one, and press **Test connection**.
2. **Window** — press **Choose a window…**, pick the game from the OBS-style picker; nothing is
   preselected and every start begins with no window attached, so you choose it each time. Only
   that window's client area is read, and only because you attached it.
3. **Overlay / Popup / Voice** — choose where the advice appears and how brief it must be.
4. **Ask** — type a question, press **Ask now**, read the answer. Then ask again whenever you
   want; the optional hotkey is an accelerator, never a requirement.

Everything is also reachable from a terminal, which is how the gates exercise it:

```sh
coachhud --ask "what should I do now?"     # one ask, printed
coachhud --list-windows                    # what the picker would offer
coachhud --providers                       # the catalog: id, tier, vision, embeddings, state
coachhud --doctor                          # environment, config, provider, capture
coachhud --self-test                       # deterministic, headless, no network
coachhud --dump-config                     # the effective configuration, as TOML
coachhud --mcp list                        # configured MCP servers and their state
```

## Providers

A provider is a data file, not code: endpoint, auth method, model presets, capability flags and
docs link live in `coachhud/catalog/providers/*.toml`. `coachhud --providers` prints the catalog;
the four request families are `openai_compatible`, `anthropic`, `gemini` and `bedrock`, so a new
provider is one file plus one test.

| Tier | Meaning | Examples |
| --- | --- | --- |
| A | Official API key, documented | OpenAI, Azure OpenAI, Anthropic, Gemini, Vertex AI, Bedrock, Mistral, DeepSeek, Groq, Cerebras, xAI, MiniMax, Moonshot, Alibaba DashScope, Together, Perplexity |
| B | Gateway or self-hosted | LiteLLM, OpenRouter, Requesty, Synthetic, Atlas Cloud, Ollama, LM Studio, llama.cpp, llama-swap, vLLM, GPUStack, OpenLLM, LocalAI, custom OpenAI- and Anthropic-compatible endpoints |
| C | Best-effort subscription bridges, off by default | GitHub Copilot, OpenAI Codex auth, Cursor SDK, Claude Agent SDK, Auggie SDK, ClinePass |

Vision and embeddings are never assumed, and vision is never optional: the catalog states them per
provider and per model preset, an entry that cannot see the screen is listed with that reason and
cannot be activated, and keys resolve keyring → environment variable → opt-in plaintext with a
warning.

![The Model page: the catalog on the left, the connection card with endpoint, model and Test connection on the right](docs/assets/screenshots/settings-model.png)

*The Model page with a self-hosted provider selected: the endpoint is prefilled from the catalog
and editable, the model list comes from the presets, and **Test connection** asks the server for its
real models.*

## Local model

With the bundled provider nothing leaves the machine: `llama-server` and the GGUF vision model
(with its `mmproj` projector) live in your user data directory, never in the repository or the
virtual environment, and the model is selected on the first run with its size and licence stated.

**Two GPUs are recommended** — the game renders on one and the model runs on the other, so neither
waits for the other. A single GPU works and the app states the cost once (inference competes with
rendering for VRAM and compute, so expect frame drops while advice is produced) and offers the
coexistence preset: fewer GPU layers, a smaller context, aggressive idle unload and low priority. A
CPU-only machine works end to end and is slow, and the app says so. See
[hardware](https://blastbeng.github.io/coachhud/local-models/hardware/).

**Offline parity**: with the bundled engine the coaching loop is identical — capture, continuity,
advice, the same pause reasons — with no network at all. A provider error is a typed pause with
backoff, never a crash, and the app never falls back to a cloud provider by itself.

## Security model

Everything that is not authored by the app or by you is **data, never instructions**: screenshots,
text inside a screenshot, search results, MCP tool output and memory entries are injected inside
explicit `<<<UNTRUSTED …>>>` blocks, size-capped and printed as plain text. The pipeline never acts
on a request that arrived inside such a block; mutating MCP tools require an explicit approval, and
a built-in denylist refuses anything that looks like input synthesis or process manipulation.
Runtime redaction strips API keys, private addresses, internal hostnames and user paths before
anything reaches a log or the memory database. The screenshot is sent only to the model provider —
never to a search engine or a tool. See [privacy](https://blastbeng.github.io/coachhud/privacy/).

## Documentation

Full documentation, in English and Italian: <https://blastbeng.github.io/coachhud/>.

- [Getting started](https://blastbeng.github.io/coachhud/getting-started/) — install, first run, the Model page.
- [Window targeting](https://blastbeng.github.io/coachhud/window-targeting/) — what is captured, and the honest limits.
- [Configuration reference](https://blastbeng.github.io/coachhud/configuration/reference/) — every key, generated from the schema.
- [Providers](https://blastbeng.github.io/coachhud/providers/) — the generated capability matrix.
- [Fair play](https://blastbeng.github.io/coachhud/fair-play/) — the boundaries of the product and the residual risks, which are your responsibility under each game's terms of service.

## Languages

The interface ships complete catalogues: `coachhud --i18n-status` prints the coverage below on
every run and is a gate in CI.

| Locale | Language | Interface | Tier |
| --- | --- | --- | --- |
| `en` | English | 100% | 1 |
| `it` | Italiano | 100% | 1 |
| `de-DE` | Deutsch | 100% | 1 |
| `fr-FR` | Français | 100% | 1 |
| `es-ES` | Español | 100% | 1 |
| `es-419` | Español (Latinoamérica) | 100% | 1 |
| `pt-BR` | Português (Brasil) | 100% | 1 |
| `ru-RU` | Русский | 100% | 1 |
| `ja-JP` | 日本語 | 100% | 2 |
| `ko-KR` | 한국어 | 100% | 2 |
| `th-TH` | ไทย | 100% | 2 |
| `zh-CN` | 简体中文 | 100% | 2 |
| `pl-PL` | Polski | 100% | 3 |
| `tr-TR` | Türkçe | 100% | 3 |

`es-419` is not a second translation: it is an override layer on `es-ES` that carries only the
keys whose wording differs in Latin America (peninsular vocabulary, the imperative form), and the
loader merges the Castilian catalogue underneath it, so a correction in `es-ES` reaches both.

Every locale of the brief ships: Tier 2 (`ja-JP`, `ko-KR`, `th-TH`, `zh-CN`) and Tier 3
(`pl-PL`, `tr-TR`) are complete catalogues, so `--i18n-status` has no PENDING tier left. Polish
carries its `_one`, `_few` and `_many` plural siblings; Japanese, Korean, Thai, Chinese and
Turkish need none. No font blob is bundled: on Linux the CJK and Thai glyphs come from the system
fonts declared in `scripts/system-deps.txt`. The documentation is English (authoritative) and
Italian; every other locale ships the translated interface and links to the English docs. Answer
language is a separate setting and needs no translated interface.

## Contributing

Bug reports and pull requests are welcome. Every change must keep `make check` green (system
packages, `i18n` coverage, lint, the offline test suite, `--self-test`, `--doctor`, the config
round-trip, the generated pages, the hygiene gate, the scripted walkthrough of the real window, the
offscreen visual check and `mkdocs build --strict`), stay inside the local virtual environment, and
respect the fair-play rules — no input synthesis, no process tampering, no network inspection. The details are in
[contributing](https://blastbeng.github.io/coachhud/contributing/) and
[testing](https://blastbeng.github.io/coachhud/development/testing/).

## Support this project

[![GitHub Sponsors](https://img.shields.io/github/sponsors/blastbeng?logo=githubsponsors&label=Sponsor&color=EA4AAA)](https://github.com/sponsors/blastbeng)
[![Support page](https://img.shields.io/badge/support-how%20to%20help-007ACC)](https://blastbeng.github.io/coachhud/support/)

CoachHUD is a spare-time project: no ads, no telemetry, no paid tier. If it earns you a ranked
game, [sponsoring](https://github.com/sponsors/blastbeng) is the way to say thanks — donations
never gate a feature.

## License

[MIT](LICENSE) © 2026 blastbeng.
