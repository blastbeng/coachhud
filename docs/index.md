# CoachHUD

**A read-only desktop gaming coach.** Pick a window with the mouse and it watches it and tells
you what to do next, on the channel you chose — without leaving the game.

CoachHUD is a Windows and Linux desktop application. You choose with the mouse the window the
model is allowed to look at; from then on the coach reads those pixels on an interval and delivers
the next move to an overlay panel, a toast, a spoken message or the history, never taking focus
away from the game. Advice builds on what it already told you in the session. A question box is
there when you want to ask something specific. It is game-agnostic and provider-agnostic: any
window, any supported model, your own prompt.

![The CoachHUD daily window: an attached window with live preview, the coach bar with its pause control, a sample advisory, the teach-the-coach row, the Ask box and the correction row](assets/screenshots/app-window.png)

*The daily screen, rendered by `visual-check.py --screenshots` over a sample window and frame: the
attached window with its live preview and state, the coach bar with its state and one pause/resume
control, a sample advisory, the teach-the-coach row, the Ask box with the three switches, and the
correction row. Search reads `needs setup` because no SearXNG instance or keyed provider is
configured; the answer was produced without it.*

![The Model page: the catalog on the left, the connection card with endpoint, model and Test connection on the right](assets/screenshots/settings-model.png)

*The Model page with a self-hosted provider selected: the endpoint is prefilled from the catalog
and editable, the model list comes from the presets, and **Test connection** asks the server for its
real models.*

![The answer panel and a toast over Path of Exile 2](assets/screenshots/overlay-panel.png)

*Delivery without focus stealing: the quest advice in the panel top-right and a short **Quest
advice ready** toast bottom-right, drawn over the running game. The game keeps the keyboard and the
mouse.*

!!! warning "Fair play first"
    CoachHUD stays in the category of *a second monitor with a language model behind it*.
    Read [Fair play](fair-play.md) before using it in a game you care about: the residual risks
    are yours and the terms of service of the game always come first.

## Features

- **It coaches while you play, on by default.** Every few seconds the loop reads the attached
  window, compares it with the frame before, and speaks only when something meaningful changed —
  the next thing to do, given what the screen shows now and what was already advised. It arms
  itself when a window is attached, `online` profiles included (with a warning), one button pauses
  it and the pause is remembered, a 45 s cooldown and a fingerprint keep it from repeating itself,
  and every pause carries a typed reason.
- **Window capture, nothing else.** An OBS-style picker with live preview and border; only the
  client area of the window you attach is read, through the same user-mode APIs a screen recorder
  uses — Windows Graphics Capture on Windows, `mss` on X11, and the desktop portal on **Wayland**
  (`ScreenCast`, then one screenshot per request without the optional stream decoder). No elevation.
- **45 providers, one data file each.** Official APIs, gateways and self-hosted servers, each one
  a TOML file with its capabilities — the generated [capability matrix](providers/index.md) lists
  them all.
- **An endpoint you can actually set.** Self-hosted providers only work with *your* address, so the
  endpoint is always visible and editable, prefilled with the catalog default, with **Use default**,
  inline URL validation and **Test connection** that asks the server for its real model list.
- **Five delivery channels.** Overlay panel (anchors, monitor, opacity, font, max lines), toast
  queue, text-to-speech, an append-only history with JSON/Markdown export, and a clipboard copy
  that only writes the answer you just asked for. None of them takes focus or intercepts a click
  meant for the game.
- **Web search, on by default.** SearXNG first (JSON, then HTML), optional keyed engines, a disk
  cache, and results injected as untrusted blocks with plain-text citations. Until a backend is
  configured it says `needs setup` and the advice is produced without it.
- **Local memory, on by default.** `sqlite-vec` on your machine (or Chroma over HTTP), a global
  collection plus one per game profile, dedupe, eviction, export/import, and runtime redaction before
  anything is stored.
- **A coach that learns, on by default.** Correct an advice in the History panel (Mine / Enemy /
  Neutral, or *ignore this advice*) and it becomes a scoped fact (`game` or `session`) the prompt
  carries from then on; an advice that contradicts a learned fact is suppressed, *What the coach
  learned* lists, edits and forgets them, and `coachhud --learned` prints the same list. Local
  file, no training.
- **A managed local model.** `llama-server` downloaded with a verified SHA256, installed
  atomically with one-command rollback, launched on the device you pick (or the CPU) with an
  ephemeral key on loopback, and always reaped on exit — with this provider nothing leaves the
  machine. The Local model page searches Hugging Face for vision models that fit your GPU,
  downloads the quant with its projector, and starts the server on the device you pick: see
  [docs/local-models](local-models/index.md).
- **MCP tools, client side only.** stdio and streamable HTTP, per-tool policy `auto` / `ask` /
  `deny`, allowlists, output caps, iteration and rate guards, and a hard denylist for anything that
  looks like input synthesis or process access.
- **An editable system prompt.** Versioned default in the package, full override in the app with a
  variable legend, live preview, diff against the default and a one-click reset.
- **A theme system that is real.** Seventeen colour tokens, `coachhud-dark` by default and
  `high-contrast` alongside, a token editor with live preview, and an overlay that can be themed
  apart from the window.
- **14 interface catalogues** — English, Italian, German, French, Spanish (Spain and a Latin
  American layer), Portuguese (Brazil), Russian, Japanese, Korean, Thai, Chinese, Polish and
  Turkish — with the answer language chosen independently.
