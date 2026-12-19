# Limitations

CoachHUD is deliberately narrow. This page lists what it cannot do, so the boundary is clear
before you install it.

## What the app is

A second monitor with a language model behind it: it reads the pixels of a window you attach,
optionally searches, recalls its own memory and calls the MCP tools you enabled, then answers on
the channel you chose. It never moves your character, never presses a key and never reads a game
process.

## Capture and overlays

- **Exclusive fullscreen** is not supported: capture and overlay need a borderless-window or
  windowed game. The app says so instead of pretending it worked.
- **Wayland capture goes through the desktop portal.** The compositor does not let an
  ordinary client read another application's window, so the target is a region of the output
  and the desktop asks for permission once. Frames come from the `ScreenCast` portal as a
  live PipeWire stream when the optional `[fast-capture]` extra is installed; without it the
  portal hands one `Screenshot` per request, which means slower ticks and no live preview,
  and the app says which of the two you have. With the optional `[layer-shell]` extra and a
  compositor that advertises `zwlr_layer_shell_v1` the panel is anchored in the layer shell;
  otherwise its placement is up to the compositor. See [Wayland](capture/wayland.md).
- **Only the client area** of the attached window is captured. Launchers, title bars and other
  windows are not part of the screenshot.
- **One target at a time.** There is no multi-window, multi-monitor mosaic: you attach one window
  and that is what the model sees.
- **HDR and unusual colour spaces** are captured as delivered. The preview can look different
  from the game; the model receives the raw frame.
- **Protected content** (DRM video surfaces, some anti-cheat protected windows) can return a black
  frame from the documented capture API. There is no bypass, by design.

## The model

- **Vision is required, never assumed.** The catalog states `vision = yes/no/unknown` per
  provider and per model preset. A provider or preset that reports `no` is listed with that reason
  and cannot be activated: selection refuses it, an ask names the fix as a typed error, and the
  coach shows `needs setup` instead of narrating a screen it cannot see. An `unknown` entry is
  settled once at activation with an 8×8 generated image — never a screenshot — and the verdict is
  remembered per provider and model in `provider.vision_probed`, so the question is asked once.
- **OCR is optional and local.** Text in the screenshot is read by the model's own vision, if it
  has any. Installing the `[ocr]` extra (`pytesseract`, with the `tesseract` binary from the
  operating system) adds a local pass that reads the frame before the request, so the observation
  carries the visible text and a scene label even before the model answers; without it `--doctor`
  reports `needs setup` and the model-side reading is the only path. The frame stays on the machine
  either way, and the model's reply still replaces the local reading when the two disagree.
- **One request in flight, and nothing is ever queued.** Asking again while an answer is being
  generated is refused with the reason, and a coaching tick that fires meanwhile is dropped and
  counted; nothing waits in a backlog, so a slow model cannot deliver stale advice. There is no
  parallel fan-out.
- **The model can be wrong.** Advice is an opinion on one screenshot. The shipped prompt tells it
  to say "not visible" rather than guess, but a model can still guess.
- **No hidden information.** The model sees what you see on screen at that moment: no fog of war,
  no off-screen entities, no hidden cooldowns, no game memory.

## Delivery

- **Overlays are read-only and click-through.** They never accept input, and they are not shown
  when the target is not attached.
- **Voice output depends on the provider or the system voice.** There is no bundled neural voice;
  quality and language support vary, and TTS can fail without blocking the text answer.
- **The spoken form is expanded, not translated.** Abbreviation and digit tables ship for every
  shipped answer language — `en`, `it`, `de`, `fr`, `es`, `pt`, `ru`, `pl`, `tr`, `ja`, `ko`,
  `zh` and `th`; a language outside that set is spoken as written, and one whose voice reads
  digits badly without a table keeps its digits.
