# CoachHUD

**A read-only desktop gaming coach.** Pick a window with the mouse, ask a vision model a
question, and read the answer on the channel you chose — without leaving the game.

CoachHUD is generic and multi-game: any window, any provider, your own prompt. It captures only
the client area of the window you attached, sends those pixels to the language model you
configured, and delivers advice through an overlay panel, a toast, speech or the history. It
never generates input, never inspects game memory and never touches anti-cheat software.

![The CoachHUD Ask page: attached window with live preview, question box, Ask now and the answer](assets/screenshots/app-window.png)

*The application window of the current build, rendered on a headless display with a synthetic
placeholder frame in the preview: the attached window and its state, one question box, one
`Ask now` button, the three per-request switches, the last answer, and twelve settings pages
behind it. No
game was running and no model was asked.*

![The overlay panel with a coaching answer, and a toast, over a sample window](assets/screenshots/overlay-panel.png)

*The delivery side of the same build: the answer panel anchored top-right and a toast
bottom-right, over the same synthetic placeholder window.*

!!! warning "Fair play first"
    CoachHUD stays in the category of *a second monitor with a language model behind it*.
    Read [Fair play](fair-play.md) before using it in a game you care about: the residual risks
    are yours and the terms of service of the game always come first.

## Status

This documentation site ships with the **interface** build: the application window with its
twelve settings pages, the first-run walkthrough with the fair-play notice, the theme system,
and behind it
everything already shipped — the validated configuration, the full provider catalog, window
targeting with a real capture backend plus a synthetic one for tests, the delivery subsystem
(overlay panel, toasts, voice, history, clipboard, each with its own template and brevity limit),
the triggers (*Ask now*, the optional hotkey, continuous mode with its guards), the ask pipeline
with the editable system prompt, web search, shared memory and MCP tools. Packaging is the last
milestone; every page states what is available today instead of claiming features that do not
exist yet.

## What it is

| | |
| --- | --- |
| **Read-only** | Screenshots of your window, plus clipboard text you copied yourself on explicit request. No input synthesis of any kind. |
| **Multi-provider** | 30+ providers as data files: official APIs, gateways, self-hosted servers. Vision and embeddings are declared per provider, never assumed. |
| **Local-first** | API keys in the OS keyring, memory in a local database, logs on disk. No telemetry, no account, no ads. |
| **Honest** | If the answer is not visible on screen, the coach says "not visible" instead of guessing. |

## What it is not

- Not an aimbot, macro tool, autopilot or any form of input automation.
- Not an anti-cheat bypass, and it makes no "undetectable" claim.
- Not a memory reader, packet sniffer, injector or hooking tool.
- Not a way to see what you cannot see: no fog-of-war, off-screen or hidden-state inference.
- Not a plugin platform for arbitrary in-process code.

## Quickstart

1. **Provider** — choose one, paste the API key (stored in the OS keyring), run the connection
   test.
2. **Window** — pick the game window from the OBS-style picker; only its client area is read,
   and only after explicit attachment.
3. **Delivery** — overlay panel, toast, voice or history, each with its own position, contrast
   and brevity limit.
4. **Ask** — click *Ask now*; the optional hotkey is only an accelerator, never a requirement.

## Install

=== "Windows 10/11"

    Download `coachhud-win64.zip` from
    [releases](https://github.com/blastbeng/coachhud/releases), extract it outside
    `Program Files`, and run `CoachHUD.exe`. There is no installer and no elevation prompt.

=== "Linux (X11)"

    ```sh
    tar -xf coachhud-linux-x64.tar.gz
    ./coachhud/coachhud
    ```

    Wayland sessions are not supported for capture: the app reports it clearly instead of
    pretending.

=== "From source"

    ```sh
    git clone https://github.com/blastbeng/coachhud
    cd coachhud
    scripts/dev-env.sh          # Windows: pwsh scripts/dev-env.ps1
    .venv/bin/python scripts/run_steps.py all
    ```

## Support this project

CoachHUD is a spare-time project: no ads, no telemetry, no paid tier. Donations never gate a
feature — see [Support](support.md) if it saves you a ranked game.