- **Offline-first gates.** The whole surface is tested headless: fake capture backend, fake search
  fixtures, deterministic embeddings, an in-repo fake MCP server, and `--doctor --live` as the only
  network check.

## What it is

| | |
| --- | --- |
| **Read-only** | Screenshots of your window, plus clipboard text you copied yourself on explicit request. No input synthesis of any kind. |
| **Multi-provider** | 45 providers as data files: official APIs, gateways, self-hosted servers. Vision and embeddings are declared per provider, never assumed. |
| **Local-first** | API keys in the OS keyring, memory in a local database, logs on disk. No telemetry, no account, no ads. |
| **Honest** | If the answer is not visible on screen, the coach says "not visible" instead of guessing. |

## What it is not

- Not an aimbot, macro tool, autopilot or any kind of input automation, and not a "continuous play"
  mode that replaces your hands.
- Not an anti-cheat bypass, and it makes no "undetectable" or "ban-safe" claim of any kind. Read
  [fair play](fair-play.md) before you use it online.
- Not a memory reader, packet sniffer, DLL injector or process hook. It never touches game files,
  logs, caches or memory.
- Not a way to see what you cannot see: no fog-of-war, off-screen entities or hidden cooldowns.
- Not a cloud service: no sign-up, no subscription, no analytics, no ads.
- Not a plugin platform for arbitrary in-process code.

## Quickstart

Run `coachhud` with no arguments. The first start is a seven-step walkthrough that states the
fair-play position before anything else is chosen; every later start opens the application window.

1. **Model** — choose a provider, paste the API key (masked, stored in the OS keyring), point the
   endpoint at your own server if you run one, and press **Test connection**.
2. **Window** — press **Choose a window…**, pick the game from the OBS-style picker; only that
   window's client area is read, and only because you attached it.
3. **Overlay / Popup / Voice** — choose where the advice appears and how brief it must be.
4. **Ask** — type a question, press **Ask now**, read the answer. Then ask again whenever you
   want; the optional hotkey is an accelerator, never a requirement.

[Getting started](getting-started.md) walks the same path in detail, including the Model page.

## Install

=== "Windows 10/11"

    Download `coachhud-win64.zip` from
    [the latest release](https://github.com/blastbeng/coachhud/releases) and extract it anywhere
    outside `Program Files`; the archive holds the onedir tree with `CoachHUD.exe` at its root.
    No installer, no elevation prompt, no registry writes.

=== "Linux"

    Download `coachhud-linux-x64.tar.gz` from
    [the latest release](https://github.com/blastbeng/coachhud/releases), or build it locally:

    ```sh
    scripts/build-linux.sh        # -> dist/coachhud-linux-x64.tar.gz
    tar -xf dist/coachhud-linux-x64.tar.gz
    ./coachhud/coachhud
    ```

=== "From source"

    Requirements: Python 3.12 or newer, a display, and one local virtual environment — no Python
    package is installed globally. On Linux, `make deps` installs the system libraries the gate
    checks for.

    ```sh
    git clone https://github.com/blastbeng/coachhud
    cd coachhud
    scripts/dev-env.sh            # Windows: pwsh scripts/dev-env.ps1
    make deps                     # Linux: the system libraries in scripts/system-deps.txt
    make check                    # deps → i18n → lint → test → selftest → doctor → config → gendocs → hygiene → qa → visual → docs
    .venv/bin/coachhud            # the application window
    ```

Capture uses Windows Graphics Capture on Windows, `mss` on X11 and the desktop portal on
Wayland, where the target is the region of the output you crop — see
[capture](capture/index.md), [window targeting](window-targeting.md) and
[building the binaries](building.md).

## Local model

With the bundled provider nothing leaves the machine: `llama-server` and the GGUF vision model
(with its `mmproj` projector) live in your user data directory, never in the repository or the
virtual environment, and the model is selected on the first run with its size and licence stated.

**Two GPUs are recommended** — the game renders on one and the model runs on the other, so neither
waits for the other. A single GPU works and the app states the cost once (inference competes with
rendering for VRAM and compute, so expect frame drops while advice is produced) and offers the
coexistence preset: fewer GPU layers, a smaller context, aggressive idle unload and low priority. A
CPU-only machine works end to end and is slow, and the app says so. See
[hardware](local-models/hardware.md).

**Offline parity**: with the bundled engine the coaching loop is identical — capture, continuity,
advice, the same pause reasons — with no network at all. A provider error is a typed pause with
backoff, never a crash, and the app never falls back to a cloud provider by itself.

## Documentation

- [Getting started](getting-started.md) — install, first run, the Model page.
- [Window targeting](window-targeting.md) — what is captured, and the honest limits.
- [Delivery](delivery/index.md) — the five channels and their settings.
- [Ask pipeline](pipeline.md) and [Prompt](prompt/index.md) — how an answer is built, and the prompt you can rewrite.
- [Configuration reference](configuration/reference.md) — every key, generated from the schema.
- [Providers](providers/index.md) — the generated capability matrix.
- [Privacy](privacy.md), [limitations](limitations.md) and [troubleshooting](troubleshooting.md).

## Support this project

CoachHUD is a spare-time project: no ads, no telemetry, no paid tier. Donations never gate a
feature — see [Support](support.md) if it saves you a ranked game.
