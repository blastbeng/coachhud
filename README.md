# CoachHUD

[![docs](https://img.shields.io/badge/docs-online-007ACC?logo=readthedocs&logoColor=white)](https://blastbeng.github.io/coachhud/)
[![release](https://img.shields.io/github/v/release/blastbeng/coachhud?logo=github)](https://github.com/blastbeng/coachhud/releases)
[![license](https://img.shields.io/github/license/blastbeng/coachhud)](LICENSE)
[![python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)

**A read-only desktop gaming coach: pick a window, ask a vision model for advice, get it
back without leaving the game.**

CoachHUD is a desktop app for Windows and Linux. You choose, with the mouse, the window the
model is allowed to look at; the app captures only those pixels and shows the answer in an
overlay panel, a toast, a spoken message or the history — without stealing focus from the game.
It is game-agnostic: any window, any provider, your own prompt.

![The CoachHUD Ask page: attached window with live preview, question box, Ask now and the answer](docs/assets/screenshots/app-window.png)

*The application window of the current build, rendered on a headless display with a synthetic
placeholder frame in the preview — no game was running and no model was asked. The attached window
and its state, one question box, one **Ask now** button, the three per-request switches, the last
answer as the landing page, and twelve settings pages behind it.*

![The CoachHUD overlay panel and a toast over a sample window](docs/assets/screenshots/overlay-panel.png)

*The delivery side: answer panel top-right, toast bottom-right, over the same placeholder window.*

> **Status: the application window.** A fresh install goes through a six-step walkthrough that
> states the fair-play position before anything else is chosen, then opens one window: the attached
> window with a live preview and state, one question box, **Ask now**, the three switches valid for
> the next ask (search, memory, tools), the last answer, and twelve settings pages — Model,
> Window, Overlay, Popup, Voice, Search, Memory, Tools, Prompt, Triggers, Theme, Advanced. Everything is
> painted from theme tokens (`visual-studio-dark` by default, `high-contrast` alongside, a token
> editor with live preview and a user-theme folder), in English and Italian. Behind the window:
> the validated configuration, the full provider catalog, capture with the OBS-style picker, the
> four delivery channels, the triggers, the ask pipeline with the editable system prompt, opt-in
> web search, shared memory and MCP tools — all verified offline, and by `--doctor --live` where a
> key exists. Packaging is the next milestone. The [roadmap](#roadmap) maps it, and nothing here is
> presented as working before it is.

## What it is

- A second monitor with a language model behind it: screenshots of **your** window, a question,
  an answer — concise, in your language, on the channel you chose.
- Read-only by construction: it reads pixels of the attached window and, on explicit request,
  clipboard text you copied yourself. It never generates input.
- Local-first: keys in the OS keyring, memory in a local SQLite database, no telemetry.
- Honest: when something is not visible on screen, it says "not visible" instead of inventing.

## What it is not

- Not an aimbot, macro tool, autopilot or any kind of input automation. No input synthesis of
  any sort, no "continuous play" that replaces your hands.
- Not an anti-cheat bypass, and it makes no "undetectable" claim of any kind. See
  [fair play](https://blastbeng.github.io/coachhud/fair-play/).
- Not a memory reader, packet sniffer, DLL injector or process hook. It does not touch game
  files, logs or caches.
- Not a way to see what you cannot see: no fog-of-war, off-screen or hidden-state inference.
- Not a cloud service: no account, no subscription, no analytics, no ads.
- Not a plugin platform for arbitrary in-process code.

## Install

### Windows 10/11

1. Build or download `coachhud-win64.zip` (`pwsh scripts/build-exe.ps1` produces the same file
   locally; release assets are attached to the tags).
2. Extract it anywhere outside `Program Files` and run `CoachHUD.exe`. No installer, no
   elevation prompt.

### Linux (X11)

```sh
scripts/build-linux.sh        # produces dist/coachhud-linux-x64.tar.gz
tar -xf dist/coachhud-linux-x64.tar.gz
./coachhud/coachhud
```

Both builds are onedir trees with their own interpreter and a `--self-test` gate; see
[building the binaries](https://blastbeng.github.io/coachhud/building/). Wayland sessions are not
supported for capture: the app says so and points to the docs instead of pretending. Running from
source needs Python 3.12+ and a single local virtual environment:

```sh
git clone https://github.com/blastbeng/coachhud
cd coachhud
scripts/dev-env.sh     # Windows: pwsh scripts/dev-env.ps1
.venv/bin/coachhud --doctor
```

## Quickstart (four steps)

Run `coachhud` with no arguments: the first start is a six-step walkthrough (language and the
fair-play notice, provider, key, window, delivery, optional subsystems) and every later start is
the application window.

1. **Provider** — pick one from the catalog, paste your API key (stored in the OS keyring) and
   run the connection test.
2. **Window** — choose the game window from the OBS-style picker; only its client area is
   captured, and only after you attach it explicitly.
3. **Delivery** — overlay panel, toast, voice or history; each with its own position, colours
   and brevity limit.
4. **Ask** — click *Ask now* (or bind the optional hotkey) and read the advice on the channel
   you picked. From a terminal, without any window: `coachhud --ask "what should I do now?"`.

Every answer passes through a system prompt you can rewrite in the **Prompt** tab — monospace
editor, variable legend, live preview, diff and reset — or from a terminal:
`coachhud --prompt` prints the one in use, `--prompt-set` validates and saves yours,
`--prompt-diff` shows what changed. The **Theme** tab edits the seventeen colour tokens with a live
preview (`--dump-theme` prints them) and saves your version as a user theme instead of touching
the shipped files.

## Providers

Every provider is a data file, not code: `base_url`, auth method, model presets, capability
flags and docs link live in `coachhud/catalog/providers/*.toml`, and `coachhud --providers`
prints the catalog. The four request families are `openai_compatible`, `anthropic`, `gemini`
and `bedrock`.

| Tier | Meaning | Examples |
| --- | --- | --- |
| A | Official API key, documented | OpenAI, Azure OpenAI, Anthropic, Gemini, Vertex AI, Bedrock, Mistral, DeepSeek, Groq, xAI, Together, Perplexity |
| B | Gateway or self-hosted | LiteLLM, OpenRouter, Ollama, LM Studio, llama.cpp, vLLM, LocalAI, custom OpenAI-compatible |
| C | Best-effort subscription bridges, off by default | GitHub Copilot, Claude Agent SDK, Cursor SDK — enabled only with an explicit warning |

Vision and embeddings are never assumed: the catalog states them per provider and the UI shows a
text-only banner when the selected model cannot see images.

## Documentation

Full documentation, in English and Italian: <https://blastbeng.github.io/coachhud/>.
Start with [fair play](https://blastbeng.github.io/coachhud/fair-play/) — it defines the
boundaries of the product and the residual risks, which are your responsibility under each
game's terms of service.

## Roadmap

| Milestone | Content | Release |
| --- | --- | --- |
| M0 | Foundations: package, tooling, gates, docs site, fair-play notice | 0.1 |
| M1 | Config schema, CLI, `--doctor`, `--self-test`, echo provider, fake capture | 0.1 (shipped) |
| M2–M3 | Provider core, four family adapters, full catalog, picker UI | 0.3 |
| M4–M6 | Capture and window picker, delivery channels, triggers | 0.4 (shipped) |
| M7 | Pipeline, per-channel templates, editable system prompt | 0.7 (shipped) |
| M8 | Web search: chain, cache, untrusted fencing, citations | 0.8 (shipped) |
| M9 | Shared memory: `sqlite-vec` / Chroma, collections, redaction, dedupe | 0.9 (shipped) |
| M10 | MCP client: stdio/HTTP, tool policies, denylist, guards, logging | 1.0 (shipped) |
| M11 | Full GUI: twelve tabs, themes and token editor, walkthrough, i18n | 1.0 (shipped) |
| M12 | Packaging: PyInstaller onedir, theme-driven icons, smoke test | 1.1 (shipped) |
| M13 | CI/release hardening and the complete EN+IT docs | 1.1 (shipped) |

## Support this project

[![GitHub Sponsors](https://img.shields.io/github/sponsors/blastbeng?logo=githubsponsors&label=Sponsor&color=EA4AAA)](https://github.com/sponsors/blastbeng)
[![Support page](https://img.shields.io/badge/support-how%20to%20help-007ACC)](https://blastbeng.github.io/coachhud/support/)

CoachHUD is a spare-time project: no ads, no telemetry, no paid tier. If it saves you a
ranked game, [sponsoring](https://github.com/sponsors/blastbeng) is the way to say thanks —
donations never gate a feature.

## License

[MIT](LICENSE) © 2026 blastbeng.