- **The voice starts with the first sentence of the answer**, as soon as the answer exists, and
  reads the rest one sentence at a time; a new answer or *Stop* abandons the remainder between
  two sentences. What the voice does *not* do is start on the model's partial text: a coaching
  advisory is still unfiltered until it is complete, and the duplicate fingerprint, a learned
  fact the player corrected and the player's own "this advice is wrong" all decide *after* the
  answer exists. Speaking it earlier would mean reading out advice the coach then withdraws,
  which is the one thing the [coach loop](coaching/index.md#the-coach-loop) forbids, so the first
  sentence starts as soon as the accepted advice exists and not one token before.
- **No hotkey is required** for any feature; the hotkey is an optional accelerator and can be
  unbound. On Wayland it exists only through the desktop's `GlobalShortcuts` portal: a desktop
  without that portal has no system-wide accelerator, the app says which package provides it, and
  a grab on XWayland is never presented as one.
- **The loop is textual evidence only.** It compares downscaled pixels, the optional local OCR
  reading and what the model reports; "what changed" is a change signal on the pixels and on the
  extracted visible text, not a parsed HUD. A change in the visible text counts even under
  `change_threshold`, and a transient change must persist for `coach.debounce_ticks` observations,
  so a single-frame flicker is ignored. It never plays and never decides an input; `online` profiles
  keep it armed, with a warning.

## Search, memory and MCP

- **Search is on by default** and never sends the screenshot. Results are remote, untrusted
  text; a broken or unreachable search backend degrades to "no results", never to a fabricated
  one, and an unconfigured chain reports `needs setup` while the advice is still produced.
- **Memory is local-first and text-only.** Screenshots are never stored. The deterministic
  hashing fallback keeps things working offline but recalls worse than a real embedding model.
- **MCP servers are third-party code.** The app ships none, cannot vouch for one, and denies tools
  that look like input synthesis or process control.
- **No plugin system** for arbitrary in-process code. MCP is the supported extension point.

## Platform and packaging

- **Windows and Linux only**, 64-bit. No macOS build and no macOS support promise.
- **No installer and no auto-update.** You download an archive, extract it and run the binary.
- **No telemetry and no crash reporting.** Diagnostics are what `--doctor`, the logs and an issue
  report contain.
- **The packaged Linux build loads the system's Qt, X11 and Wayland libraries.** It needs
  `libgl1`, `libegl1`, `libfontconfig1`, `libdbus-1-3`, `libxkbcommon-x11-0`, `libxcb-cursor0`,
  `libxcb-icccm4`, `libxcb-image0`, `libxcb-keysyms1`, `libxcb-randr0`, `libxcb-render-util0`,
  `libxcb-shape0`, `libxcb-xinerama0`, `libxcb-xkb1`, `libx11-6`, `libx11-xcb1`, `libxext6`,
  `xdg-desktop-portal`, `fonts-noto-cjk` and `fonts-thai-tlwg`. [System dependencies](development/system-dependencies.md) names every
  package with its minimum version and the Fedora/Arch equivalents, `make deps` installs them
  once and `--doctor` reports what is missing; the release notes carry the same list. The
  Windows archive carries its own DLLs.
- **The interface ships in fourteen catalogues and every tier of the brief is complete**:
  Tier 1 (`en`, `it`, `de-DE`, `fr-FR`, `es-ES`, `pt-BR`, `ru-RU`), the Latin American
  `es-419` layer on top of Castilian, the Tier 2 CJK/Thai batch (`ja-JP`, `ko-KR`, `th-TH`,
  `zh-CN`) and the Tier 3 pair (`pl-PL`, `tr-TR`), all at 100% coverage. `--i18n-status` prints
  the exact coverage on every run and the release notes repeat it. Every catalogue is checked
  for key parity, placeholders and required plural forms; a native-speaker wording pass is
  still welcome as issues. Answer language can be set independently, and does not need a
  translated interface.
- **A small local model answers a Tier 2 or Tier 3 language less reliably than a cloud model.**
  The bundled `llama-server` engine runs a 9B model on your own hardware; for Japanese, Korean,
  Thai, Chinese, Polish and Turkish its advice is usable but drifts more than a large hosted
  model's. The Language screen says so as soon as you pair that engine with one of those answer
  languages, and the fix is either a bigger model or an answer language you can check. No parity
  is promised, for the interface or for the advice.
- **Documentation is English (authoritative) and Italian only.** The other locales ship the
  translated interface and link to the English pages; generated pages stay English.

## Fair play

- **No anti-cheat compatibility claim** is made, here or anywhere else. Read
  [Fair play](fair-play.md); the rules of the game and of any tournament come first, and the
  residual risk is yours.
