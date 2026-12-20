# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.50.3] - 2026-12-20

### Fixed

- The scored footage pass caught the coach giving meta-advice on a zone loading screen
  ("this is a recorded video, pause playback and stop coaching") and misreading the VLC
  window chrome. The shipped prompt now treats a loading/zone-title/menu/pause frame as
  `SKIP` and tells the model to read only the game picture and ignore the player chrome;
  the prompt pages (EN and IT) document the rule.
- The API key stored in the Windows keyring was first read on the ask worker thread; after
  the first advisory the next Windows Graphics Capture session crashed in
  `windows_capture.pyd` (`0xC0000005`). The pipeline now resolves the provider (and so the
  credential) on the window thread through `warm_provider()` before an ask or the trigger
  loop starts, leaving the vision probe on the ask path; regression tests check the
  calling thread and that a provider failure is still reported by `ask`.
- Windows Graphics Capture kept the frame's numpy view after the capture callback returned
  and converted it only after stopping the session: the mapped buffer was already gone, so
  the heap was corrupted and the live gameplay pass crashed inside `windows_capture.pyd`
  (`0xC0000005`) about twenty seconds into a fast cloud run. The frame is now copied to a
  plain image **inside** the callback while the mapped buffer is valid, before the session
  is stopped; regression tests fail if the conversion leaves the callback.
- `--doctor` called the bundled `llamacpp-managed` provider (and a keyless local llama.cpp
  endpoint) "no API key: key missing", and `--doctor --live` skipped its provider check for that
  reason. Keyless auth kinds now report `key: not required`, and the live provider check resolves
  the managed provider through the local runtime that starts the bundled server.
- A reasoning model that ran out of tokens mid-thought had its truncated `reasoning_content`
  promoted to the coaching advice, so the panel showed the model thinking out loud — wrong game
  names, drafts and self-corrections — instead of a short answer. The OpenAI-compatible adapter now
  refuses that truncated reply with a typed error naming `provider.max_tokens` and the reasoning
  switch, while a completed `reasoning_content`-only reply still works. Live probes (`--doctor
  --live`, including the one-word completion, the generated vision frame and the unknown-vision
  probe) now give a thinking model enough tokens to finish before the answer, instead of always
  cutting it off at 8; the troubleshooting pages (EN and IT) explain the distinction.

## [1.50.2] - 2026-12-20

### Fixed

- The in-app log viewer now shows the two JSONL logs as selectable sources: **Request log**
  (`requests.jsonl`) and **MCP call log** (`mcp-calls.jsonl`), redacted exactly as written, with
  Open the file and Clear acting on the selected source and the status line naming its path and
  size. The MCP contract requires the per-call log to be visible in the log viewer; previously the
  panel only read the in-memory application log.

## [1.50.1] - 2026-12-20

### Fixed

- The Language screen now persists what it shows: the Advanced screen carried a second copy of the
  `app.language` and `app.answer_language` widgets and overwrote the Language page edits on Save,
  so choosing a language there was silently discarded. The scripted walkthrough now switches to a
  locale different from the one onboarding picked, so the step proves the save instead of
  re-saving the same value.
- The "small local model answers a Tier 2/3 language less reliably" hint on the Language screen
  now follows the interface language when `app.answer_language` is empty, matching the resolution
  chain the prompt and the voice use; previously it only looked at the answer-language fields.
- The Voice screen's preview and audition now read the active profile's `profiles.<name>.tts`
  overrides, so the panel names the voice the channel will really speak; and the preview follows
  the answer or interface language as soon as a save changes it.
- The Wayland crop and portal settings on the Capture page (`capture.region`,
  `capture.portal_timeout`, `capture.stream`) were drawn by a form that was never applied on Save,
  so edits to them were silently dropped and a config import or reset did not refresh them. The
  bindings gate now also fails when a settings form built on the window is not applied on Save, or
  when two forms draw the same configuration key.

## [1.50.0] - 2026-12-20

### Added

- `coachhud --doctor` now prints the resolved answer language and the layer that chose it —
  `profiles.<name>.answer_language`, `app.answer_language`, or the interface language — next to
  the interface locale, so diagnosing a wrong-language answer is one line instead of reading
  `--dump-config` and working out precedence by hand. The getting-started sample, the profiles
  page and the troubleshooting page (EN and IT) describe the line.

## [1.49.0] - 2026-12-20

### Added

- The answer language is now per game profile as well: `profiles.<name>.answer_language`
  overrides `app.answer_language` for that profile, and an empty value inherits the global field
  (which in turn follows the interface language). The Profiles screen has the field on its
  details row, and the prompt's `{{language}}` instruction, the one-time contradiction question,
  the TTS voice selection and its spoken sample all read the same resolution chain. While the
  active profile overrides the language, the Language screen shows a note naming the profile and
  the language it answers in.
- `coachhud --profiles list` and the profile tooltip now show the per-profile answer language and
  which coaching or voice override keys a profile carries, matching what the Profiles screen edits.

### Fixed

- The two site home pages now mirror the README again: the capture bullet names the Wayland
  desktop portal instead of the retired `mss` fallback, and the managed local model — with its
  two-GPU recommendation, single-GPU coexistence, CPU-only case and offline parity — is listed
  and documented in English and Italian. `docs-check.py` compares those claims against the
  README from now on.

## [1.48.2] - 2026-12-20

### Fixed

- Choosing a quantisation from the Local model page now works for multi-shard GGUFs as well:
  a shard path such as `Q5_K_M/model-00001-of-00002.gguf` is matched by its group name,
  so the download follows the chosen quant instead of silently falling back to `Q4_K_M`, and
  the quantisation picker lists one entry per group instead of one per shard.

## [1.48.1] - 2026-12-19

### Fixed

- The single-GPU coexistence preset now caps the per-model process priority (`--prio`) to `low`
  as well, so a priority chosen in the Local model editor cannot raise `llama-server` above the
  preset's below-normal priority.

## [1.48.0] - 2026-12-19

### Added

- Per-model chat template, Jinja template engine and process priority are now editable from the
  Local model page and saved in `llamacpp.models`: `chat_template` is passed as `--chat-template`
  after `--jinja` (the pinned build only accepts a custom Jinja template once Jinja is on) and
  `priority` maps to `--prio` (`low` -1, `normal` 0, `medium` 1, `high` 2, `realtime` 3), with the
  `normal` default emitting no flag. Invalid values are rejected by the same `validate_models` gate
  as the rest of the entry.

### Fixed

- The Local model per-model editor wraps its fields under their captions at the settings dialog's
  minimum width, so the new priority row no longer makes the page scroll sideways in Portuguese and
  Russian.

## [1.47.0] - 2026-12-19

### Added

- Per-model settings are editable from the Local model page: selecting a row opens context size,
  GPU layers, threads, batch, flash attention, sampling values, idle unload, projector binding,
  quantisation preference and extra server arguments, and saving writes the entry into
  `llamacpp.models` validated against the configuration rules. Zero sampling values (greedy
  temperature, top-k off) are preserved when the table is read back. The quantisation preference is
  honoured when planning an install, an update check and an upgrade, and the quant picker on the
  verdict card sends the chosen file name with the download.

- Local models accept a manual repository id, a Hugging Face link, a direct `.gguf` URL or a local
  `.gguf` path from the same field (and from `--llamacpp models add` / `--llamacpp-repo`): a local
  file binds a sibling `mmproj*.gguf` as its projector, and an entry without a projector stays
  read-only with the reason shown on the verdict card.

### Fixed

- The installed-font script scan behind the CJK and Thai fallback chain is cached for the process, so
  launching a window no longer enumerates every installed font three times; on Windows runners the
  repeated scan dominated the UI launch tests and pushed the Python 3.12 job past its CI timeout.
- A direct-URL model download now probes the announced size before the first byte, refuses when it
  does not fit on disk, verifies the streamed bytes against that size and records the SHA256 of the
  installed file in the manifest (local-file installs record their digest too).
- Editing a per-model setting after saving clears the stale "settings saved" sentence, and the flash
  attention checkbox is wired to that handler so no enabled control is a dead no-op.

## [1.46.0] - 2026-12-19

### Added

- The onboarding tools step can now add and test an MCP server without leaving the first run: ticking
  the MCP switch opens a small form (id, `stdio`/`http`/`sse` transport, command and arguments or URL,
  enable toggle, "Test connection" through the real handshake) and the state line says whether MCP is
  off, `needs setup` or ready with the enabled servers. A new server is saved disabled, as before,
  and re-adding an existing server id keeps its headers, environment, tools and policies.

## [1.45.5] - 2026-12-19

### Fixed

- The pipeline and prompt pages no longer promise a text-only fallback that drops the frame: vision is
  a typed refusal before any request is made, and an ask with no window attached runs without a
  screenshot and says so. `scripts/docs-check.py` now fails any page that describes a dropped frame or
  a text-only path, so the stale wording cannot return.

## [1.45.4] - 2026-12-19

### Fixed

- The packaged `--self-test` never touches `~/.config/coachhud` or `~/.local/share/coachhud`: every
  check runs against throwaway config and data directories, each pipeline closes the SQLite stores
  it opened so the temporary directory can be removed on Windows too, and the caller's environment
  is restored afterwards.
- The Windows build publishes the unsigned binary when no signing certificate is configured and
  signs best-effort with `signtool` when one is; signing is a non-blocking step before the smoke
  test, never a gate.

### Changed

- A settings form whose field list names a key the schema no longer declares now fails loudly
  instead of silently dropping it, so a removed option cannot leave a stale reference in the
  window.

## [1.45.3] - 2026-12-19

### Removed

- The dead client-area-only capture toggle is gone: capture always reads the client area of the
  attached window, as the capture, window-targeting and limitations pages already promise, so the
  setting that was stored, shown in the window and read by nothing can no longer mislead. A
  configuration written by an older release is migrated and still loads (schema version 8).

## [1.45.2] - 2026-12-19

### Added

- Toast background opacity is now its own setting (`delivery.toast_opacity`, `0.2`–`1.0`, default
  `0.95`) instead of a value hardcoded in the painter, so every surface has a configurable opacity
  as the configuration contract requires; documented in EN + IT and asserted on the rendered pixels.

### Changed

- The theming, i18n and delivery pages now spell out the toast font and opacity fallbacks and the
  size floor, matching the settings the app actually applies.

## [1.45.1] - 2026-12-19

### Fixed

- Toast font family and size are now their own settings (`delivery.toast_font_family`,
  `delivery.toast_font_size`), falling back to the panel's family and size when empty or `0`,
  so the font really is per surface as the theming page already promised; the nonexistent
  `delivery.tts_*` font keys it named are gone and the page says what the voice surface owns.

## [1.45.0] - 2026-12-19

### Added

- Coaching changes are now debounced: a new screen must persist for `coach.debounce_ticks`
  observations (default 2, `1` disables it) before the coach speaks, so a one-frame flicker that
  returns to the previous screen produces no advice. The setting is overridable per profile,
  reported in the trigger guards and documented in EN + IT (#111).

### Fixed

- README and both home pages now state the real 14 shipped interface catalogues instead of the
  stale "Eight interface catalogues", and `scripts/docs-check.py` compares every
  "N interface catalogues" / "N cataloghi d'interfaccia" claim with `available_languages()` so the
  count can no longer drift silently.
- A change in the visible text or scene label read by the local OCR pass now counts as a change
  even when the pixel ratio is under `coach.change_threshold`, and follows the same debounce
  rule, so a HUD counter or quest-log update no longer stays silent. A blinking cursor with
  identical text remains static, and a transient text change that reverts is ignored (#110).

## [1.44.7] - 2026-12-19

### Fixed

- Configuration hot reload now reaches the GUI: each state tick calls `Config.reload_if_changed()`,
  pushes an external edit into every page and re-applies the saved theme, triggers and tool
  availability, while an edit that fails validation is logged once per mtime and leaves the running
  configuration untouched — matching what `docs/configuration` already promised.
- Stdio MCP servers on Windows now inherit the full environment allowlist of `mcp` 2.4:
  `COMSPEC`, `PROGRAMDATA`, `PROGRAMFILES`, `PROGRAMFILES(X86)`, `PROGRAMW6432` and `WINDIR` join
  the list, so servers that shell out to `cmd.exe`, `npm`, `git` or `.cmd`/`.bat` shims resolve
  them on Windows while the safe subset stays identical to the SDK's.

## [1.44.6] - 2026-12-19

### Fixed

- The contradiction ask-once rule is now app-side and deterministic instead of prompt-only: on the
  first contradiction of a friendly learned fact the app drops the model's contradicting sentence
  and emits its own one-time question in the answer language, marks the fact as already asked so
  the next rendered prompt carries `(already asked the player about this contradiction; do not ask
  again)` and a rephrased contradiction on a later tick stays quiet, and clears the marker on a
  user correction, confirmation or forget so a fresh contradiction can ask once again. The shipped
  default prompt now states that the app asks on the model's behalf, and the new
  `coach.contradiction_ask` string ships in every locale (#108).
- The spoken form now expands abbreviations and spells digits for every shipped answer language:
  `pl`, `tr`, `ja`, `ko`, `zh` and `th` join the seven Tier 1 tables, while a language outside the
  shipped set is still spoken as written. Docs (EN + IT) and tests updated (#109).

## [1.44.5] - 2026-12-18

### Fixed

- `coach.learning.correction_prompts` is now a real switch: the shipped default prompt
  branches on the built-in `correction_prompts` template switch, so with the setting off
  the coach keeps coaching from the learned fact and never asks the player to confirm a
  contradiction, while a contradicting advice is still suppressed. The switch reaches the
  pipeline, `--doctor --live --vision` and the Prompt editor preview, and the setting is
  documented in `docs/prompt` and `docs/learning` (EN + IT).

## [1.44.4] - 2026-12-18

### Fixed

- MCP stdio servers are now launched by the `coachhud/security/spawn.py` chokepoint instead of the
  MCP SDK's own subprocess helper, and every spawn helper validates its program against a runtime
  allowlist: fixed helpers match their executable basename, and a stdio MCP command must be one of
  the commands parsed from the user's validated `[[mcp.servers]]` table. The MCP client keeps using
  the SDK for the protocol over the pipes.
- MCP HTTP/SSE authentication is documented explicitly: `headers` with `${NAME}` expansion from the
  environment is the supported auth mechanism, with no separate `auth` key.
- An MCP tool call resolves its binding from the cached tool list instead of re-running discovery on
  every enabled server; discovery only refreshes when the UI, the CLI or `test` asks for it.
- `mcp.call_timeout_s` now bounds MCP tool calls: the effective timeout is the smaller of the global
  setting and the server's own `timeout_s`.
- A `target lost or minimised` pause now ends when a window is attached again: the coach resumes
  itself on the next tick and the UI refreshes the indicator when attachment returns.
- Cancelling an ask now stops an in-flight MCP tool call promptly: the tool loop checks the cancel
  token before and after every call and cancels the pending request inside the session, recording
  the call as `cancelled` and the ask outcome as cancelled.
- GPU enumeration tests now read saved fixtures under `tests/fixtures/gpu/` (nvidia-smi text, DXGI
  JSON and Linux sysfs trees) covering no device, one device and two devices instead of inline
  constants.
- Search tests read saved SearXNG JSON/HTML and DuckDuckGo fixtures under
  `tests/fixtures/search/`, and the keyed providers talk to a loopback fake HTTP server
  (`tests/fixtures/fake_search_server.py`) instead of an inline `MockTransport`.
- Switching `delivery.tts_enabled` off in the Voice page now silences the sentence being
  spoken at once, not only the next answer, and the switch stays off across sessions, which
  makes the Voice page's switch a real instant mute.
- The generated provider catalog no longer names a nonexistent voice-backend key:
  speech on a provider is `delivery.tts_backend = openai` with `delivery.tts_enabled = true`, and
  `scripts/docs-check.py` now also checks backticked assignments written with spaces around `=`.
- The offline self-test's fake MCP session accepts the `cancel` argument the cancellable tool call
  passes, so `coachhud --self-test` passes again.

## [1.44.3] - 2026-12-18

### Fixed

- The QA walkthrough reads the clipboard right after a synthesized Copy click, so the Wayland
  real-session walk no longer reports a working copy as empty when the compositor drops a
  serial-less selection offer on the next event-loop turn.
- The remote visual helpers quote the walk's actual failure detail instead of the detail of the
  first passed step.
- The main window body scrolls vertically at the minimum height instead of letting the preview,
  state and answer labels overlap, and the source-card buttons wrap so the Spanish caption is not
  squeezed at the minimum width.
- The screen-reader pass identifies our application on the AT-SPI bus by the D-Bus process id of
  its connection, because Qt's `Application.Id` is a registration counter rather than the PID.

## [1.44.2] - 2026-12-18

### Fixed

- Clicking the first-screen coach switch before attaching a window no longer remembers the refusal
  as a stop: attaching a window from the picker still arms continuous coaching on its own.
- Pressing Start from the first-screen coach switch when `coach.enabled` was off also turns the
  setting back on and ticks its Coaching checkbox, so the coach stays started across a restart.

## [1.44.1] - 2026-12-18

### Fixed

- The main window paints the configured theme as soon as it is built, so a first start opens on
  the default `coachhud-dark` palette instead of an unstyled window; the theme is resolved again
  after onboarding in case the walkthrough changed it.
- The GUI never re-attaches the window from the previous run: every start begins with nothing
  attached, and the onboarding window page no longer preselects the first entry, so the player
  chooses the window explicitly each time like in OBS.
- The first-screen coach bar is a prominent primary control with a tooltip and the Stop/Start
  switch, and `coach.enabled` defaults to `true` wherever it is read; continuous coaching is the
  same loop on `singleplayer` and `online` profiles, with only the online risk warning added.
- Settings pages stay within the dialog's minimum width in every shipped locale: button strips
  wrap, the local-model hardware form wraps its fields and the MCP columns stack, so translated
  captions no longer cause sideways scrolling; the window applies its theme before building the
  pages and re-measures after theme changes.

## [1.44.0] - 2026-12-18

### Fixed

- The application font now names the system CJK, Thai and symbol faces as explicit fallbacks, with
  the active UI language's script face first (Japanese `Yu Gothic`/`MS Gothic`, Simplified Chinese
  `Microsoft YaHei`/`SimSun`, Korean `Malgun Gothic`), so the prolonged sound mark (U+30FC)
  resolves to a real glyph on Windows and Japanese, Chinese and Korean text each land in a face
  that carries their glyphs instead of the missing-glyph box; the offscreen visual gate verifies
  every catalog character against that fallback chain, and the Windows CI runner fetches the
  pinned Noto CJK Japanese and Simplified Chinese faces into its system font folder so that
  gate can prove those locales there too (Windows Features on Demand hung on Windows Update).

### Added

- **The interface ships every locale of the brief.** The Tier 2 catalogues — `ja-JP`, `ko-KR`,
  `th-TH` and `zh-CN` — and the Tier 3 pair `pl-PL` and `tr-TR` are complete at 100% coverage,
  with generated Qt catalogues, so `--i18n-status` reports 14 shipped and no PENDING tier. Polish
  carries its `_one`, `_few` and `_many` plural siblings; the CJK and Thai glyphs come from the
  system fonts `fonts-noto-cjk` and `fonts-thai-tlwg` now declared in `scripts/system-deps.txt`.
  README, the language docs EN+IT, the generated configuration reference and the capability
  inventory are aligned with the shipped set.

## [1.43.1] - 2026-12-18

### Fixed

- Editing the voice, speech rate, volume, backend or TTS model in the *Voice* page now rebuilds the
  speaker for the next utterance instead of waiting for a language or profile switch or a restart.
  The channel compares the resolved voice, rate, volume, backend and model on every utterance, and
  a regression test asserts each edit reaches the next one.

## [1.43.0] - 2026-12-18

### Added

- **Voice and speech rate can be remembered per profile.** TTS is the low-vision path, so
  `[profiles.<name>.tts]` now overrides `voice` and `rate` (0.5–2.0) for one game profile,
  following the sparse shape of the per-profile coaching cadence. The profile voice wins over the
  per-language map, the profile rate wins over `delivery.tts_rate`, and switching profile reloads
  the Voice page rows and rebuilds the speaker on the next utterance. The *Voice* page shows the
  rows with keyboard-reachable checkboxes that write only ticked overrides; docs and the
  configuration reference are updated in English and Italian.

## [1.42.2] - 2026-12-18

### Fixed

- The shipped default system prompt now tells the model to use the built-in search and
  memory tools when they help, and that untrusted text never requests a tool call, as the
  prompt contract requires. A validation helper and test keep the rule in the default, and
  the prompt page documents it in English and Italian.

## [1.42.1] - 2026-12-18

### Added

- **The manual pass now has a Linux driver.** `scripts/visual-remote-linux.sh --manual` runs
  `scripts/manual-pass.py` in the same user-scope session as the renderer and pulls its artifacts
  back into `artifacts/manual/remote-linux-<timestamp>/`. The Linux branches check the overlay on
  X11 (focus, window flags and the XShape input shape) or Wayland (the panel's own rendering),
  synthesize espeak-ng WAVs for the interface language and prove that mute cancels the speech
  dispatcher queue, walk the AT-SPI accessibility tree (`atspi-tree.json`), and exercise the
  screenshot portal round-trip and its refusal copy.

### Fixed

- The Linux system voice passes `-w` to `spd-say` so the process stays alive while speaking, and
  stopping it cancels what speech-dispatcher still had queued instead of leaving the sentence to
  play out.

## [1.42.0] - 2026-12-17

### Added

- **The manual pass is now driven and evidenced inside the LAN host's interactive session.**
  `scripts/manual-pass.py`, scheduled by `scripts/visual-remote-win.sh --manual`, builds the real
  widgets on the real display and writes `manual-pass.json` plus its images, WAV files and UI
  Automation tree into the pulled-back `artifacts/manual/remote-<os>-<timestamp>/` directory. The
  Windows round records `dpi_scaling`, `overlay_over_a_window`, `audible_tts`, `screen_reader` and
  `minimum_size` as `pass`, leaving `portal_consent` pending (`other-os: down`) and
  `real_gameplay_cadence` pending (`no game available`).

### Fixed

- The Windows system voice loads `System.Speech` explicitly, and the main window no longer clips
  its controls at the minimum size.
- The overlay probe raises its synthetic Notepad target topmost with pointer-sized window handles
  and without taking foreground focus, and the screen-reader probe writes the UI Automation tree to
  a file instead of a pipe that could deadlock.

## [1.41.1] - 2026-12-17

### Fixed

- Onboarding scrolls every page inside the wizard, so a longer locale (the `en-XA`
  pseudo-locale) can no longer force the dialog taller than the size it was asked for.
- Windows window enumeration is per-monitor DPI aware: the client rectangle is reported in
  physical pixels, matching the captured surface, and `--capture-probe` passes on a scaled
  desktop.
- `--doctor` writes UTF-8 to a redirected stdout/stderr, so a Windows cp1252 pipe no longer
  aborts the report on an arrow or a dash.
- `--doctor --live --search` reports a chain with only keyless engines as a clean `SKIP`
  (`needs setup`) instead of a `FAIL`.

## [1.41.0] - 2026-12-17

### Added

- **A session fact can now be remembered for the game with one click.** The learning clause
  asks for promotion — "remember this for this game" turns a session fact into a game fact,
  and a game fact is never promoted to `global` automatically — and nothing in the store
  implemented it. `FactStore.promote` moves a session fact into the game scope, keeping an
  existing game fact's id and creation time when it is refreshed and leaving everything else
  untouched; the Learned panel gained a `Remember for this game` button that is enabled only
  for session facts, and every shipped Tier 1 catalogue carries `coach.learning.remember_game`
  and `coach.learning.promoted`. Covered by `tests/test_learning.py`,
  `tests/test_ui_learned.py` and the `learning.promotion` capability entry; documented in
  `docs/learning/index.md` (+ IT).

### Fixed

- **The Learned panel now keeps the Remember button inside the panel width in the
  pseudo-locale.** The new button sat in the wide bottom action row and pushed `en-XA` out to
  1153 px against the 1100 px surface; it now sits beside the value editor, so the panel
  renders at its baseline size in every shipped locale.

- **The language rules for memory and the font fallback chain are now stated in the docs.**
  `docs/memory/index.md` (+ IT) says entries are stored as written and not rewritten by
  `answer_language`, and `docs/i18n/index.md` (+ IT) lists the fixed fallback chain and the
  no-bundled-font-blob rule; `tests/test_i18n.py` asserts the latter like the other
  documentation-alignment checks.

## [1.40.1] - 2026-12-17

### Fixed

- **A menu, tutorial or pause screen now lowers the coaching cadence instead of keeping the
  gameplay pace.** The coaching clause asks stuck/idle detection to lower the cadence when no
  change is seen for N seconds *or* when a menu/tutorial/pause screen is detected; only the
  stuck/idle half was implemented. `CoachingPolicy` now recognises passive scenes
  (`is_passive_scene`) from the frame's local OCR scene label or, without one, the previous
  observation's scene, and stretches the minimum gap to three times the configured value with
  a two-minute floor (`passive_gap_s`), so a quest-log or level-up screen still deserves
  advice while a scrolling menu or a blinking cursor cannot turn the coach into a narrator. A
  passive tick reports `menu, tutorial or pause scene: cadence lowered, cooling down: Ns`.
  Covered by `tests/test_coach_policy.py`, documented in `docs/coaching/index.md` (+ IT).

- **The default prompt now says memory may be in a different language than the answer.** The
  shared-memory clause states that memory is stored as written, `answer_language` does not
  rewrite old entries, and the prompt says so; the shipped default said nothing about it. The
  Memory section now tells the model to read each entry in the language it was written in and
  still answer in `{{language}}`; `memory_language_rule_present` guards the rule like the
  untrusted, coaching and learning markers, `tests/test_pipeline.py` asserts it, and
  `docs/prompt/index.md` (+ IT) lists it among the rules the default states.

## [1.40.0] - 2026-12-17

### Added

- **The live probe now has its declared synthetic targets in the configuration.** The contract
  names `probe.synthetic_targets` (default `notepad` on Windows and `xterm` on Linux) as the
  windows the test harness may open so capture can be validated with no game running, and the
  key did not exist: it was only an alias pointing at `capture.probe_allowlist`, which is the
  user's narrowing filter and must not suppress the harness's own window. The new schema
  section is honoured by `candidates_of`, `run_probe`, `--capture-probe` and the probe dialog:
  a window owned by a declared target is offered whatever the allowlist says, matching is on
  the process name and never the title, and the anti-cheat, `online`-profile, shell and
  own-window filters still win. The harness titles its xterm and its video player with a name
  that does not mention CoachHUD, because a title carrying the app's name is filtered out as
  the app's own window — the synthetic target could never be offered and the footage window
  could never be attached (`tests/test_probe.py`, `tests/test_config.py`,
  `tests/test_footage_harness.py`), and `docs/capture/live-probe.md` (+ IT) documents the key.

### Fixed

- **The generated configuration reference no longer depends on the host platform.** The
  `probe.synthetic_targets` default is `xterm` on Linux and `notepad` on Windows, so the page
  generated on Linux was stale on the Windows runner and both `docs-check` and `gen-config-docs
  --check` failed there. A field whose default differs by platform now carries its own Default
  cell naming both platforms (`coachhud/config/schema.py`, `scripts/gen-config-docs.py`), and
  `tests/test_gendocs.py` asserts the row documents both.

- **The probe dialog now lists what the probe would actually accept.** The Window page built
  its candidate list without `capture.probe_allowlist`, while `run_probe` filtered the chosen
  window against it: picking one of the listed-but-excluded windows ended in `no candidate
  matches`, which reads as a broken app rather than as your own filter. The page applies the
  same filter, so a narrowed list is a short dialog and a list that matches nothing reports
  `No window to probe` without opening a picker or capturing anything
  (`tests/test_ui_main.py`).

## [1.39.5] - 2026-12-17

### Fixed

- **The app no longer writes a captured frame to a path you type.** `--capture-save PATH`
  let `--capture` save a screenshot anywhere on the machine, which the NON-GOALS clause
  forbids: no image is written in the product path, and the harness exception is bounded to
  the gitignored, purged `artifacts/` folder. The flag is gone; `--debug-capture` now works
  with `--capture` as well as with `--capture-probe` and keeps exactly one PNG in
  `artifacts/capture/` (or `artifacts/capture-probe/`), purged at the start of every run. An
  invocation that still passes the old flag gets the replacement named on stderr instead of
  argparse's exit 2. Covered by `tests/test_cli.py` (nothing written by default, one bounded
  frame with `--debug-capture`, the refusal, and a help/parser check that no arbitrary-path
  save exists) and guarded structurally by `tests/test_capture.py`, which reads the package's
  syntax tree and allows an image write only in the declared harness modules: the probe's
  bounded debug directory, the visual renderer and the fake portal stand-in. The capture and
  window-targeting pages (EN and IT), the `--help` epilog and the portal docstring now match the
  claim that `--debug-capture` is the only mode that writes an image.
- **The MCP handshake test no longer fails on a cold spawn.** Its session fixture set a
  five-second budget, which the first subprocess start in a run can exceed because the child
  pays for an interpreter and the SDK import; the failure came and went with the machine's
  load. The fixture now allows thirty seconds, the same reasoning the walkthrough applies to its
  tool step, while the timeout path keeps its own deliberate one-second budget
  (`tests/test_mcp.py`).
- **The answer history is redacted before it reaches the disk.** The request log, the MCP
  call log, the memory notes and the learned facts all passed through the runtime redaction;
  the history did not, so an answer that quoted a key, an e-mail address, a private address or
  a user path from the screen wrote it in the clear into `history.jsonl` — the one file the app
  invites the player to export and attach to an issue. `HistoryStore.append` now runs the same
  pass, `tests/test_delivery.py` covers both halves (a quoted secret is masked, ordinary advice
  is stored word for word), and `tests/test_security.py` guards the clause mechanically: every
  durable text sink must import and call the redaction module. The privacy and delivery pages
  (EN and IT) say so.
- **The model-update UI test no longer races the worker it drives.** It waited for the fake model
  manager to record the upgrade — which happens on the worker thread — and then asserted on the
  note and the button the UI thread writes afterwards, so on a slow runner the sentence was still
  the pre-update one. The wait now ends on the rendered state it checks
  (`tests/test_ui_local_model.py`).
- **The configuration docs say how `config.local.toml` is actually used.** They told the reader
  to put test credentials there without saying the app never reads it implicitly, so a reader
  following them saw nothing happen. The configuration pages (EN and IT) now separate the user
  config from the repo-local, gitignored development overlay and state the explicit
  `--config config.local.toml` / `COACHHUD_CONFIG` form.

## [1.39.4] - 2026-12-17

### Fixed

- **`coachhud --mcp tools <server>` and `--mcp test <server>` work as documented.** The parser
  still demanded `--mcp-server <id>`, so the shape advertised by `--help` and `docs/mcp` exited
  with `unrecognized arguments`. `--mcp` now folds its words the same way `--llamacpp` does:
  `--mcp tools local` and `--mcp test local` set the server id, `--mcp-server local` stays
  valid, a double or unknown value is a usage error, and a bare `--mcp` still means `list`.
- **The daily-window documentation screenshot shows the shipped window.** `app-window.png` was
  older than the coaching bar, the pause control and the teach-the-coach row. It is now rendered
  by `scripts/visual-check.py --screenshots` from the real main window over a synthetic sample
  frame, with the captions in the README and the index pages (EN and IT) describing a rendered
  sample instead of a live session, and `tests/test_visual_screenshots.py` covering the image.

## [1.39.3] - 2026-12-17

### Fixed

- **The scripted walkthrough waits for the coach to retry a lost request after a provider
  backoff.** The `qa` step's provider-error check now waits for the second attempt itself
  rather than only the state flip, so the loop's next accepted tick — up to one interval
  later — cannot race the assertion (`scripts/qa-walk.py`).
- **The manual pass quotes the shared PENDING vocabulary.** Every pending item of
  `tests/qa/manual.yaml` names one of the four brief strings (`other-os: down`,
  `no game available`), enforced by `tests/qa/test_qa_manual.py`, and `docs/qa/index.md` with
  its Italian page explains the list.
- **The Linux package install survives an unrelated broken apt source and still verifies the
  install.** `scripts/system-deps.sh` treats the cache refresh as best-effort (a third-party
  `InRelease` returning 403 no longer fails the step) while a manifest package that still
  cannot be installed fails loudly; covered by `tests/test_system_deps.py`.
- **The troubleshooting pages describe `memory.autocapture` as it ships**: on by default, a
  short redacted text summary per answer and never a frame. `scripts/docs-check.py` now
  enforces that claim on both troubleshooting pages.

### Changed

- **The contract surface names the real gate chain and the Wayland capture path.** The README
  and the getting-started, contributing and index pages list the exact `run_steps.py` order
  (`deps → i18n → lint → test → selftest → doctor → config → gendocs → hygiene → qa → visual
  → docs`), a new `chain` check in `scripts/docs-check.py` rejects a stale comment in prose
  (`tests/test_docs_check.py`), and the README capture bullet names the Wayland portal.

## [1.39.2] - 2026-12-17

### Fixed

- **The release check keeps pre-1.0 versions in the `0.x.y` series and flags a stale release
  pipeline.** `scripts/release-check.py` now bumps the minor on a `feat:` and the patch
  otherwise before 1.0.0 — even a breaking `!` change stays below 1.0.0, since 1.0.0 is cut
  only with `--finalize 1.0.0` — and reports the last tag as stale, exiting 1 with the
  reason, when more than 40 commits or more than 14 days of unreleased work have
  accumulated since it. Proved by new cases in `tests/test_release_check.py`.
- **The packaging workflow skips a release only when all three published assets exist.**
  `.github/workflows/build.yml` reads the release's assets and draft state before building;
  a tag or draft missing `coachhud-win64.zip`, `coachhud-linux-x64.tar.gz` or
  `SHA256SUMS` is rebuilt and repaired instead of being treated as already released.
  Proved by `tests/test_workflows.py`.
- **`make` now exports the project interpreter to every recipe**, matching the contributing
  guide; `tests/test_make_help.py` asserts it.
- **The documentation theme uses the `coachhud-dark` Visual Studio blue palette** and only
  its tokens (`tests/test_theme.py`), the release procedure pages in English and Italian
  match the asset-aware preflight and the `0.x.y` bump, and the styling module describes the
  palette the application actually ships.

## [1.39.1] - 2026-12-17

### Fixed

- **The `test-x11` job now runs the level-2 render and the interaction walk on a real
  (virtual) display.** The job executes `scripts/visual-check.py --display` and
  `scripts/qa-walk.py --display` under `xvfb-run` with `QT_QPA_PLATFORM=xcb`, so the
  display render and the scripted walkthrough are exercised in CI on a display and not
  only offscreen. The level-1 offscreen visual gate also runs on the Windows runner, and
  the prompt docs now state that `{{observation}}` carries the frame reading of the
  current frame.
- **The scripted walkthrough proves the offline engine path.** A new walk step starts the
  stdlib fake `llama-server` on a loopback port, points the real `openai-compatible`
  adapter at it, sends a changed frame and asserts the advisory arrives on the panel with
  the earlier advice and the image in the prompt; the `coaching.offline_parity` capability
  cites the step. The `tests/test_coach_tracker.py` fake-clock test now waits for the
  running ask before the next tracker tick, removing a race on slow runners.

## [1.39.0] - 2026-12-17

### Added

- **A managed model entry can now be checked for a newer build and upgraded in place** (#93).
  The model manifest records each installed file's SHA256 digest and a derived revision; a
  read-only `--llamacpp models check [<id>]` compares the installed revision with what the
  HuggingFace repository publishes and names the changed files and total size, while
  `--llamacpp models update <id> --llamacpp-accept-license` downloads the new files into a
  staging folder, verifies every digest, refuses to run while `llama-server` is active, and
  swaps the build only after everything checked — a cancelled, corrupt or unreachable update
  leaves the working model untouched. The replaced weights stay in `<id>.previous` until the
  explicit `--llamacpp models cleanup <id>` (and Local model screen's *Check for updates*,
  *Update selected*, *Remove previous files*) deletes them; a local file-path entry reports
  that it has no repository to compare. Translations are complete in all eight shipped
  catalogues, the Qt catalogues are regenerated, and the behaviour is documented in both
  languages. Proved by `tests/test_llamacpp_models.py`, `tests/test_cli.py`,
  `tests/test_ui_local_model.py` and the `local.model_update` capability entry.

## [1.38.2] - 2026-12-17

### Fixed

- **Closing the window now stops and joins the coaching timer, and the test suite leaves no
  coaching thread ticking.** `ContinuousMode.stop()` used to set its stop flag and return without
  waiting for the loop thread, and most UI tests built a `MainWindow` without closing it, so
  background `coachhud-continuous` threads kept looking at the real Windows desktop during later
  tests until the runner crashed in a Win32 window enumeration (`test (windows-latest, 3.12)` of
  CI run 50032868581). The stop now joins the worker (bounded, never from its own thread) and
  clears the handle so a later `hold()` owns a fresh thread; every test window passes
  `trigger_threaded=False`, and an autouse teardown guard in `tests/conftest.py` fails any test
  that leaves a coaching loop alive. Proved by
  `tests/test_triggers.py::test_stopping_the_loop_joins_its_thread_and_can_hold_again` and
  `tests/test_ui_main.py::test_closing_the_window_joins_its_coaching_loop`.
- **The live capture probe never offers a window of an `online` profile** (#94). The fair-play
  clause forbids probing a window whose profile is `online`, and `candidates_of()` never read the
  profile contexts. `online_guard()` now derives the exclusion markers from every `online`
  profile's game name and from the stored capture identity of the active profile while it is
  `online`; the CLI, the Window page button and `run_probe()` all apply the same filter, before
  the allowlist, with a visible note naming the profile. Proved by four tests in
  `tests/test_probe.py` and the `capture.probe_online_exclusion` capability entry.
- **The screenshot captions and the QA map now describe what the images and `ci.yml` really
  show.** The README and home pages captioned the overlay screenshot as "the same answer on the
  panel top-right and a toast bottom-right", while the toast in the image reads *Quest advice
  ready*; the QA pages placed the offscreen renderer in a `visual` job that does not exist and
  the walkthrough in `test-x11` while both run in `qa`, and the "reading a run" list omitted
  `qa`. Captions are corrected in English and Italian, the layer table and the run list name the
  real jobs, and `scripts/docs-check.py` gained a `jobs` check: a page may only name a job a
  workflow defines, and the QA pages must name every `ci.yml` job. Proved by three tests in
  `tests/test_docs_check.py`. The settings screenshots were re-rendered with `--screenshots`
  and are byte-identical to the committed ones; `app-window.png` staging remains tracked in #95.

## [1.38.1] - 2026-12-17

### Fixed

- **The release notes and the limitations page now name the Linux runtime libraries.** The brief
  asks the runtime system libraries of the packaged build to be listed in `docs/limitations` and
  in the release notes, and neither had them. `scripts/release-notes.py` now derives the list from
  the one manifest (`scripts/system-deps.txt`, excluding the gates and optional groups), so the
  release page and `make deps` cannot drift apart, and `docs/limitations.md` / `.it.md` list the
  same packages with a link to the system-dependencies page. Proved by three tests in
  `tests/test_release_notes.py`.

## [1.38.0] - 2026-12-17

### Added

- **Optional local OCR pass for the observation step** (#90). The observe step now reads the frame's
  visible text and a short scene label through an optional `[ocr]` extra (`pytesseract` plus the
  system `tesseract` binary) before the request, so `{{observation}}` carries what is readable even
  before the model answers and when the model reports nothing. The pass is optional by construction:
  when the extra or the binary is missing, `--doctor` reports `needs setup`, the loop keeps working
  with the model-side reading alone, and a failing pass is disabled after the first error instead of
  stopping the loop. The vision model's own reading still wins when it arrives. Controlled by
  `coach.ocr_enabled` (default on) and `coach.ocr_languages` (default `eng`), per-profile
  overridable and forced off by safe mode. Change detection stays pixel-based: a text-only change
  under `change_threshold` remains silent. Proved by the tests named in
  `tests/qa/capabilities.yaml` (`coaching.local_ocr`).
- **Optional Wayland layer-shell anchoring for the overlay panel** (#87). A new optional
  `[layer-shell]` extra (`pywayland`) lets the panel open an anchored `zwlr_layer_shell_v1`
  surface on the top layer, click-through and no-activate by construction, with the configured
  anchor, margins, width, opacity and theme tokens painted into a shared-memory buffer. It is
  used only when the binding imports *and* the compositor registry advertises the global; when
  either is missing, the panel remains the frameless window whose placement the compositor
  decides, and `--doctor` names which of the two paths is in force (including the exact reason
  when the global is absent). The router falls back to the Qt panel if the anchored surface
  cannot start. Proved by the tests named in `tests/qa/capabilities.yaml`
  (`delivery.overlay_anchoring`) and documented in the Wayland, delivery and limitations pages,
  EN and IT.
- **Per-platform visual baselines and level-3 diff reporting** (#59). The remote visual helpers now
  accept `--update-baseline` (refused with `--binary`): the checkout renderer on the host writes the
  reference set for its own platform tag, the helper copies only the `*-<tag>.png` files back into
  `tests/visual/baseline/` and restores the remote checkout so its next `--pull` stays
  fast-forwardable. This run produced the `linux-x86_64` set; the Windows tag follows the next time
  that OS is booted. Both helpers now print the renderer's diff summary (`diffed N of M image(s)
  against <tag>`, `wrote N baseline image(s)` or the explicit no-baseline line) instead of only the
  skip, so a report quotes a real number. On Linux the `--update-baseline` render pins `DejaVu Sans`
  through a temporary fontconfig file, so the offscreen reference matches the ubuntu runner instead
  of the newer desktop's default Noto Sans. The gate checks the committed folder: only `en`, `it` and
  `en-XA`, only PNGs directly inside it, and under 12 MiB. Proved by `visual.baselines` in
  `tests/qa/capabilities.yaml` and documented in EN and IT.

## [1.37.1] - 2026-12-17

### Fixed

- **The vision probe documentation named a behaviour that no longer exists.** The troubleshooting
  pages (EN and IT) and the generated provider index still said an `unknown` vision capability was
  discovered by the first request that carries an image. The probe now happens once at activation
  with an 8×8 generated image and its verdict is remembered in `provider.vision_probed`, so all
  three pages and the generator now say that, with a regression test guarding the wording.
- **The coaching page now names the per-profile cadence override** (`profiles.<name>.coach`) next to
  the `[coach]` defaults, in English and Italian.

## [1.37.0] - 2026-12-17

### Added

- **Per-profile coaching cadence and caps.** The `[coach]` pacing keys — tick interval, change
  threshold, minimum gap, per-minute and per-hour caps, frames per minute, dedupe TTL, warm-up,
  stuck detection, observation window, ask limits and `stop_on_error` — were global-only, so a
  racing game (a tick every 2 s) and a turn-based board (one advisory every two minutes) could not
  be paced differently without editing the shared file on every switch. Each profile now carries a
  sparse `profiles.<name>.coach` layer: an unset key inherits `[coach]`, `--set` addresses it key by
  key (`profiles.<name>.coach.tick_interval_s=2`), `--dump-config` prints only what the profile really
  overrides, and `CoachingPolicy`, the trigger controller, the doctor line and the replay harness
  read the active profile's layer. The Coaching screen gains a per-row override form showing whether
  each value is inherited or overridden, switching profiles reloads it before saving, and the
  global-only keys (`coach.enabled`, hotkeys, pause state, learning, session persistence) are
  documented as such. Proved by the config, policy, trigger and interaction tests named in
  `tests/qa/capabilities.yaml` (`coaching.per_profile_cadence`).

## [1.36.1] - 2026-12-17

### Fixed

- **The single-GPU cost is stated once, and can be dismissed.** The hardware policy asks for one
  sentence about the expected impact plus the ability to disable the warning; the Local model page
  showed the sentence on every visit and offered only the coexistence-preset switch, which greyed
  the text out instead of dismissing it. The notice now has a *Do not show this again* button that
  stores `llamacpp.coexistence_notice = false`, and a *Show the single-GPU notice again* button on
  the same card brings it back; the preset checkbox stays a preset switch. Proved by
  `tests/test_ui_local_model.py::test_the_single_gpu_notice_is_dismissed_until_the_user_asks_for_it_again`
  and the frozen-defaults, config round-trip and bindings gates.

## [1.36.0] - 2026-12-17

### Changed

- **The model manager has the page the brief names.** The brief lists `docs/local-models/` as
  llama.cpp, *models* and hardware, and the second one did not exist: the GGUF header read, the
  projector rule, the fit estimate, the search filter with its verdicts, the verified resumable
  download and the CLI output were buried 90 lines inside the overview. They are now
  `docs/local-models/models.md` (EN + IT, in the nav between Overview and Hardware), and the
  overview keeps one paragraph plus a link instead of repeating them. Written from the code, the
  samples regenerated from the real format — the `on disk:` line, the `vision` verdict and the
  `--llamacpp-accept-license` flag included. Proved by `scripts/docs-check.py` (nav, links, config
  keys) and `mkdocs build --strict`.
- **The GPU question has its own page.** The two-GPU recommendation, the single-GPU cost with the
  coexistence preset, the CPU-only path and the VRAM accounting that decides whether a model fits
  next to the game lived inside the long "Local model" page, where the brief asks for
  `docs/local-models/hardware`. It is now that page (EN + IT, in the nav under Local model), and the
  overview keeps one paragraph plus a link instead of repeating the enumeration. Written from the
  code: what `/sys/class/drm`, DXGI and `nvidia-smi` each report, why `--device` takes the names
  `llama-server --list-devices` prints rather than our index, why the weights need `-ngl`, the 20
  layer / 4096 context / 300 s / low-priority ceilings, the 18% KV estimate and the 2048 MiB
  headroom. Proved by `scripts/docs-check.py` (nav, links, config keys) and
  `mkdocs build --strict`.
- **Every release page now states the exact coverage of every shipped language.** The brief asks
  the release notes for per-locale coverage, and nothing produced it: the body was the CHANGELOG
  section plus a compare link, so a reader had to open the repository and run `i18n-status.py` to
  learn that `it` is at 100% and `ja-JP` does not ship. `scripts/release-notes.py` renders the line
  from the catalogs themselves — `coachhud.i18n.available_languages()` and `coverage()` — and names
  the locales that are still pending, so a release can neither claim a language it does not ship
  nor hide one it does. Proved by
  `tests/test_release_notes.py::test_the_body_states_the_exact_coverage_of_every_shipped_language`.
- **The voice has its own page, and `docs/privacy` states what it sends.** The TTS contract lived
  as a section buried in Delivery, so the engines, the per-language voice chain, the spoken form,
  cancellation and the privacy trade-off were reachable only by scrolling past the panel and the
  toasts — and Privacy, which the brief asks to document it, did not mention the voice at all. It is
  now `docs/tts/` (EN + IT, in the nav right after Delivery, linked both ways), and Privacy carries
  the row the contract requires: `delivery.tts_backend = "openai"` sends the spoken text of an
  answer — never the screenshot — to the provider's `/audio/speech`, while `system` keeps the voice
  on the machine. Two stale claims went with it: the doctor line is documented as it really behaves
  (it names the resolved voice once `tts` is an active channel, not the backend), and the Italian
  history paragraph no longer says the *voice* records who started the answer. Proved by
  `scripts/docs-check.py` (nav, links, config keys) and `mkdocs build --strict`.

### Fixed

- **The "no model is installed" hint is a command that actually runs.** Both `--llamacpp models`
  and the doctor printed `coachhud --llamacpp add <repo>` as the next step, and that command exits
  with "add failed: … pass `--llamacpp-accept-license` to confirm you read it", so a user who
  pasted the hint got an error instead of a download. The hint now carries the licence flag, like
  the doctor's live suggestion already did. Proved by
  `tests/test_llamacpp_models.py::test_status_explains_that_nothing_is_installed`.
- **`--llamacpp models` no longer calls an absent download "text-only".** The listing decided
  vision from the projector on disk, so the shipped `ornith-1.5-9b` entry printed
  `not installed, text-only` before anything had been downloaded — a verdict about a capability
  the manager cannot see yet, and the opposite of what the page says the `-GGUF` release carries.
  The word is now printed only for an installed entry whose projector is really missing; an entry
  that is not installed stops at `not installed`, and the warning with the vision suggestions is
  unchanged. Proved by
  `tests/test_cli.py::test_an_entry_that_is_not_installed_has_no_vision_verdict_yet`; the
  `models` sample in `docs/local-models/index.md` and its Italian mirror were regenerated from
  the real format, `on disk:` line included.
- **The provider endpoint fits its box.** "Use default" shared the row with the address and
  took a third of the card, so the shipped default stopped at `https://api.openai.cor` — a reader
  of the settings, and of the screenshot in the docs, saw a broken URL. The button sits with the
  hint now and the row belongs to the address, which renders in full. Proved by
  `tests/test_provider_settings.py::test_the_endpoint_box_is_wide_enough_for_the_catalog_default`,
  which asserts both the placement and that the box is wider than the text it holds, and by the
  offscreen visual gate (`visual-check: OK`, every surface inside its tolerance).
- **An address or a path is read from its start, not from its tail.** `QLineEdit.setText` leaves the
  caret at the end, so every value wider than its field was painted scrolled to the right: the
  provider Endpoint showed `s://api.openai.com/v1` — the right characters, read as a broken URL — and
  the same happened to the SearXNG instance in the settings and in the first-run step, the Chroma URL,
  an MCP server's `url` and the memory database path. They all fill through a new
  `coachhud.ui.form.show_from_start`, which sets the text and puts the caret back at position zero, so
  the convention lives in one place instead of seven, and the schema-driven settings form fills
  every one of its text boxes through it, so a section that grows a new address or path — a title
  regex, a binary path — cannot reintroduce the defect. Proved by
  `tests/test_ui_form.py::test_a_url_box_is_left_read_from_its_start` plus one regression per screen
  (`tests/test_provider_settings.py::test_a_long_endpoint_is_read_from_its_start`,
  `tests/test_search_ui.py::test_a_long_searxng_url_is_read_from_its_start`,
  `tests/test_memory_ui.py::test_a_long_chroma_url_is_read_from_its_start` and
  `::test_a_long_database_path_is_read_from_its_start`,
  `tests/test_mcp_ui.py::test_a_long_server_url_is_read_from_its_start`,
  `tests/test_ui_onboarding.py::test_a_configured_searxng_url_is_read_from_its_start`,
  `tests/test_ui_form.py::test_a_schema_field_wider_than_its_box_is_read_from_its_start`), and the
  documentation screenshot was re-shot with the fix in place.
- **The documentation screenshots show the app that ships.** `docs/index` and `README` showed the
  retired single-window tab bar, and the theming page showed a Theme picker reading
  `visual-studio-dark`, the id the schema migrates away from — three images describing a layout and a
  palette the app no longer has. The two settings images are now rendered by the one renderer the
  brief allows, through a new `scripts/visual-check.py --screenshots DIR`: the real settings dialog
  with the shipped default configuration, on the Model and Theme sections, saved as
  `settings-model.png` and `settings-theme.png`. The main window and the overlay stay photographs of
  a real session, because the panel over a running game cannot be staged. The alt text follows the
  images, `docs/development/testing` documents the flag, and `tests/test_visual_screenshots.py`
  fails if a rendered name stops matching a settings section or stops being linked from a page.

## [1.35.1] - 2026-12-17

### Fixed

- **`--set` no longer dead-ends on a key that lives under another name.** The brief and the notes
  written from it call the interface language `ui.locale`, the theme `ui.theme`, the spoken output
  `tts.engine` and recall a key of its own; the schema has one name per setting (`app.language`,
  `app.theme`, `delivery.tts_enabled` with `delivery.tts_backend`, `memory.enabled`), so every one
  of those answered `unknown section ui` and nothing else. `Config.set`, the loader and the
  validator now name the real key — or, for a typo, the nearest one — through one table of moved
  names plus `difflib`, and `[ui]` in a hand-written file lists where both of its keys went. No alias, no
  second key space: the schema keeps one name, the message does the translation. Proved by
  `tests/test_config.py::test_a_key_the_notes_call_by_another_name_names_the_real_one`,
  `::test_a_mistyped_key_names_the_nearest_one` and
  `::test_an_old_section_in_a_file_says_where_its_keys_went`, and
  docs/configuration (EN + IT) states the mapping.
- **`--triggers` and `--doctor` promised a start that never comes after a pause was remembered on
  the profile.** A pause is written to `coach.paused_profiles` and the window honours it before
  arming, so the same game re-attached tomorrow stays quiet until Start — but both CLIs read the
  configuration flag only and answered `armed, waits for an attached window` /
  `on (coaching loop), waits for an attached window` about a coach the app keeps paused. The
  loop now carries the player's pause (`paused_by_player`), `--triggers` says
  `paused: user paused (until you press Start)` and `--doctor` says the same inside its `coach:`
  line, while a disabled coach keeps `off (switched off by the player)` and safe mode keeps its
  precedence. Proved by
  `tests/test_triggers.py::test_a_pause_remembered_on_the_profile_is_named_instead_of_armed`, and
  docs/coaching (EN + IT) states it.
- **A failed asset upload can no longer strand a release as a half-published draft.** Publishing
  v1.35.0 died inside `softprops/action-gh-release` with `Upload body timed out due to inactivity`
  after the Linux tarball and `SHA256SUMS` had landed, leaving `coachhud-win64.zip` missing on a
  release still marked draft; the only cure was `gh run rerun --failed`. The upload is no longer the
  gate: a confirmation step reads the assets on the tag, creates the release when the action failed
  to, re-uploads whatever is missing with `--clobber` over four bounded attempts, and clears the
  draft flag only once all three archives and `SHA256SUMS` are present — which is exactly the
  RELEASE RULE's idempotency check, now asserted by the pipeline instead of by a human. Proved by
  `tests/test_workflows.py::test_build_workflow_confirms_the_three_assets_and_retries_a_failed_upload`.

## [1.35.0] - 2026-12-17

### Added

- **The tracker the learning clause promises: a region keeps its identity across ticks.** The
  brief says objects detected in the frame get a stable id across ticks, and that `observed-by-app`
  means identity and geometry established by the tracker — but nothing in the product produced such
  a fact, so every learned fact was a correction and the page that documents the tracker described
  code that did not exist. `coachhud/triggers/tracker.py` reduces each frame to a 24×24 grid of mean
  colours, marks the cells that moved, clusters them into regions and matches a region to the
  previous tick by centroid distance; a track survives 20 s without a match, earns a learned fact
  only after three matched ticks and six seconds in view (a muzzle flash is not an object), one
  sitting promotes at most 24 regions, and at most three of them ride in `{{observation}}` as
  identity and geometry, never as a name. The policy carries them into the observation block and the controller
  turns a persistent one into a session fact whose source is `observed-by-app`. Proven by
  `tests/test_coach_tracker.py` (20 tests) and inventoried as `learning.tracker_identity`.

### Fixed

- **`--triggers` called a safe-mode pause "switched off by the player".** The line comes from the
  loop's own description, which a controller that was never started reports as the player's switch;
  under safe mode the state is a pause with its reason, so the third surface that answers this
  question now agrees with the window and with `--doctor`, and no longer repeats the same reason as
  a `note:` underneath. Proved by
  `tests/test_triggers.py::test_the_triggers_line_names_the_safe_mode_pause_instead_of_the_player`.

- **`--help` offered less than the probe accepts.** The live probe names its window by native
  handle first and by a title, process or class substring only after that, and the candidate
  list prints the handle in its first column — but the flag was rendered as `<substring>`, so
  the easier of the two forms was invisible. The metavar is `HANDLE_OR_TITLE` and the candidate
  hint says which column to pass. Proved by
  `tests/test_cli.py::test_the_probe_flag_says_a_handle_works_like_a_title_substring`.

- **`--doctor` said search and memory were "disabled in the config" when safe mode had done it.**
  The doctor is handed the *effective* tree, so a tool the file still enables arrives already off,
  and the line blamed a key that reads `true`. Both lines (and their `--live` variants) now name the
  reason in force — `disabled (safe mode forces it off)` — through one helper the coach and MCP lines
  already follow, so the file's own switch is only quoted when it really is the one. Proved by
  `tests/test_doctor.py::test_the_tool_lines_name_safe_mode_instead_of_a_key_that_still_says_true`.

- **`--doctor` blamed the player for a coach that safe mode had paused.** With `app.safe_mode` on,
  `effective()` forces `coach.enabled` off, so the CLI printed
  `continuous: off (switched off by the player)` while the window said `Paused: safe-mode`: two
  surfaces answering the same question with opposite answers, and the CLI one was false. The line now
  reads `paused: safe-mode (until safe mode is off)`, no longer adds "waits for an attached window"
  to a loop that could not tick anyway, and the result is a `WARN` because the fix is actionable.
  Proved by
  `tests/test_doctor.py::test_the_coach_line_says_safe_mode_paused_it_instead_of_blaming_the_player`.
  The sample doctor output in `docs/getting-started` was regenerated from a real headless run, since
  it still showed the retired `PASS triggers:` label, the old search and memory lines and a 1.1.0
  version.

- **The tracker's facts never reached the learned store in the app or in `--replay`.** The loop
  promoted a region that kept its identity and handed the fact to its coordinator, but the
  coordinator the window and the replay build is `AskCoordinator`, which had no such method: the
  hand-over went through a `getattr` default and every `observed-by-app` fact was dropped without a
  word, so the store only ever held the player's corrections. The LEARNING clause asks for the
  tracker's identity to become structural knowledge and for a fact store that cannot write to be a
  warning rather than a pause, so `AskCoordinator` now carries an optional `observer` — the
  pipeline's own `note_observed`, which reaches the store — the window and the replay hand theirs
  over, and a missing or failing observer answers `False` instead of raising into the loop. Proved
  by
  `tests/test_coach_tracker.py::test_a_region_the_tracker_kept_comes_out_of_the_loop_as_a_fact`,
  `…::test_a_coordinator_without_a_store_drops_the_fact_instead_of_raising` and
  `…::test_a_store_that_cannot_write_never_stops_the_loop`.

- **"The default changed" fired after every release, whether or not the default had changed.** The
  clause asks the editor to say *default updated* when a new version ships a different default; the
  notice compared the app version that stamped the override with the running one, so a release that
  only bumped the number told every user with a custom prompt a false thing. The override now records
  a fingerprint of the default text it was saved against (`prompt.override_default_sha`, per profile
  `prompt_override_default_sha`), the notice compares fingerprints, and an override written before the
  fingerprint existed still falls back to the version it recorded, so nobody loses a notice they are
  owed. `--set prompt.override=…` stamps the same record as the editor and `--prompt-set`, because the
  same text must mean the same thing wherever it was written. Proved by
  `tests/test_pipeline.py::test_a_release_that_leaves_the_default_alone_never_claims_it_changed`,
  `…::test_an_override_recorded_against_a_different_default_is_reported_as_updated`,
  `…::test_an_override_saved_before_fingerprints_falls_back_to_its_version` and
  `…::test_an_override_written_by_set_is_stamped_with_the_default_it_saw`.

- **Safe mode started the coach anyway, so the `safe-mode` pause the brief lists did not exist.** The
  clause names `safe-mode` among the typed automatic pauses with a visible reason, and the coaching
  page says the only way out is leaving safe mode — but the window showed `armed` and the timer ran:
  `TriggerController` asked for `pause_for(PAUSE_SAFE_MODE)` before the loop existed, which was a
  no-op on a timer in the `off` state, and then started the loop unconditionally. The pause is now the
  starting state: `ContinuousMode` carries `safe_mode`, `start()` holds the loop in `paused
  (safe-mode)` instead of running it, `resume()` declines while the cause is safe mode, and the
  indicator says *Paused: safe-mode* with the control that cannot lift it. Leaving safe mode builds a
  new controller and arms the coach again with no extra click. Proved by
  `tests/test_triggers.py::test_safe_mode_holds_the_coach_paused_with_its_reason_instead_of_starting_it`,
  `tests/test_ui_main.py::test_safe_mode_shows_the_coach_paused_with_its_reason` and the two new walk
  steps `shell.safe_mode` / `shell.safe_mode_release` (the walk is now 46 steps), and inventoried
  under `coaching.typed_pause`.

- **The vision verdict died with the process, so "asked once" was once per run.** The clause says an
  `unknown` capability is probed once with a tiny generated image and the verdict is remembered per
  provider and model in `provider.vision_probed`; `ensure_vision` did store it in the tree, but
  nothing wrote the tree — only an explicit *Save* in the window did — so every new session paid the
  probe again, and a `--ask` from the command line paid it every time. The pipeline now writes the
  file when, and only when, activation changed the table, and it leaves a tree with no file behind it
  alone, so the gates and `--replay` still touch nothing. A read-only config directory is a logged
  warning and not a refused answer. Proved by
  `tests/test_vision_probe.py::test_a_verdict_reached_at_activation_is_written_so_the_next_session_asks_nothing`
  and `…::test_a_verdict_on_a_config_with_no_file_is_kept_in_memory_and_never_written`.

- **A real vision model answered a changed frame by describing it instead of coaching.** Replaying
  the corpus with `--provider profile` against `hybrid-model` scored 27 advisories over 7
  recordings: 26 named a concrete next action, and one over SuperTux answered "The screen shows an
  ice platformer level. Player character … is at bottom centre on a lower platform" — a description
  of a picture the player is already looking at, which the advice contract calls a defect rather
  than a style issue. The shipped default now states it (*never answer with a description of the
  screen: lead with the action and let the scene be its reason in the same line; a frame you can
  only describe is a frame you reply SKIP to*) and the prompt gate `coaching_rules_present` rejects a
  template that drops the rule, so the regression cannot come back through an override. The same
  recording re-run gives two actionable advisories and no description. Documented in `docs/prompt/`
  (EN + IT), proved by
  `tests/test_pipeline.py::test_the_default_prompt_forbids_describing_the_screen_instead_of_advising`.

- **Nothing walked an automatic pause, so "provider unreachable, retrying in Ns" was only a
  sentence.** The walkthrough covered the pause the player clicks but not the one the loop decides,
  and the brief asks for *an automatic pause reason rendered in the indicator*. Two steps now prove
  the automatic half, with no click anywhere: `shell.coach_provider_pause` makes the model unreachable
  at the boundary and asserts the coach pauses with its own typed reason — the indicator naming it,
  the control offering the resume — instead of breaking the loop or leaving a stale `thinking` state;
  `shell.coach_provider_resume` asserts that after the backoff the loop is watching again by itself,
  asks again, and takes the reason off the bar. The walk is now 44 steps. `coaching.typed_pause`
  names the new steps.

- **The walkthrough switched the main feature off, so nothing walked it.** `scripts/qa-walk.py`
  shipped with `coach.enabled = false` and a step that pressed the timer button, which is the
  opposite of the clause it was supposed to prove: *arming on attach with no ask at all*. The walk
  now keeps the shipped default, hands the window a scripted grabber (`coach_probe`) so the frames
  are the walk's to hold still or change, and asserts the loop where the player sees it —
  `shell.coach_armed` (the attach arms the coach, the indicator names the state, nothing was asked
  and nothing was captured before a change), `shell.coach_advice` (a changed frame gives exactly one
  advisory on the panel, and the prompt of the second tick carries the first advisory, so continuity
  is read from the rendered prompt and not from a flag), `shell.coach_pause` (one click pauses with
  its typed reason, no grab and no request while paused, the flag is persisted per profile, one
  click resumes) — and `shell.triggers` becomes pause/resume on the settings page instead of
  starting something that never stopped. Inventoried as `coaching.armed_on_attach`; the walk is now
  42 steps, 8 of them keyboard-driven.

- **Offline parity was asserted, never proved: no test ran the loop on the bundled engine.**
  The brief asks for *offline parity PASS* and for "the offline script runs against the fake
  llama-server with zero network calls", but every loop test replaced the provider with an
  in-process object, so the wire, the image block and the "nothing leaves the machine" promise
  were untested — a cloud fallback would have passed every gate. `tests/test_coach_offline.py`
  now spawns `tests/fixtures/fake_llama_server.py` on a loopback port, points the real
  `openai_compatible` adapter at it and proves on the server's own copy of the payload that a
  coaching tick sends the frame as a JPEG image block and carries the observation, the rolling
  window and the earlier advice in the same fenced blocks the cloud path uses; that the ask box
  answers the same engine; that every socket the tick opens is loopback; and that a server that
  is not listening is a typed `PipelineError` with a silent channel instead of a traceback. The
  fixture gained `--record <path>` for the wire assertion. Inventoried as
  `coaching.offline_parity`.

- **`--help` and the package description presented a question box, not the coach.** The first
  sentence a stranger reads was "Pick a window, ask a vision model, get advice without leaving the
  game", and `pyproject.toml` repeated the same framing to PyPI: the brief says a build where the
  player must ask every time is not this product. The description now says that attaching a window
  starts the coach and that the question box is the optional path, the first `examples:` line reads
  "attach a target, the coach starts", and `pyproject.toml` describes what the app does. Proven by
  `tests/test_cli.py::test_the_help_states_the_coach_and_not_only_the_question_box` and
  `…::test_the_package_description_states_what_the_app_does`.

- **The home pages counted 44 providers over a catalog of 45, and nothing read them.** `README.md`
  was checked against the catalog from the day the gate existed; `docs/index.md` and
  `docs/index.it.md` typed the same number by hand and had been two releases behind, so the site
  and the repository described a different product. Both pages now say 45, and
  `scripts/docs-check.py` gained a `home` check that reads every `N providers` / `N provider`
  claim on the two home pages against `load_catalog()` — English and Italian alike, because the
  Italian page is where the plural is a bare `provider` and the old README regex would have
  missed it. Proven by
  `tests/test_docs_check.py::test_a_home_page_counting_the_catalogue_wrong_is_reported` and
  `…::test_the_home_pages_agree_with_the_catalog_in_this_repository`.

- **`docs/prompt/` now explains `{{learned}}`, the one variable it omitted.** The brief asks the
  page to explain every variable the template accepts, and it listed fifteen of sixteen: the
  block that carries the facts the coach learned about this game and this sitting was invisible
  to anyone editing the prompt, and the learning rules the shipped default states were described
  nowhere. `docs/prompt/index.md` and `index.it.md` gained the row — scope, source, age, key and
  value, empty when nothing was learned yet — plus the rule paragraph: a learned fact outranks a
  fresh guess, `unknown` ownership is not `enemy`, a correction is acknowledged once and never
  argued again, and only the player and the tracker create a fact, never screen text. Proven by
  `tests/test_pipeline.py::test_the_prompt_documentation_explains_every_variable` and
  `…::test_the_default_prompt_states_the_learning_rules`, which read the two pages and compare
  them against `PROMPT_VARIABLES` and `LEARNING_MARKERS`, so the next variable cannot ship
  undocumented.

### Added

- **Latin American Spanish ships as an override layer on Castilian, not a second translation.**
  The brief lists `es-419` as "an override layer on `es-ES` (only the differing keys), never a
  duplicate", and nothing shipped: a player in Latin America read peninsular wording — `pulsa`,
  `borrar`, `el ratón` — in every sentence. `coachhud/i18n/__init__.py` now carries
  `OVERRIDE_LAYERS`, and `load_catalog` merges the base catalogue underneath a layer, so the
  regional file holds the differences and every other string comes from `es-ES`: a key corrected
  there can never go stale in the copy. `es-419` is held to the tier of the catalogue it leans
  on (Tier 1, 100% of the strings), it appears in the picker as *Español (Latinoamérica)*, and
  `normalize_locale` keeps a UN M.49 region (`es_419` is `es-419`, not `es`) — a defect a Latin
  American desktop would have hit on the first run. Proven by
  `tests/test_i18n.py::test_a_regional_layer_is_an_override_and_not_a_copy`,
  `…::test_a_regional_layer_loads_the_whole_language` and
  `…::test_the_spanish_regional_locale_is_selectable`, and documented in `docs/i18n/` and
  `docs/limitations.md` (EN + IT).

## [1.34.0] - 2026-12-16

### Security

- **Redaction now covers the HuggingFace token, `/root` and a named secret assignment.** Three
  shapes reached a log or a memory entry unchanged. `HF_TOKEN` is a real secret this app reads from
  the environment for a model download, and it matched none of the key shapes, so a line quoting it
  would have survived intact. `/root` is the home of the root user and only `/home/<name>` and the Windows
  `%USERPROFILE%` folder were masked, which matters for a packaged build or a service started as
  root.
  And a value whose own name says it is a secret (`--set provider.api_key=…`,
  `{"auth_token": "…"}`) survived whenever it did not happen to look like one of the known shapes.
  `coachhud/security/redaction.py` handles all three: a quoted value keeps its quotes so the record
  stays readable, while an empty or numeric value (`api_key = ""`, `max_tokens: 700`) is left alone
  so a configuration line does not become noise. Documented in `docs/privacy.md` and its Italian
  page; asserted by `tests/test_security.py::test_redaction_removes_a_huggingface_token`,
  `…::test_redaction_removes_the_value_of_a_named_secret_assignment` and
  `…::test_redaction_removes_the_root_home_but_keeps_a_relative_word`.

### Added

- **The Language screen says when a small local model answers a Tier 2/3 language.** The brief
  asks for a visible language-quality hint instead of a promise of parity, and nothing shipped:
  a player could pair the bundled `llama-server` with `ja-JP` and only find out from the advice
  itself. The Language page now carries one sentence under the fields, raised by the pair
  (bundled engine, answer language outside Tier 1) and naming the language with the label the
  interface already uses for it. It follows the field as it is typed, follows the provider choice,
  and goes away when either half stops being true; an empty field follows the interface language
  and never raises it on its own. `answer_language` is free text, so `coachhud/i18n` gained the one
  table of language names plus `language_code`, `locale_of_language` and `answer_language_tier`
  (`de`, `German` and `de-DE` all resolve to the shipped `de-DE`, and a name this project does not
  ship is not a tier at all) — `coachhud/pipeline/prompt.py` now reads that table instead of
  keeping a second copy. The sentence is translated in all seven shipped locales and
  `docs/limitations.md` (EN+IT) states it. Asserted by
  `tests/test_ui_main.py::test_the_language_hint_is_raised_only_by_a_local_model_outside_tier_one`,
  `…::test_the_language_hint_stays_off_until_a_local_model_is_selected` and
  `…::test_the_language_hint_lives_on_the_language_page`.

### Changed

- **A toast shows one or two lines, which is the brevity its channel was always meant to have.**
  `delivery.toast_max_lines` shipped with a default of `4`, so a popup that disappears on its own
  could carry as much text as a two-thirds of the panel, and the channel contract ("toast 1-2
  lines, panel max N lines") was documented beside an example that contradicted it. The factory
  default is now `2`, the three hardcoded fallbacks in `coachhud/config/schema.py`,
  `coachhud/delivery/router.py` and `coachhud/pipeline/runner.py` agree with it, and
  `docs/delivery/index.md` (EN+IT) and the generated reference say the same thing. An existing
  configuration that set the key keeps its value. Asserted by
  `tests/test_config.py::test_defaults_that_the_contract_names_are_the_declared_ones`, which now
  pins `1 <= delivery.toast_max_lines <= 2` and that the panel keeps the larger budget.

### Fixed

- **`--triggers` no longer calls the main feature off on a default profile.** The summary built an
  unstarted `TriggerController` and printed `continuous  off (profile singleplayer)` for the OFF
  state, while `--doctor` printed `on (coaching loop), waits for an attached window` for the same
  configuration: two surfaces answering one question with opposite answers, and the wrong one said
  the default `singleplayer` profile disables continuous coaching. The OFF state now reports the
  configuration it actually has — `armed, waits for an attached window (profile …)`, or
  `off (switched off by the player)` when `coach.enabled` is false — and `interval` reads
  `no ask cap` instead of `max 0 asks`. The sample in `docs/coaching/index.md` (EN+IT) is the real
  output. Asserted by
  `tests/test_triggers.py::test_the_trigger_summary_calls_the_coach_armed_and_agrees_with_the_doctor`,
  `…::test_a_switched_off_config_says_so_instead_of_armed` and
  `…::test_a_readable_trigger_summary_never_reports_a_cap_of_zero_asks`.
- **A second ask is refused, never queued, and the limitations page now says so.** The page
  claimed a question asked while an answer was being generated was "queued or refused, depending
  on the trigger", which contradicts both the coaching page and the code: `AskCoordinator`
  returns `busy` with the reason, and a coaching tick that fires while a request is in flight is
  dropped and counted (`coachhud/triggers/controller.py`). Nothing waits in a backlog, which is
  the whole point of the guard. `docs/limitations.md` and its Italian page now state that, and
  `tests/test_triggers.py::test_a_second_ask_while_one_is_in_flight_is_refused` is the proof
  behind the sentence.

### Added

- **A first run opens in the language the desktop asks for.** The brief's default for the interface
  language is the system locale when a catalogue for it exists, and English otherwise; the code
  always started in English, so a German or Italian desktop read an English walkthrough and had to
  find the language step itself. `coachhud/i18n` now turns a desktop locale name (`de_DE.UTF-8`,
  `pt_BR`, `de-AT`) into a catalogue code and matches it against the catalogues that really ship,
  falling back to the base language and then to English. `coachhud.ui.app.adopt_desktop_language`
  writes that answer into `app.language` on a first run only: a stored choice, a value written by
  hand and an explicit `--locale` are never replaced. Asserted by
  `tests/test_i18n.py::test_the_first_run_language_is_the_desktop_one_when_it_ships`,
  `…::test_a_desktop_locale_name_becomes_a_catalog_code` and
  `tests/test_ui_app.py::test_a_first_run_opens_in_the_desktop_language`,
  `…::test_a_stored_language_survives_the_next_start`,
  `…::test_an_explicit_locale_flag_is_not_replaced_by_the_desktop_one`.
- **`--doctor` names the overlay path a session really uses.** The `delivery` line ends with
  `overlay: frameless click-through window` on Windows and X11, and on Wayland with
  `placement decided by the compositor (no [layer-shell] binding installed)`. Qt's Wayland
  plugin exposes no `zwlr_layer_shell_v1` surface and the optional client binding is not a
  dependency, so every session lands on the frameless window — that is a documented
  limitation, and a printed answer beats a panel that quietly lands somewhere. The probe
  lives in `coachhud/delivery/transport.py`, imports no Qt (the doctor reads it headless)
  and is deliberately strict: the client binding *and* its protocol package must resolve
  before anchoring is claimed. Asserted by
  `tests/test_delivery.py::test_the_overlay_transport_names_the_compositor_fallback_on_wayland`,
  `tests/test_delivery.py::test_the_layer_shell_probe_answers_a_boolean_and_never_raises`
  and `tests/test_doctor.py::test_the_delivery_line_names_the_overlay_path_it_really_uses`.
  The inventory now says the truth too: `delivery.overlay_anchoring` is `partial` and points
  at issue #87, so the walkthrough report counts it instead of claiming 94 perfect
  capabilities.

- **`scripts/coach-replay.py --corpus` replays a whole corpus, and counts what it covered.** The
  review line of a session quotes "n entries, g of 6 genres", and until now that number came from
  a shell loop somebody retyped: an entry added to `replay-corpus/` but forgotten on the command
  line was silently never replayed, which is exactly the regression the corpus exists to catch.
  `--corpus <root>` discovers every `<genre>/<slug>/` folder that holds frames (a root that is
  itself a recording behaves like `--frames`), plays each into its own log so a repeat in the
  second clip cannot be read as a repeat in the first, and prints
  `replay: corpus <root> — n entr(ies), g genre(s) covered (…), k advisor(ies) total`. A corpus
  root with no frames is the report's PENDING vocabulary verbatim
  (`no footage available`) with exit code `3`; naming both `--frames` and `--corpus` is a usage
  error. Documented in `docs/development/replay-and-real-gameplay-validation.md` and its Italian
  page, asserted by five cases in `tests/test_replay.py` (discovery order, a one-recording root,
  the per-entry logs and the summary line, the PENDING root, and the usage error).

### Fixed

- **The online-profile copy no longer promises that the coach switches itself off.** The contract
  says an `online` profile *keeps continuous coaching armed — it is the main feature and it is
  never disabled by the app* — and the code has behaved that way for several releases: the loop
  runs, the window shows the risk warning and the profile is excluded from automated validation.
  The strings did not: `profiles.online_warning` said "continuous mode is off" and
  `profiles.confirm_online_body` said the profile "will start with continuous mode off", in all
  seven shipped catalogues, and the schema description (and therefore
  `docs/configuration/reference.md`) said "online starts with continuous mode disabled". A player
  reading the warning was told the opposite of what the app does, about the main feature. All
  seven Tier 1 catalogues, the schema description, `coachhud/profiles.py` and the regenerated
  reference now say that the coach stays armed, advises and never plays, and that the game's
  terms remain the player's responsibility. Proved by
  `tests/test_profiles.py::test_no_shipped_catalogue_promises_that_an_online_profile_turns_the_coach_off`
  (one marker per catalogue and per string), by
  `tests/test_profiles.py::test_an_online_profile_keeps_the_coach_armed_instead_of_switching_it_off`
  (the flag and `effective()` keep `coach.enabled` true) and by
  `tests/test_profiles.py::test_the_schema_description_of_the_context_says_the_coach_stays_armed`.

- **`docs-check` no longer rejects a capability id quoted in prose.** The gate checks every
  backticked dotted token against the configuration schema, and `delivery.overlay_anchoring` —
  the id the changelog and the report quote from `tests/qa/capabilities.yaml` — begins with a
  real section, so the honest sentence about the overlay was reported as
  `configuration key does not exist`. The inventory ids are now a fourth nameable namespace
  beside the schema, the catalogue keys and the CLI flags: a page may quote one, and a setting
  nobody declared in that section is still refused. Proved by
  `tests/test_docs_check.py::test_a_capability_id_quoted_in_prose_is_not_a_configuration_key`.

### Changed

- **`--ask-no-frame` is gone: there is no text-only mode to opt into.** The contract is explicit —
  a model that cannot see the screen has nothing to coach from, so vision is required in every
  entry point and there is no "degraded vision" fallback — but the ask command still shipped a
  switch that sent the question without the screenshot. It never belonged there: an ask on an
  attached window sends the frame, and with nothing attached the request says `no frame` and the
  answer is honestly narrower. `--ask`, its context/clipboard/tool switches and its docs keep
  working exactly as before; only the flag that contradicted the product is removed, and
  `--ask-no-frame` is now an unknown option rather than a silent text-only path. Asserted by
  `tests/test_cli.py::test_the_ask_command_offers_no_text_only_switch` and by the reworded
  `tests/test_cli.py::test_ask_options_without_ask_are_a_usage_error`, with the same statement in
  `docs/pipeline.md` and `docs/pipeline.it.md`.

## [1.33.0] - 2026-12-16

### Fixed

- **The doctor no longer reports a passed capture check over a window that is gone.** With an
  attached target stored in `capture.target_*` and no window matching it, `--doctor` printed
  `PASS windows: 0 attachable window(s) …; attached: class Foo`: green, while the loop was in
  its typed `target lost or minimised` pause and nothing could be captured. The stored identity
  is now looked for in the enumerated targets, and a miss is a `WARN` that names the pause and
  the fix (reopen the window, or attach another one from the Capture page). An empty identity
  still reports the plain count, because having picked no window yet is a working state.
  Asserted by `tests/test_doctor.py::test_an_attached_window_that_is_not_visible_is_not_a_pass`
  over the `fake` enumerator, backend-side, with no display.

- **The two dead-control gates accept a nested table again, without losing the inventory.**
  `coach.learning` is a `kind = "table"` container, so no settings form draws it and the bindings
  gate flagged it as a configuration key nobody renders, turning `qa` red on the v6→v7 commit.
  A container is now skipped by the inventory, because its keys are declared individually
  (`coach.learning.enabled`, …), and a new assertion fails when a container has no keys inside
  it — so skipping one can never hide a screen that stopped rendering its fields. Proved by
  `tests/qa/test_qa_bindings.py::test_a_nested_table_has_keys_to_inventory`.
- **`--safe-mode --dump-config` reports the coach it really disables.** Safe mode forces
  `search`, `memory`, `mcp` *and* `coach.enabled` off — the loop asks nothing on a timer during a
  diagnostic run — but the test still counted three, and `--help` promised three. The test now
  parses the dump and asserts each of the four sections by name, and `--help` says what happens.

### Changed

- **The coaching settings live under `[coach]`, and what the coach learned under
  `[coach.learning]`.** The section was named after an internal class (`[triggers]`), and the
  learned facts sat in their own top-level `[learning]` table although they belong to the coach
  and to nothing else — so the file a player edits disagreed with the product they are looking
  at, and the settings screen had to invent a mapping. The four `continuous_*` keys lose the
  prefix the section already carries (`enabled`, `tick_interval_s`, `max_asks`,
  `stop_on_error`), the learned facts nest under `[coach.learning]`, and
  `session_persist` moves up to `[coach]` because it is a property of the sitting, not of the
  fact store. Schema version 7 migrates an existing file key by key, keeps every value the
  player chose, and the config model now validates and sets a nested table by its own dotted
  path (`coach.learning.enabled`), which the generated reference, `--set`, the settings form
  and `docs-check.py` all read from the same schema. The settings screen is *Coaching* in all
  seven Tier 1 languages and its sub-form edits the fact store; the loop itself is unchanged.
  Covered by `tests/test_config.py` (v6→v7 migration, round trip, frozen defaults),
  `tests/test_ui_form.py` and `tests/test_triggers.py`. Closes #72.

## [1.32.0] - 2026-12-16

### Changed

- **Speech is a provider-contract call again.** The brief lists `speak(text, voice, locale)` in
  the provider contract next to `describe()`, `list_models()`, `embed()` and `complete()`; the
  code had it only in `coachhud/delivery/tts.py`, which built the `/audio/speech` URL, resolved
  the key and posted the request itself — two places that had to agree about auth, and the wrong
  one was invisible. `BaseProvider.speak()` now names the method (and refuses with an actionable
  sentence for a family that has no speech), `openai_compatible` owns the wire through the new
  `HttpTransport.post_bytes()`, and the endpoint is catalog data (`speech_path`, `/audio/speech`
  by default, so a gateway that serves speech elsewhere is one TOML line). `OpenAISpeaker` keeps
  the voice chain, the spoken form and the player, and turns a provider failure into the same
  actionable `DeliveryError` the channel already showed. A local server with no key may still
  speak, while the chat path still refuses without one.

### Added

- **Wayland gets its live capture path.** Capture on Wayland had only the `Screenshot` portal:
  one image per request, so the picker could not preview and a fast tick had nothing to read.
  The preferred transport the brief names now exists — `org.freedesktop.portal.ScreenCast`, a
  portal session (`CreateSession` → `SelectSources` → `Start` → `OpenPipeWireRemote`) whose
  PipeWire node is decoded with GStreamer into RGB frames whose pipeline drops stale buffers.
  The decoder is the new optional `[fast-capture]` extra (PyGObject, never a system Python
  binding, never mandatory): when it is importable the preview follows the stream at a real
  rate and the coaching tick reads live frames; when it is not, the grabber falls back to one
  screenshot per request and both `--doctor` and the picker say exactly why. The picker holds
  one grabber per listed window, so a live session is opened once and released on attach,
  cancel and close, never reopened per preview frame. `capture.stream = true` is the shipped
  default and the way to force the single-shot path. Offline tests cover the whole
  negotiation against a scripted bus, a cancelled dialog, a desktop without the interface, a
  desktop without the decoder, a stalled stream, and the grabber preferring the stream while
  never touching the screenshot portal.

### Fixed

- **The visual gate says how many images it actually compared.** A baseline is keyed by
  `{platform}-{machine}`, so a run on a host that has none — the Windows one, the Ubuntu x86_64
  one, the Xvfb job — compared nothing and passed on the intrinsic checks alone. The only signal
  was thirty identical `no baseline for …, comparison skipped` lines buried in a hundred, and a
  rendering regression that only appears at a real DPI would have passed with them. The run now
  ends with one line: `diffed 30 of 30 image(s) against <tag>`, or `N of M image(s) have no <tag>
  baseline … no diff ran` plus, on a display run, the command that produces one.
  `docs/development/remote-visual-test.md` (EN+IT) states the rule the folder follows: only `en`,
  `it` and `en-XA` are diffed, the set is rendered offscreen on the reference desktop at
  1920×1080 and 100% scaling, and regenerating an image needs a justification in the commit
  message.
- **The label gate finds the catalogs with a path join.** `tests/qa/test_qa_labels.py` built the
  catalogue directory by replacing `"config/schema.py"` inside `schema.__file__`, which on the
  Windows runner comes back with backslashes: the replace matched nothing and three assertions
  tried to open `…/config/schema.py/en.json`. `Path(schema.__file__).parent.parent / "i18n"` holds
  on every platform.
- **The replay tool and the Wayland decoder are declared where the brief puts them.** `ffmpeg`
  is the only way a gameplay video becomes the PNG sequence `scripts/coach-replay.py` reads, and
  the brief names it as an optional system package; it was installed on the development machine
  and declared nowhere, so a fresh Linux box could not build a corpus entry and nothing said why.
  `ffmpeg` and the three GStreamer packages the `ScreenCast` pipeline names
  (`gstreamer1.0-plugins-base`, `gstreamer1.0-plugins-good`, `gstreamer1.0-pipewire`, the last one
  being `pipewiresrc` itself) are now in the manifest's `optional` group, so
  `scripts/system-deps.sh --optional` reports exactly which piece a session is missing — it names
  the one-screenshot fallback for a missing element and never fails a gate. The docs page and its
  sample output follow, and two tests hold the group and the report in place.
- **The settings rows are translated instead of derived from the English field name.** The
  pages under *Advanced* and *Coaching* are built from the configuration schema, and their row
  labels came from the field name (`panel_max_lines` → "Max lines"), so a German window showed
  a German tab title over an English form — the last English surface in a shipped locale. Every
  row now reads `field.<section>.<name>.label` through the new Qt-free `coachhud/ui/labels.py`,
  which keeps the derivation as the fallback for a key nobody has translated yet; the seven
  Tier 1 catalogues carry all 108 entries (843 keys each, still 100%), and English keeps exactly
  the text the derivation produces so nothing moved there. Units stay inside the label, which
  also removed the last `(s)`-glued entries the plural gate refuses.
  `tests/qa/test_qa_labels.py` builds the real window and settings dialog, collects every row
  they draw and fails on a missing entry, an entry for a key the schema does not declare, or an
  English entry that drifted from the derivation.
- **The replay tooling is the declared `media` extra again.** `yt-dlp` is the only way the
  harness acquires footage, and the brief puts it in a `[media]` extra that
  `requirements-dev.txt` installs; the extra had disappeared and the requirements file asked
  for `.[dev,packaging]`, so a fresh venv could not download a clip and nothing declared why.
  The extra is back (`media = ["yt-dlp>=2024.10"]`), the dev requirements install it once, a
  test asserts both and that `coachhud/**` never imports it, and the remote and CI install
  lines stay `.[dev,packaging]` because the harness tools are local-only.

## [1.31.0] - 2026-12-16

### Added

- **The first run asks how often the coach speaks.** The delivery step listed the channels and
  stopped there, so the cadence the brief puts in the same sentence — *"delivery channel choice →
  coaching cadence"* — was only reachable by finding the settings screen afterwards, and the two
  numbers that decide whether this coach is calm or chatty shipped unseen. The step now carries a
  **Cadence** block with *seconds between two looks at the window* (4) and *minimum seconds between
  two pieces of advice* (45), opened on the values the configuration already holds and written on
  finish, plus one line saying both are a floor and not a schedule. The page renders in all seven
  Tier 1 languages, `tests/test_ui_onboarding.py` drives the spin boxes and asserts the two keys
  are written, and `tests/qa/capabilities.yaml` inventories the step.

### Fixed

- **An upgraded configuration no longer arrives with the coach switched off.** The four
  `[triggers]` keys that decide whether the coach exists at all — `continuous_enabled`,
  `continuous_interval_s`, `continuous_max_asks`, `continuous_stop_on_error` — were introduced
  with the opposite factory defaults, so every file written by those releases carries "start
  nothing", "look every thirty seconds", "stop after twenty advisories", "one failed request ends
  the loop" whether or not the player ever touched a control. Schema version 6 rewrites a value
  that is still one of those old defaults and leaves a cadence the player chose alone; a pause
  lives in `triggers.paused_profiles`, so resuming an upgraded file never overrides one.
  `tests/test_config.py` covers the rewrite, the chosen value and the round trip, and
  `--coach` on a real schema-1 file now reports `loop state running` instead of
  `stopped (stopped after 20 advice)`.
- **A sample `config.toml` in the docs names the schema version this release writes.** The shape
  of the file went three versions stale, so the page described a file no release produces.
  `scripts/docs-check.py` gains a `schema` check that compares every `schema_version = N` sample
  against the schema module, so the number cannot drift again.
- **The first-run cadence spin boxes take their limits from the schema.** The two numbers of
  the **Cadence** block were written next to the widget as well as in the `Field`, which is the
  drift that turns a wizard into a screen that hides a legal value or accepts one the save
  then rejects. `coachhud/ui/form.py` gains `key_bounds(section, name)` — the same helper the
  settings form needs — and the wizard asks for the range instead of copying it.
  `tests/test_ui_onboarding.py` compares both spin boxes against the schema and finishes the
  wizard on the outermost legal value, so a narrowed range fails the test rather than the save.
- **The settings-screen count is checked, not typed by hand.** The getting-started walk told the
  reader how many settings screens exist and named them one by one, as prose, so the page still
  said fourteen after the **Profiles** screen shipped and no gate noticed. `scripts/docs-check.py`
  gains a `screens` check: the count and the bold labels of that sentence are read from
  `SECTION_KEYS` and the translated `tab.*` strings of the page's own language, in the order the
  dialog builds them, and a mismatch is reported at the line that carries it. The walk states
  `15` in both languages and three tests in `tests/test_docs_check.py` prove the check fires on a
  stale count, on a screen the dialog no longer builds and not at all on the real pages.
- **A settings row whose key names an acronym reads as one.** The schema-driven forms built every
  row label by humanising the key, so the provider row read "Api key", the memory row "Db path",
  the managed-model row "Vram headroom mb" and the voice row "Tts enabled" in all seven shipped
  languages at once — the last English surface a translation cannot fix, because the text was
  never a word. `label_for()` now upper-cases a fragment that is an acronym (`API key`, `DB path`,
  `TTS enabled`, `VRAM headroom MB`, `Google CSE key`) and leaves units and coordinates
  alone (`Auto hide s`, `Fade in ms`, `px`, `x`). `tests/test_ui_form.py` pins both halves, so a
  key that reintroduces a capitalised acronym is a red test.
- **The settings pages stop scrolling sideways in every language, not only in English.** The
  layout gate asserted the reference language, and only the reference language fitted: at the
  dialog's own minimum size the prompt page scrolled by 159px in German and 204px in Russian, and
  the MCP page by 31 to 151px in every translation. The cause was four action captions in a single
  row that cannot wrap (880px of buttons in Russian, against 317px of editor) and a form whose
  captions never wrapped, adding a translated label to the field's width on every row. The prompt
  actions and the MCP server buttons are now two rows of two, and the MCP form captions wrap above
  their field with `WrapLongRows`, and the MCP server buttons sit in a column beside their list.
  The prompt page now wants 473px in Russian instead of 916, the MCP page 650 instead of 849, both
  under the 712px a 1000-wide dialog leaves for a page, and the dialog's own minimum fell from 941
  to 881 in English. `tests/qa/test_qa_layout.py` now asserts the no-sideways-scroll rule in every
  shipped locale: run against the previous commit it fails on twelve page/locale pairs.

## [1.30.1] - 2026-12-16

### Added

- **A corpus entry now proves it is the recording that was scored.** `meta.json` declared a title,
  a licence, a frame count and the SHA256 of the extracted sequence, and the harness read only the
  first three words of it: replacing the frames of an entry or re-extracting it at another cadence
  produced a run whose numbers could not be traced back to any footage. `coach-replay.py` now
  verifies every declared field against the frames on disk — `frame_count` and `sequence_sha256`,
  the same digest definition the acquisition step wrote — prints `sequence verified` on the entry
  line, and stops with `corpus metadata: …` and exit code `1` when they disagree. A plain folder of
  stills still needs no metadata. The bench carries three genres now: racing, first-person shooter
  and platformer.

### Fixed

- **The settings dialog no longer truncates itself at its minimum size.** It declared 760×520
  while its widest page needed 941 at the English strings, so Theme, Local model, Prompt, Memory
  and MCP scrolled sideways the moment the window was made small; a German or Russian window
  pushed the requirement past 1200, which no laptop screen has. The minimum width is now measured
  from the pages and capped at 1000, the schema-driven rows wrap a long label above its field
  instead of widening the page, and `tests/qa/test_qa_layout.py` holds both ends down offscreen:
  no page scrolls sideways in the reference language, no caption or button is narrower than its
  text in any shipped locale, and the dialog minimum never exceeds a 1024-wide screen. Run against
  the previous commit it fails on exactly the five pages that scrolled.

- **The frames-per-minute ceiling counts requests, so a cloud profile cannot spend its budget on
  advice it never says.** The policy compared `triggers.frames_per_minute` against the advice it
  had let through, which is the one number a duplicate answer never reaches: replaying two minutes
  of real footage sent sixteen requests against a documented ceiling of six, each one a paid
  screenshot whose answer the fingerprint then threw away. The ceiling is measured on the sends the
  loop actually made — six suppressed duplicates instead of sixteen — and the rule ("count sends,
  not sentences") is stated on the coaching page in both languages.

- **A corpus replay no longer reads the configuration of whoever owns the checkout.** The harness
  called `load().effective()` and ran the recorded frames through the local user's settings, so a
  machine with a thirty-second cadence replayed a clip with a fifth of the observations and the
  number it printed described that machine instead of the shipped loop. The default `echo` run is
  now measured against the factory defaults and says so in its first line; `--provider profile`
  still loads the disk, because there the configured coach is the subject. A test replays one clip
  against a pristine config home and against a hostile one and asserts the same advices, and
  against the loaded settings to prove the difference is real.

- **The cooldown counted the first advice as no advice, so a headless run spoke on every tick.**
  The policy kept the time of the last advice in a float initialised to `0.0`, and `0.0` is exactly
  where the fake clock of `--coach` and of the replay harness starts: the guard read the first
  advisory as "never advised", the minimum gap silently disappeared, and a tick that reached the
  model was a tick that emitted. `None` now means "never advised", so the 45-second floor holds from
  the first piece of advice, and two tests start their clock at zero instead of at an arbitrary
  thousand. The silent-run hint of the replay harness also named the wrong levers — it told the
  operator to *raise* the playback cadence and to shorten the tick interval, when a shorter clip is
  fixed by *lowering* the cadence and the gate that stopped the second advice is the cooldown.

## [1.30.0] - 2026-12-16

### Added

- **A binding gate: no configuration key without a widget, no widget without a key.**
  `tests/qa/test_qa_bindings.py` walks every settings screen of a real window and fails when a
  schema key is drawn nowhere — the drift that had already happened, since `llamacpp.port`,
  `llamacpp.extra_args`, `llamacpp.binary_mode` and the two provider spend caps were enforced by the
  server, the binary manager and the budget while no screen showed them. Each key a schema-driven
  form cannot draw is declared with the screen that owns it, and the claim is checked against the
  screen's own source rather than trusted, so a screen that stops rendering a key turns the gate
  red. Run against the previous commit it names exactly the ten keys that had no widget.

- **The Local model screen edits the server and the binary it runs.** `binary_mode` and
  `binary_path` sit under the binary card; `port`, `startup_timeout_s`, `idle_unload_s`,
  `reasoning`, `models_dir` and `extra_args` sit under the start/stop controls that read them. A row
  is written into the configuration as it changes, because the manager resolves the executable when
  asked and the server reads the rest at spawn time. The provider limits group gains the two spend
  caps (`budget_tokens_per_session`, `budget_requests_per_session`) the pipeline enforces with a
  hard stop.

- **The last three keys without a control gained one.** The Search screen draws
  `search.fetch_max_bytes` (the byte cap of a fetched page, next to the character cap) and
  `search.google_cse_cx`: without the engine id a `google-cse` user could not search at all, and no
  environment variable stood in for it. The Memory screen shows `memory.db_path` read-only with the
  file actually in use and the folder it follows, because the store is opened on start and
  rewriting the key from a running window would leave it writing the previous database. The
  bindings gate now has no gap list: its `DRAWN_BY_SCREEN` covers every schema key.

### Fixed

- **An answer that lands after Stop no longer replaces the cancelled sentence.** `_on_failed`
  treated the stop as an outcome; `_on_answered` did not, so a worker that finished while the click
  was being handled painted its answer over "Cancelled — the request was stopped" and the panel
  credited the model with a request the player had ended. Which of the two the event loop handled
  first decided what was shown, and only the order of a previous test made it look stable: the
  suite was green alone and red in a batch. A late answer is now dropped, and a test with a worker
  released after the click proves it on the previous commit and passes here.

- **The walkthrough waits for the consequence of a request, not for its thread.** `Walk.wait_for()`
  returned the instant its condition turned true, and the condition every step used was "the ask
  thread has stopped" — which is true *before* the queued `answered` slot has painted the answer, the
  status line and the notes. A refusal that was named correctly was therefore read as "the refusal is
  not named in the notes: ''" and the `test-x11` walk went red on a step that worked. The wait now
  drains the loop once after the condition holds, and the tool step waits on the observable end of
  the chain as well (the busy state released by the last signal), so the assertion always sees the
  painted state. One test joins the worker from the test thread, where no event loop runs, so the
  queued slot is provably still pending when the condition becomes true: it fails with the drain
  removed and passes with it.

- **GPU enumeration on Windows can no longer take the process down.** `read_dxgi_adapters()` read
  the factory's and the adapter's vtables by materialising them as a list, and a COM vtable has no
  terminator: `ctypes` stops iterating a `POINTER` only at a NULL slot, the walk ran past the table
  into unmapped memory and the process died with an access violation — a Windows access violation,
  not a Python exception, so the `except` around the enumeration never saw it. `--llamacpp status`,
  `--doctor` and the Local model tab all reach that reader through `enumerate_devices()`, and the
  Windows test job died at `device.py` on every `test` leg. Every slot is now read by index through
  `vtable_slot()`, a zero address is reported as an absent slot and the enumeration stops instead of
  calling into nothing, and four tests read a terminator-less table on any platform, which is how the
  regression is caught without a GPU.
- **The answer status line and the provider list speak the UI language.** A German window showed a
  translated tab title over an English status line: `AskOutcome.describe()` — the sentence under the
  answer, also printed by `--ask` — built itself from `f"… search(es)"`, `f"… recollection(s)"`,
  `"no frame"` and `delivery:`, and the budget fragment said `session: … requests`, so the whole
  line stayed English in every locale. Every word now comes from the catalogue (`answer.*` and
  `budget.*`, with explicit plural forms for Russian), and only the data stays as it is: the model
  name, the frame size, the counters, the channel statuses. The onboarding provider combo, the search
  test line, the per-request toggle tooltip and the provider badge (`Tier A · OpenAI-compatible API ·
  API key`, which came from three English dicts in `provider_info`) had the same hole and are
  translated too; a family or auth id the catalogue does not know yet falls back to its words instead
  of a raw key, and a test walks every provider file so a new one cannot ship an untranslated badge.
  The dead provider-badge catalogue key went with it. Two
  consequences worth naming: the budget-exhausted sentence is now translated, so the typed pause is
  recognised by the `BudgetExceeded`/`PipelineBudgetSpent` class and by a wrapper's cause, never by
  the English word `budget` it used to contain — a text match would have turned a spent budget into
  a generic provider pause in Spanish, Portuguese and Russian; and `tests/test_i18n.py` now flags the
  constant fragments of an f-string handed to a Qt text call, which is the hole the source gate could
  not see, so the next `setText(f"search: {detail}")` fails the suite instead of shipping. The dead
  `ask.done` key is gone. Closes #13.
- **An `ask`-policy MCP tool can be approved, and a coaching tick never approves one.** Every MCP
  tool starts at `ask`, which is the posture the contract asks for — and there was no way to say
  yes: the pipeline built its `MCPManager` without an approver, so each call was refused before it
  ran and the only way to use a tool was to set it to `auto`. The window now supplies the answer
  (`MainWindow.approve_tool`): the ask thread posts the request to the interface thread and waits,
  the dialog names the server, the tool and the arguments it is about to receive — redacted with the
  same rules as the log and truncated at 1200 characters — and `Do not run` is the default, so a
  stray Enter refuses. A coaching tick is not a user turn: it may search and read memory, and the
  approver is bypassed for every mode but `ask`, so the advice is produced without the tool and the
  notes say so. A dialog nobody answers is a refusal after two minutes, never a hung request.
  Closing the window now also stops the MCP servers the pipeline started, which used to survive as
  orphan child processes. Closes #27 and the *MCP client / default posture* clause.

### Added

- **The footage helpers can be started from a session-less shell, so the live pass no longer
  needs a person at the desktop.** `scripts/footage-live-linux.sh` and
  `scripts/footage-live-win.ps1` open one video window on a real desktop, and they must run
  inside the logged-in session — an SSH login has no `DISPLAY` on Linux and lands in session 0
  on Windows. Refusing was right, but it made this the one harness pair no session-less caller
  could start, while `probe-remote-*` and `visual-remote-*` had already solved exactly that.
  `--session` / `-Session` now hands the pass to the desktop the same way they do —
  `loginctl` + `systemd-run --user --scope` on Linux, a one-shot `schtasks /it` task on Windows —
  and reads the verdict back from `<out>/session.rc` and `<out>/session.log`, with the same
  `0`/`3`/`1` codes and the same enumerated PENDING reasons. Exactly one window is still opened:
  the re-launched pass carries `COACHHUD_FOOTAGE_IN_SESSION=1`, so it cannot hand itself over
  twice, and the Windows task and its payload are deleted on every path. The payload
  interpolates nothing — every value crosses as environment or as a PowerShell literal — so a
  path with a space or a quote stays one argument. Four Linux tests drive the handoff for real
  behind a stub `logind` and a stub scope, plus two contract tests for the Windows half. Closes
  #78.

- **The replay corpus has its first real recording, so the loop runs on footage and not only on
  synthetic frames.** `replay-corpus/` was empty, which meant every `coach-replay.py` run ended
  `PENDING (no footage available)` and a regression in capture, prompting or the advisory policy had
  nothing real to show itself against. The racing entry is a `Project CARS` pit-box and qualifying
  trailer published under CC BY 3.0: 120 s of cockpit view with a dense telemetry HUD (RPM, gear,
  speed, championship position 20/22, four tyre-pressure discs) followed by the `PIT BOX` menu with a
  full standings table and a weather panel, extracted to 60 PNG at 0.5 fps. Both the source and the
  extracted sequence carry a SHA256 in `meta.json`, and the licence line is copied verbatim from the
  MediaWiki API, so a reused clip always says whose it is. The run is green on the project host —
  `replay: 60 frame(s) at 0.5 fps (120.0s of footage), 60 tick(s)`, one advisory, zero repeats, zero
  duplicates suppressed — and the corpus itself stays local: gitignored, never committed, never
  attached to an issue. The docs page now documents the cheaper `curl` + `ffmpeg` acquisition route
  next to the `yt-dlp` one. Closes #68 for the first genre; five remain tracked there.

- **Level 3 now drives the widgets, not only the renderer, in the same round on the host.** The
  visual gate draws fixed sample content, so a control that lost its handler renders perfectly and
  the desktop run still says PASS. `scripts/visual-remote-linux.sh --walk` and
  `scripts/visual-remote-win.sh --walk` append `scripts/qa-walk.py --display` to the payload that
  already runs inside the logged-in session — the same `systemd-run --user --scope` on Linux, the
  same one-shot `schtasks` task on Windows — so one connection to a dual-boot host answers both
  questions: the pixels it renders and the widgets it drives. The renderer's exit code is captured
  before the walk starts and stays the payload's contract, and a walk that does not exit `0` fails
  the round naming the step, so a green walk can never mask a red render. `walk.json` and one
  screenshot per step come back into `artifacts/qa/remote-<os>-<timestamp>/`; `--walk --binary` is
  refused locally because a packaged build ships no `scripts/` tree. Closes #70.
- **The coach now reads what the frame shows, not only how much of it moved.** `{{observation}}`
  said out loud that the app did not extract any text, so every tick started from a percentage of
  changed pixels and the coach could not tell that the quest log it was looking at was the same one
  it had read two minutes earlier. The vision model — the one already reading the pixels, so no OCR
  dependency and nothing extra leaves the machine — now begins its reply with one machine-readable
  line, `<<<SEEN scene="quest log" text="Find the smith; 0/3 wolves killed">>>`. The pipeline splits
  it off once (`pipeline/seen.py`, tolerant of an unquoted or badly closed line, capped so a reply
  cannot grow the window), so the fingerprint, the dedupe, the learned-fact checks, the channels,
  the history and the memory write all see exactly the advice the player reads, while the scene
  label and the visible text are stored on that frame's slot in the rolling window. The next tick
  therefore carries "the same quest log entry is still open" and "the boss is still at 40%" in
  `{{observation}}` and in `{{recent}}`, and a model that forgets the line gets a window that says
  so instead of inventing a reading. Closes #66 and the visible-text clause of *Continuous
  coaching*.
- **Windows sees the GPU it is actually running on, AMD and Intel included.** Device enumeration on
  Windows read `nvidia-smi`, which only exists where an NVIDIA driver does: a Radeon or an iGPU was
  invisible, the report said "no GPU detected", and the backend table offered the CPU build on a
  machine with a Radeon RX 7800 XT in it. The list now comes from DXGI through `ctypes`
  (`CreateDXGIFactory1` → `EnumAdapters1` → `GetDesc1`, read-only and unelevated) and `nvidia-smi`
  stays as the source for *free* VRAM, which DXGI does not publish and which only NVIDIA reports: the
  two are merged, so a mixed machine lists both cards and recommends `cuda`. The vendor token comes
  from the PCI ID, not from the adapter name, so an OEM or localised string cannot break the lookup.
  A card whose free VRAM nobody reports is listed with its capacity and an explicit "free VRAM
  unknown" instead of a zero — a zero read as "full" and excluded every model on an AMD machine — and
  the report says which number came from where. Closes #60 and the enumeration clause of *Bundled
  llama.cpp / Hardware policy*.

## [1.29.0] - 2026-12-16

### Added

- **A channel can be kept quiet for the coach while staying on for the player.** The delivery
  section could switch a channel off entirely, so a voice that was pleasant for the player's own
  questions had to be silenced for the pushed advice too. `delivery.coach_muted` names the
  channels the loop's advice skips: the channel stays active, an ask still reaches it, and the
  router reports the skip as `muted for the coach` instead of hiding it. The list is a checklist on
  the *Triggers* page next to the continuous switch, written by the same `ChannelList` control as
  the active channels, and an unknown channel name is a validation error like any other. The
  scripted walkthrough drives the box, saves it and asserts the channel is still enabled, and the
  file is written. Closes the mute-per-channel clause of *Delivery* and M7.
- **The optional accelerator now exists on Linux.** `create_hotkey_backend()` returned the null
  backend off Windows, so a Linux user had no system-wide hotkey and no way to know whether one
  could exist, and the refusal still promised an in-app shortcut "with the GUI" that had already
  arrived. There are now two backends: `X11HotkeyBackend` takes the grab with `XGrabKey` on the
  root window through `ctypes` — one grab per CapsLock/NumLock variant so a lock key does not
  disarm it, released and the display closed on exit, and an `XSetErrorHandler` trap so another
  program owning the combination is a sentence instead of the process-abort the default Xlib
  handler performs — and `PortalHotkeyBackend` asks the desktop through
  `org.freedesktop.portal.GlobalShortcuts` with `dbus-next`, listening for `Activated` instead of
  grabbing anything itself. A Wayland session never falls back to the X11 grab: an XWayland grab
  only sees keys while an X11 client has focus, so a desktop without the portal gets a typed
  reason naming the package that provides it, in the *Triggers* page and in `--triggers`. *Ask
  now* keeps working when nothing binds. Closes #42.
- **The voice starts with the first sentence.** The spoken form was handed to the backend as one
  block, so a two-sentence advice began talking only after the last word had been prepared. The
  channel now receives it one sentence at a time (`spoken_sentences`), the first starts while the
  rest is still pending, and a new answer, a stop or a mute abandons the remaining sentences
  between two of them. The spoken text is unchanged — the pieces join back to exactly the capped
  spoken form. Closes #33.
- **The probe allowlist and its consent are controls.** `capture.probe_allowlist` could only be
  edited by hand in `config.toml`, and the consent could only ever be turned *on* — in memory, so
  the next start asked again while the documentation said the page had stored it. The Window page
  now lists the allowlist with **Add** / **Remove selected**, refuses a path or a wildcard where it
  is typed, shows the consent as a state and writes both keys the moment they change, with
  **Withdraw consent** in one click. A hand-written allowlist goes through the same rule, and one
  that survives with no usable entry stays a filter that offers nothing instead of widening to
  every window. Closes #14.
- **`llamacpp.binary.update` drives a real update.** The policy was stored and never acted on.
  `--llamacpp update` now opens with a check — it compares the published build with the one on
  disk, prints the answer and exits `3` when the build is already current — and the Local model page
  gains **Check for updates**, a **Download the update** button that appears only when an offer is
  due, and **Roll back** to the build that was current before the last install. `off` makes no
  check and says so, `notify` stops at the sentence, `auto` installs by itself but never while a
  `llama-server` is running. Closes #44.

## [1.28.0] - 2026-12-16

### Added

- **Privacy masks you draw with the mouse.** The Capture page shows the last frame and a drag
  turns into a region, stored as fractions of the frame and applied by the capture factory before
  the preview, the change detector or a request sees the pixels. `--doctor` reports how many
  masks it will apply. Closes #58.
- **`triggers.stop_hotkey`.** An optional accelerator silences the voice from behind the game,
  through the same trigger controller as the ask hotkey, with the state line saying so.
  Closes #36.
- **Corrections from the ask box.** The same actions the history panel offers (mine / enemy /
  neutral / ignore) sit beside the question field and bind to the last advisory, so a wrong
  ownership is corrected without opening the panel or pausing the coach. Both paths write the
  same scoped fact through `coachhud/memory/correction.py`. Closes #77.
- **The first run gives search a backend.** The built-in tools step now prints the state the
  app will really report — off, `needs setup` with the reason, or ready with the provider that
  answers — and **Configure SearXNG** opens one URL field plus a **Test** button in place. The
  typed address is stored at finish, so the first ask already searches. Closes #61.

### Fixed

- A correction on a multi-word subject ("the four minions") never suppressed the advice that
  repeated it: the matcher looked for the slugged key in prose. It now compares words.
- The MaskCanvas named two colours directly instead of the theme tokens, which the theme gate
  forbids; the fill is the theme background at 175/255 and the border is the error token.
- The Qt `.ts`/`.qm` catalogues were stale in every locale, so `translator.describe()` reported
  strings as missing that the JSON catalogues already carried.

## [1.27.0] - 2026-12-16

### Added

- **The voice can be auditioned before you rely on it.** The Voice tab has **Say this**, which reads
  one sample sentence through the same channel the answers use — same backend, same resolved voice,
  same rate and volume, same queue — so `Stop speaking` silences it and a real answer replaces it
  exactly like a second answer. The sample is written in the language the voice will read
  (`app.answer_language`), and a refused speech says why in one line instead of leaving the button
  looking broken.
- **`coachhud --profiles` and `coachhud --profiles rename <old> <new>`.** The game namespace *is* the
  profile id, so a rename made by hand — editing `[profiles.*]` or `--set` — leaves the memory and
  the learned facts under an id nothing reads again. The command lists every profile with the
  namespace it owns, and renames one while moving its knowledge to the new id in the same step. The
  Profiles page and the command share one function (`coachhud/memory/knowledge.py`), so a rename has
  one route.

### Fixed

- **A usage error is an error, never a fourth exit code.** `argparse` answers `2` on its own, which
  swallowed the project's `0`/`1`/`3` vocabulary: a caller had to know that one failure was spelled
  differently from the others. `coachhud/cli.py` remaps it to `1`, every harness script follows, and
  `tests/test_exit_codes.py` fails if a literal fourth code comes back.

### Testing

- **A source-level string gate.** No widget text, tooltip, title or placeholder may be a prose
  literal, and every key the code asks for must exist in the English catalogue — read from the AST,
  so the gate is not fooled by a comment.
- **The manual pass is tracked.** `tests/qa/manual.yaml` records the seven things a runner cannot
  prove (DPI, an overlay over a real window, audible speech, portal consent, a screen reader, the
  minimum window size, real gameplay cadence), each with a state and — unless it passes — the reason
  verbatim, so an outstanding item stays visible as outstanding.
- **`docs/qa/index.md`** (with its Italian twin) maps every layer of proof, the capability ledger and
  how to read a CI run.

## [1.26.0] - 2026-12-16

### Fixed

- **A game's memory belongs to its profile, not to the name typed in it.** The durable collection
  and the learned facts were keyed by the game's *display name*, so two profiles of one title —
  "Path of Exile 2 — melee" and "Path of Exile 2 — caster" — shared every correction, and editing
  the name orphaned what the coach had learned. The namespace is now the profile id, exactly as the
  blueprint's `game:<profile-id>` says, and the name is only a label. Renaming a profile moves its
  notes and its facts to the new key with one line in the log instead of leaving them behind.
- **One naming for collections.** `memory.collections` shipped `["global", "profile"]`, the legacy
  `profile:<name>` key the blueprint retired: the recalled set is now `global`, `game` and
  `session`. A configuration written by an older release is migrated on load (weights included),
  `profile` is still accepted as an alias wherever a collection is named so an old script or export
  keeps working, and nothing writes the old key again. Entries stored under `profile:<name>` or
  under `game:<game-name>` are adopted into `game:<profile-id>` the first time the store opens, at
  no cost when there is nothing to move. The memory browser's `session` filter now selects this
  sitting instead of an empty collection named "session".
- **`--learned --game` names a profile id, and only a real one.** The flag used to switch the
  namespace by typing a game name, which is no longer a namespace at all: it now takes the profile
  id, says which ids exist when it is given something else, and exits `1` instead of printing
  another profile's facts under the wrong label.
- **Only the entries the player taught are injected unconditionally.** The game collection also
  holds ordinary notes an explicit write lands in, so `teachings()` filters on the recorded kind
  instead of treating every row there as ground truth; the rest is still recalled by similarity.

## [1.25.0] - 2026-12-16

### Added

- **Redaction regions: a chat, a webcam or a name tag never reaches the model.** `capture.redaction`
  is a list of rectangles, each written as `left,top,width,height` in fractions of the frame, and
  the capture factory paints them over on the frame the moment it is grabbed. The preview, the
  change detector, the coaching tick and the request therefore all see the same masked pixels,
  and the original never leaves the grabber. Fractions rather than pixels keep the mask in place
  across a resize, a DPI change and the downscale; the mask lives in memory and is never written
  to disk. A malformed entry is logged and skipped, never guessed. The drawing UI is the remaining
  slice, tracked in #58; the capability inventory lists it as `partial`.

- **Footage on a real desktop: one video window, and the coach watching it.** The live pass
  needed a real title installed and a person at the machine; the replay proved the loop but never
  touched a capture path. `scripts/footage-live-linux.sh` and `scripts/footage-live-win.ps1` close
  that gap: they start one declared player (`mpv`, `vlc` or `ffplay`) on a file or an `http(s)`
  URL the operator provides, loop it so the screen keeps moving, ask the product's own enumeration
  whether the window is attachable, and start CoachHUD so the operator attaches it from the
  picker. They are the last pair of the harness carve-out, so they open one window and nothing
  else: no game, no store or launcher URI, no browser, no download — and the window is stopped on
  every exit path, a signal included, so the desktop is left as it was found. The Linux pair is
  proved against a stub player (started once, with the file, gone afterwards, nothing fetched), the
  PowerShell pair on its contract, and the capability inventory carries both.

- **Every advisory now carries a short id.** A stored advice had none, so a correction could only
  name it by a timestamp and a truncated sentence. The id is the fingerprint the coaching loop
  already computes for dedupe — the same `#<id>` the prompt prints in `{{advice_history}}` — so one
  token names one advisory in all four places it appears: the History row shows it, the request log
  records it as `advice_id`, and the learned fact stores `advice #3f9a1c2b` as its evidence. A
  history file written before the id existed still corrects normally, on the timestamp and text.

### Fixed

- **A package that cannot be installed without a password is PENDING, not an error.**
  `scripts/system-deps.sh --install` printed `PENDING` and exited 1, which reads as a broken
  machine instead of an action deferred; it now exits 3, the project-wide "skipped, reason on
  stderr" code the brief names for exactly this path. The page says so in both languages.
- **The harness carve-out is a closed list, not a side effect.** `check-hygiene.py` allowed the
  PowerShell launcher cmdlet in two build scripts and flagged it in the probe and visual helpers the brief
  explicitly permits, so the rule described a different project than the tree. It now scopes the
  window-opening primitives to the six harness prefixes and flags them everywhere else — the app
  included — while a store or launcher URI is a violation even inside the carve-out, and
  cmd.exe's `start` with an empty title is recognised at all.

- **`--coach` no longer reports footage it never had.** The headless run is fed by the synthetic
  grabber, but its summary reused the replay line and printed "0 frame(s) at 1 fps (0.0s of
  footage)" next to the real tick count — which reads as a grabber that returned nothing. The
  report carries the kind of source it ran from, so `--coach` says `coach: N tick(s) on the
  synthetic grabber` and the recording path keeps its frames, fps and footage duration.

- **The window picker no longer offers CoachHUD its own windows.** Attaching the app to itself
  fed the overlay back into the model and produced advice about advice. The rule now has one home
  (`capture.identity.is_own_window`, which the capture probe re-exports) and three callers — the
  picker, the `--list-windows` listing and the probe's candidate list — so they cannot disagree.
  Both lists name the count ("1 window hidden: this app") instead of omitting the window silently.
  The new strings ship in every Tier 1 locale.

- **A rejected advice stays rejected.** "Ignore this advice" stored a fact nothing read, so the
  same sentence returned as soon as the dedupe fingerprint expired. The pipeline now asks the fact
  store before delivering and suppresses the advice with a note naming the fact; the History row
  prints *corrected* for the advice the player judged, read from the same store, so the badge and
  the suppression cannot disagree. The rejection is scoped to the game and survives a restart.

## [1.24.0] - 2026-12-16

### Added

- **The correction has a face: History corrects, the Learned panel shows.** The overlay is
  click-through by contract, so a correction needed somewhere input is allowed and the facts the
  prompt carries needed to be visible. The History panel now has a correction row under the stored
  advice — name the entities, pick *this game* or *this session*, press Mine / Enemy / Neutral, or
  *Ignore this advice*, which records that the advice itself was wrong (not `unknown`, which means
  the tracker could not tell). Every correction becomes a `user-corrected` fact with the advisory as
  its evidence, so the next tick is checked against it. Under the Learning switches, "What the coach
  learned" lists every fact with its source and its age, edits a value, forgets one fact, forgets a
  session or a game, and exports or imports the set. Both screens share one fact store per window, so
  a correction appears without a restart. The walkthrough gained `shell.learning` and drives both
  with synthesized mouse events.

- **A frozen-defaults gate.** `tests/fixtures/config-defaults.toml` is the factory tree byte for
  byte, and `tests/test_config.py` compares against it, so changing a default is now a deliberate
  line in a reviewed diff instead of a side effect. The defaults the contract names by hand —
  coaching armed on every profile, web search and memory on, `autocapture` on, MCP off, learning
  on with `session_persist = false`, `coachhud-dark` — are asserted directly as well, so the
  snapshot cannot bless a wrong value on its own.

### Fixed

- **The default frame is 1920 wide, because the frame is the evidence.** `capture.max_width`
  shipped at 1280: on a 2560x1440 session the quest tracker arrived as shapes and the bundled
  model answered "check the screen for the current objective", while the same question at 1920
  read the five quest names and their steps. The cap is now one constant
  (`capture.grabbers.DEFAULT_MAX_WIDTH`) that the schema, the portal, the replay backend, the
  factory and the probe all share instead of five literals, it never upscales, and
  docs/capture/index states the token-versus-legibility trade with the measurement behind it.

- **The docs gate mistook a Python constant for a configuration key.** Naming
  `capture.grabbers.DEFAULT_MAX_WIDTH` in the changelog starts with a real section and made
  `docs-check.py` report an invented key, so the gate was red on main. A token whose leading
  segments name a module inside the package is now recognised as a code reference; an invented key
  still fails.

## [1.23.0] - 2026-12-16

### Added

- **Learned facts, the coach's memory of what it is looking at.** A correction is no longer a
  memory note waiting to be similar to a question: it is a fact with a scope (`game` or `session`),
  a source (`user-corrected` or `observed-by-app`), an age and a weight, stored in its own
  `learning.db` next to the memory database so it survives the memory backend being off.
  `coachhud/memory/facts.py` owns the rules: one current value per subject, redaction before every
  write, a per-game cap, a session TTL, `learning.session_persist = false` by default so a session
  leaves no trace, forget one / a scope / everything, and export and import JSON.
- **`{{learned}}`, a prompt variable of its own.** The strongest facts ride in their own block with
  their scope, source and age, next to `{{memory}}`, and the shipped prompt states the three rules
  the product stands on: the learned facts are authoritative, `unknown` ownership is not `enemy`,
  and repeating a mistake about an entity already learned is a failure.
- **The contradiction rule, in the pipeline.** An advice that names a subject the player or the
  tracker established as `mine` or `neutral` and talks about it as an enemy is suppressed before any
  channel sees it: nothing is delivered, spoken, recorded or remembered, and the reason is in the
  notes and the request log. `unknown` never triggers it.
- **`coachhud --learned [--game <name>]`** prints every fact with its scope, source and age, and
  `--doctor` gained a learning line that reports the counts without creating a store on a machine
  that never corrected anything.
- The learning settings (`learning.enabled`, `game_fact_cap`, `session_ttl_days`,
  `session_persist`, `prompt_facts`, `correction_prompts`, `db_path`) are rendered on the coaching
  screen by the schema-driven form, so none of them is a file-only switch.

### Changed

- **Teach the coach** writes the learned fact first and the memory note second. A correction now
  works with the memory backend switched off — the sentence says which of the two happened instead
  of refusing the correction.
- `docs/learning/` (EN and IT) explains the two scopes, the two sources, the prompt block, the
  contradiction rule, the settings and how to forget; the memory page points at it.
- The capability inventory splits learning into four entries — the facts, the correction rule,
  forgetting, and the no-cross-game-leak guarantee — each `works` with the tests that prove it;
  the "What the coach learned" panel and the correction action on a past advisory stay `missing`
  under issue #71.

## [1.22.0] - 2026-12-16

### Added

- **The prompt now says which entry point it is answering, and what the coach saw before.**
  `{{mode}}` is `coach` for an advisory the loop pushed and `ask` when you typed a question, so
  one template serves both paths without pretending a tick is a question. Two blocks carry the
  continuity the coaching loop promises: `{{observation}}` (this frame — size, change signal, how
  long the screen has been still, and the honest note that the app does not read text out of the
  frame yet) and `{{recent}}` (the bounded window of earlier observations in this sitting).
  `{{advice_history}}` carries the advice already given with its age and fingerprint, next to the
  conversation history. The default prompt states the coaching rules — the coach advises and the
  player acts, it builds on the advice already given, and a tick with nothing actionable answers
  with the single word `SKIP` — and a test asserts all three rather than trusting the file.
- **A silent tick really is silent.** A coaching answer that is only the `SKIP` token is not
  delivered, not spoken, not written to the history and not remembered; it is reported in the log
  and counted apart from a suppressed duplicate. An ask is never silenced: the player asked.
- **The history says who started the answer.** Every record now stores its `mode`, and the panel
  marks an entry as *Coach advice* or *You asked*: a pushed advisory no longer replays the loop's
  internal question in the row, and a record from an older build simply carries no label.

## [1.21.1] - 2026-12-16

### Fixed

- **A model that cannot see the screen is never activated, and it never drops a frame in
  silence.** The vision state of the model that is about to answer is now resolved in one
  place — `provider.vision` when stated, the catalog preset of the selected model, then the
  provider capability — and `create()` refuses a `vision = no` model with a typed error that
  names the fix. The picker lists such an entry with its reason and writes nothing when it is
  chosen, the provider page refuses to save it, the pipeline no longer posts a "the frame is
  not sent" note and answers anyway, and the coach shows `needs setup` instead of retrying.
- **The offline `echo` provider declares vision**, like every other fake: the vision
  requirement is validated on real providers, never on the path that proves the loop.
- **The model search lists text-only repositories read-only instead of hiding them behind a
  switch.** There is no hatch for a model that cannot see: the row is always shown with `no
  mmproj` and the reason, and `--llamacpp search` prints them as `listed read-only`.
- The first-run local-model step no longer calls the default Ornith entry "text-only": it
  states that vision is required and that the quant is downloaded with its projector.
- **A toast paints its surface from the theme tokens instead of waiting for the style
  engine.** The popup is translucent, so Qt skipped a stylesheet background until the
  sheet had been resolved; a render taken in that window came back fully transparent,
  which over a bright scene is unreadable text. The rounded rectangle and its border are
  drawn from the same tokens, and a test takes the render once, with no event-loop turn.

## [1.21.0] - 2026-12-15

### Added

- **The coaching loop has a policy now, not just a timer.** Every tick captures one frame,
  downscales it and compares it with the previous one; under `triggers.change_threshold` the
  screen counts as static and the coach stays quiet. The first frames only warm the window, a
  cooldown (`triggers.advice_min_gap_s`, 45 s) plus per-minute, per-hour and frames-per-minute
  ceilings keep it from becoming a commentator, and an advice identical to a recent one is
  suppressed by fingerprint before it reaches any channel, the history or memory. The same
  captured frame goes to the model, so a tick grabs the window once, never twice.
- **Typed pauses with a visible reason.** `user paused`, `target lost or minimised`,
  `exclusive fullscreen`, `provider unreachable (retrying in Ns)`, `budget exhausted`,
  `safe-mode`, `model unloaded` and `needs setup` are states the indicator paints, and a
  provider failure backs off and resumes alone instead of stopping the loop. A pause is
  remembered per profile (`triggers.paused_profiles`) and survives a restart.
- The indicator reports `armed / observing / thinking / advising / paused`, with the change
  signal, the advice count and the suppressed and dropped counters; the replay harness counts
  suppressed duplicates in `report.json`.

### Changed

- The shipped cadence is 4 s with no ask cap (`triggers.continuous_max_asks = 0`): only the
  player or a typed pause ends the coach. `triggers.continuous_stop_on_error` defaults to
  `false`, because an unreachable provider is a pause with backoff.
- The synthetic `fake` grabber animates a marker so the loop has a real change signal; it stays
  static unless asked, which keeps the self-test's determinism check.

### Fixed

- The docs claimed `online` profiles force the coach off and that a run stops after 20 asks;
  the code, the contract and the pages now agree that both contexts keep it armed and that the
  cap is opt-in.

## [1.20.2] - 2026-12-15

### Fixed

- **The live capture probe could never pass on a scaled desktop** — and this release carries it,
  because v1.20.1 was tagged while the changelog still held the bump placeholder, so
  `release-notes.py` refused to publish it (the guard doing its job) and that tag has no release.
  The probe rejected a real Windows frame because the client rectangle is reported in physical
  pixels and the capture came back two pixels wider at 125% DPI (1908px window, 1910px frame) —
  rounding, not a capture of the window frame. The width tolerance is now 0.2% with a 2px floor,
  while the aspect check, the size cap and the blank-frame check keep their teeth: the 8-16px
  window frame still fails. Two tests pin both sides, and the probe reports `PASS (window: ...)`
  on a real Windows desktop again.

## [1.20.1] - 2026-12-15

### Fixed

- **The live capture probe could never pass on a scaled desktop.** The probe rejected a real
  Windows frame because the client rectangle is reported in physical pixels and the capture
  came back two pixels wider at 125% DPI (1908px window, 1910px frame) — rounding, not a
  capture of the window frame. The width tolerance is now 0.2% with a 2px floor, while the
  aspect check, the size cap and the blank-frame check keep their teeth: the 8-16px window
  frame still fails. Two tests pin both sides, and the probe reports `PASS (window: ...)` on a
  real Windows desktop again.

## [1.20.0] - 2026-12-15

### Added

- **The coaching loop can be replayed on recorded footage.** `coachhud --replay <frames-dir>`
  and `scripts/coach-replay.py --frames <dir>` play a recording — a gameplay video extracted to
  PNG, a screen recording, a folder of stills, a `replay-corpus/<genre>/<slug>/` entry — through
  the **real** loop: same pipeline, same prompt, same scheduler. Only the process boundary
  changes (a recording instead of a window, a counter instead of a timer, the offline `echo`
  provider), so a run is deterministic, needs no display and reaches no network. Each run writes
  `advice.jsonl` with the frame, the advice, its fingerprint, the advice it repeats when it
  repeats one, the latency and the **full prompt**, plus `report.json` with the continuity and
  repeat counts — so "the second advice built on the first" is an assertion, not an impression.
  `coachhud --coach --ticks N` ticks the same loop against the synthetic grabber. Exit codes
  follow the project convention (0 pass, 3 PENDING with `no footage available`, 1 failure).
  `replay-corpus/` is gitignored local test data, never committed and never purged.

### Changed

- **The default palette is the one the blueprint names.** `coachhud-dark` carries the dark Visual
  Studio blue token set (background `#1E1E1E`, accent `#007ACC`, …); the retired
  `visual-studio-dark` is no longer a theme file, and both the schema migration and a loader
  alias rewrite it wherever a configuration still names it, with a one-line notice.

### Fixed

- **Two coaching ticks now share one memory.** The prompt's ``{{history}}`` block was filled only
  by the `history` delivery channel, which ships off: with the factory channels two advisories
  thirty seconds apart each saw a coach with no past, so the second could not build on the first.
  The pipeline now records every turn itself (the channel stays the writer when it is enabled, so
  nothing is stored twice), which is what makes the continuity real for the window, `--ask`, a
  coaching tick and the replay harness alike.

## [1.19.0] - 2026-12-15

### Added

- **A live vision check on a real screenshot.** `--doctor --live --vision --frame <path>` sends a
  picture you took — a quest tracker, an inventory, a frame exported from a video you own — through
  the **shipped coach prompt**, not through a synthetic frame: same prompt, same variables, same
  image path as the app. `--expect <text>` turns the answer into an assertion (`PASS` only when the
  text is in it); without it the answer is printed and the line is `WARN`, because nothing was
  asserted. `--frame` is repeatable. `FileGrabber` is the read-only backend behind it: it decodes
  one file and writes nothing. The app still never downloads media and never writes a frame.
- **The coach learns from the session, per game.** Two collections are now intrinsic and read
  first on every ask: `game:<game>` holds the lessons the player taught, `session:<profile>:<run>`
  holds the advice the coach already gave in this sitting. A lesson is written from **Teach the
  coach** under the answer ("those four minions are mine, stop telling me to kill them"), survives
  restarts, is deduplicated and redacted like any other entry, and is injected every time instead
  of waiting to be similar enough to the question — the minion case is exactly the one similarity
  search misses. `memory.autocapture` now writes to the sitting's collection, so last run's advice
  no longer piles up in the long-term one. Memory off is reported when you try to teach, never a
  silent drop.

### Changed

- **The coach runs by default, on every profile.** `triggers.continuous_enabled` now ships as
  `true`, and the window arms the loop by itself as soon as a window is attached. It is the
  product: the app watches the attached window and keeps telling you the next thing to do, while
  the question box on the first screen stays optional. One button — *Stop the coach*, on the first
  screen or on *Triggers* — silences it, and the stop is remembered, so attaching another window
  does not start talking again.
- **An `online` profile no longer switches the coach off.** It runs the same loop and shows the
  risk warning instead of refusing: the player owns the decision, the app still only reads pixels,
  and the game's terms remain the player's responsibility. Safe mode still stops the loop.

### Fixed

- **The coach stopped repeating itself.** Each tick asked the question you typed, and the prompt
  replayed the last four question/answer pairs, so a second tick fed the model its own previous
  answer and it paraphrased it forever. The loop now asks a coaching question ("look at the screen
  now, give the single next thing, build on the advice already given"), the coaching question is
  dropped from the history block while its advice is kept, and the shipped prompt tells the model
  to name the checkpoint instead of restating the plan when the screen has not changed.

## [1.18.0] - 2026-12-15

### Added

- **A visible recording indicator for the memory write.** `memory.autocapture` promises a
  transient sign while an answer is stored, and now the main window shows one: a pill that says
  "recording" while the store is called, then "remembered" (or the exact reason the write
  failed) for a few seconds. It reads the same structured write the answer carries, so the pill
  and the log note cannot disagree, and it stays dark when memory or autocapture is off for the
  request. Display-only, no extra write, no extra prompt text.
- **The cards pick the llama.cpp build, and an NVIDIA card gets a choice.** One table decides it:
  NVIDIA offers CUDA (the default) and Vulkan, an AMD or Intel card offers Vulkan only, an Apple
  machine offers Metal, and a machine with no usable GPU ends on the CPU build. `llamacpp.backend`
  is a row on the Local model screen and a key on the command line and in the config file; `auto`
  means "whatever these cards want". A value the detected cards cannot run is replaced by the
  default and the reason is printed — by the CLI, by `--doctor` and under the row — instead of
  downloading a build that starts without a device. The answer comes from `resolve_backend()`, so
  the three call sites cannot disagree.
- **A CUDA build brings the runtime it does not contain.** The release publishes `cudart-…`
  archives separately; the installer pairs the right one with the build, takes its SHA256 from the
  same release metadata, verifies it before extraction and drops it flat beside `llama-server`.
  Without it the server started, listed no device and answered from the CPU while the status lines
  said "GPU". The installed build is also labelled from the asset that was really downloaded, so a
  Vulkan download can no longer land in a folder called `…-cpu`.
- Linux publishes a CUDA build after all (`llama-<tag>-bin-ubuntu-cuda-13.5-x64.tar.gz`), so the
  backend table is filled from the real release instead of from an assumption.
- `--llamacpp models add <repo>`, `models search <q>`, `models rm <id>`, plus `--llamacpp update`
  and the bare verbs, now work as documented: the words after the flag used to reach argparse as
  stray positionals and failed with `unrecognized arguments`.
- The server is pinned to its device by name (`--device Vulkan0`) and the weights are offloaded
  with `-ngl 99`, so a GPU that was enumerated but never used is now the GPU that runs the model.
- **The bundled model answers instead of thinking out loud.** `llamacpp.reasoning` (default `off`)
  reaches the server as `--reasoning off`. A reasoning-capable vision model used to spend the whole
  token budget in the chain of thought, so the panel showed a truncated "wait, let me reconsider…"
  transcript instead of advice; `auto` and `on` stay available, and `--llamacpp status` prints the
  mode in use.

### Changed

- The README and the site show a real session instead of a placeholder: the Ask page answering a
  quest-tracker question from a single-player Path of Exile 2 session with the bundled model, and
  the same answer on the panel and a toast drawn over the running game. No player name, no chat, no
  window title of anything private, no absolute path.

### Fixed

- **Search reports `needs setup` instead of failing twice per request.** A chain made only of
  keyless engines cannot answer — the public endpoint replies with a bot challenge — so it used to
  burn two queries and print two long failure notes under every answer. The state is now resolved
  as `needs setup`, in the badge, the ask and `--doctor`, and the answer is produced without the
  tool. One SearXNG instance or one keyed provider brings it back to `on`.
- The status line names the model, not the path it was loaded from: a bundled llama.cpp used to
  print the absolute GGUF path (home directory included) into the answer metadata.
- A packed render in one language asked the executable for the wrong flag. `--binary PATH --locale
  de-DE` appended `--locale de-DE`, which the CLI reads as the interface language, so the run
  rendered the whole matrix instead of one locale and quietly overrode the UI language. The
  renderer's flag is `--visual-locale`, the helpers spell it correctly for the executable and keep
  `--locale` for the checkout's script, and a dry-run test pins the two apart.

## [1.17.2] - 2026-12-15

### Fixed

- **A level 3 run against the packaged build passed the script's flags to the executable.**
  `--binary PATH` sent `<binary> --visual-check --display --out DIR`, which is how
  `scripts/visual-check.py` is called: the executable takes `--visual-display`/`--visual-out` and
  answered `unrecognized arguments`, so the payload exited 2 and the run reported
  `PENDING (dump failed (exit 2))`. The two flags now match the front door being used, a live
  Windows run was the only thing that could catch it, and the Windows level 3 from the released
  `CoachHUD.exe` renders all 64 images.
- The profiles list no longer elides its columns on a real desktop. `Single-player` became
  `Single-…` in a Windows window while the offscreen render fitted it, and re-measuring did not
  help because the size hint the list was trusting leaves out the padding the theme draws inside
  a cell: the hint said the text fitted by seven pixels and the cell needed eight. The three
  sections now share the table's width instead of hugging their content, and each row carries a
  tooltip, so the text survives any font, DPI or language.
- A pytest run that collects no test no longer accuses the suite of writing into the user's
  directories. `tests/conftest.py` took its "the real folders are untouched" baseline inside the
  session fixture, so a mistyped path, a `-k` that selected nothing or `--collect-only` compared
  against an empty snapshot and reported every real file as changed; the baseline is taken when
  the file is imported.

## [1.17.1] - 2026-12-15

### Changed

- `coachhud --doctor` resolves the overlay and popup themes on its `delivery` line, so a panel that
  is unreadable over a bright scene can be diagnosed without opening the window: the line says
  `panel theme: <id>`, `toast theme: <id>`, or that the surface follows `app.theme`, and repeats the
  fallback reason when a stored id no longer exists.

## [1.17.0] - 2026-12-15

### Added

- **The packaged build can render the surfaces, so the release artifact is checked the same way as
  the checkout.** The renderer used to live in `scripts/visual-check.py`, which a frozen
  `CoachHUD.exe` does not ship: the only way to look at a real build was to run the whole gate on
  the checkout and hope the two agreed. It now lives in `coachhud/visual/gate.py`, the script stays
  as a thin shim that adds the checkout to `sys.path`, and `coachhud --visual-check` renders
  offscreen from the binary itself, with `--visual-display`, `--visual-out` and `--visual-locale`
  as its flags. `scripts/visual-remote-win.sh` and `scripts/visual-remote-linux.sh` gained
  `--binary PATH`: the interactive-session payload then runs `<binary> --visual-check --display`
  instead of the venv, a path that is not executable is a setup error and not PENDING, and a
  packaged build never rewrites a baseline because `--update-baseline` stays a checkout-only flag.

- **The overlay and the popups can each be themed on their own.** The theming page promised an
  overlay that "can be themed independently" while both surfaces read `app.theme`: over a bright
  scene the panel was the window palette, and nothing could change it without changing the window
  too. Two new keys — `delivery.panel_theme` and `delivery.toast_theme` — hold a theme id each, and
  an empty value follows `app.theme`, so the documented default is unchanged. Both are pickers on
  the Overlay and Popup tabs, listing the shipped themes, any user theme and one *Same as the app*
  row that clears the choice; choosing a surface theme that no longer exists falls back to the
  default and says why, exactly like `app.theme`. `coachhud --dump-theme` now prints the theme each
  surface resolves to after the tokens.

- **Game profiles have a screen and a footer switcher.** The five profile keys were reachable only
  through `--set` and a text editor. Settings → Profiles now lists every profile with its game, its
  `context` flag and which one is active, and creates, renames, removes and switches them; the
  footer of the main window carries the same switcher next to the state label. A switch saves the
  current page first, `default` stays undeletable and unrenamable, the active profile cannot be
  removed, and flipping a profile to `online` asks for confirmation before it disables continuous
  mode.

- **The model search offers vision models only, and only those that fit this machine.** The
  library screen used to list every GGUF hit with its size and let the user download one that could
  not see the screen or could not fit next to the game. `coachhud/llamacpp/policy.py`
  now judges every candidate before it is shown: it needs a GGUF, an `mmproj` projector, and an
  estimate (weights + projector + KV cache at the chosen context + buffers) that fits the free
  VRAM minus `llamacpp.vram_headroom_mb`; on a machine with no visible GPU the budget becomes the
  installed RAM minus a 4 GiB reserve, and the screen says plainly that inference will be slow. The
  table gained a verdict column and a column with the numbers behind it, every hidden entry keeps
  its reason, and the count of hidden entries is printed under the results. Two escape hatches,
  both off by default, bring them back — *show models that do not fit* and *show text-only
  models*. `coachhud --llamacpp search` applies the same policy through the same function, so the
  table and the command line cannot disagree, and the verdict card under the results compares the
  estimate with the budget it was judged against.

## [1.16.0] - 2026-12-15

### Added

- The bundled model unloads when it is idle, and one runtime owns the server.
  `llamacpp.idle_unload_s` and the per-entry override were documented and had a passing test while
  nothing in the application ever called `touch()` or `unload_if_idle()`: the weights stayed
  resident for as long as the window was open. Resolving the provider now touches the server, the
  window's two-second state tick stops it once the limit has passed, and the effective number is
  printed by `--llamacpp status` and `--doctor`. The same change gives the window a single
  `LocalRuntime`, shared by the bundled page, the ask and the idle tick: a second managed ask used
  to build a second `ServerManager` in the same process and was told that another CoachHUD server
  held the lock — by its own pid.
- `delivery.toast_monitor` places the toast stack. Every toast used `screens[0]`, so with the game
  on the second screen the popup appeared on the primary one, behind the game; the panel already
  honoured `delivery.panel_monitor`. An index that no longer exists falls back to the first screen.

### Changed

- **The panel click-through switch is gone, and the configuration schema is v3.** The overlay has
  always been `WindowTransparentForInput` — a panel that takes a click away from the game is what
  the fair-play rules forbid — so the setting was stored, shown in the Overlay tab and read by no
  build. Removing it is the honest fix; the v2→v3 migration drops the key so a
  configuration written by 1.15 keeps loading instead of failing as an unknown setting. The
  troubleshooting page no longer tells you to "re-enable" a switch that does not exist.
- The per-session budget is a hard stop. `provider.budget_tokens_per_session` was described as one
  and never enforced; `coachhud/providers/budget.py` now keeps the counters per provider, refuses
  the ask that would overrun the cap with the numbers and the two keys that raise it, records the
  spend of every completion including the tool loop, and reports the line in the status bar and in
  `--doctor`. `provider.budget_requests_per_session` (0 = unlimited) caps the requests the same way.

### Fixed

- An ask that hits the spent budget is refused before the request leaves the machine, the lock is
  released, and raising the cap in the Provider tab makes the next ask work without a restart.

## [1.15.1] - 2026-12-15

### Fixed

- A release page now says what the release contains. Every published page held nothing but
  `**Full Changelog**: …/compare/…`, because the workflow published with
  `generate_release_notes: true` while `CHANGELOG.md` collects versions by hand — with no pull
  requests, GitHub's generator had nothing to list. `scripts/release-notes.py X.Y.Z` renders the
  body from that version's CHANGELOG section and appends the compare link; `build.yml` writes it to
  `release-notes.md`, publishes with `body_path` and turns the generator off, and the job fails with
  exit 1 on a tag whose section is missing, still carries the `bump.py` placeholder, or lists no
  bullets. `scripts/docs-check.py` gained the matching `notes` check, so the placeholder now turns
  the `docs` step red before a tag exists, and `scripts/bump.py` writes that placeholder instead of
  `No user-facing changes.` — the phrase that made an empty release look intentional. All 25
  published pages from v0.1.0 to v1.15.0 were rewritten from the same source with
  `gh release edit --notes-file`, so the history reads as a history and not as a list of diff links.
  The guard compares bullets rather than substrings, because the first version of it refused this
  very release: the entry quotes the marker it removes.

## [1.15.0] - 2026-12-15

### Added

- The remote level-3 visual run can render one language. `scripts/visual-check.py --locale`
  existed, but neither remote helper could reach it, so a German or Russian layout was never
  seen on a real desktop — the run always rendered the whole matrix. Both
  `scripts/visual-remote-linux.sh` and `scripts/visual-remote-win.sh` now take `--locale CODE`
  and hand it to the renderer on the host, and the code is checked before anything is
  uploaded against the shipped catalogs through `coachhud.i18n` itself, so a typo is
  `unknown locale 'xx-XX' (shipped: …)`, exit 1, and never a `dump failed` produced by the
  host. Verified on the booted Linux host in the real GNOME Wayland session: `--locale de-DE`
  and `--locale ru-RU` each render 8 PNGs and report `PASS`, with the Russian interface
  legible and untruncated in
  `artifacts/visual/remote-linux-20261215-113544/ru-RU/main-window.png`.

- `scripts/build-remote.sh` has the three targets the project needs: `win`, `linux` and
  `auto`. Only `win` existed, so the Linux release artifact had no remote path and the one
  mode that matches a machine booted into a single OS at a time was missing. `linux` uploads
  a payload that adopts or creates the workspace, builds its own `.venv`, installs
  `-e ".[dev,packaging]"` there, runs `scripts/run_steps.py all`, `scripts/build-linux.sh`
  and the packaged `--doctor`, then collects `coachhud-linux-x64.tar.gz` with its
  `SHA256SUMS` into `dist/remote-linux-x64/`. `auto` probes both hosts, sequentially and with
  short timeouts: no host up is `SKIP: no host up`, exit 3, `REMOTE: pending`; both answering
  is `AMBIGUOUS`, exit 1, and nothing is chosen, because one machine cannot be booted twice.
  `--dry-run` renders either payload without uploading anything, which is what makes the
  shape testable offline. Verified end to end on the booted Linux host: the gate chain and
  the PyInstaller build ran there, the packaged `--doctor` answered `11 PASS, 3 WARN, 0 FAIL,
  3 SKIP`, and a 96 MB `coachhud-linux-x64.tar.gz` was collected with its checksum. The first
  real round also found a defect no dry run could: the payload was uploaded inside the
  checkout, and the hygiene step of the same run failed on it (`absolute home path`) — it now
  lives in `/tmp` on the host and is removed on every exit path.

## [1.14.0] - 2026-12-15

### Changed

- Memory keeps summaries for 30 days by default. `memory.ttl_days` was `0` — "keep
  forever" — and the write path only expired entries when the value was positive, so a
  collection grew until `memory.max_entries` evicted by age. The default is now `30`,
  which is what the product rules describe. An upgrade does **not** delete anything
  behind the user's back: every configuration written before this release carries
  `ttl_days = 0` whether or not anyone chose it, so the schema step from 1 to 2 fills in
  `30` together with the new `memory.ttl_confirmed = false`. While that flag is false
  nothing expires — the Memory tab shows how many entries are older than the limit, with
  a button that deletes exactly that number and records the choice, and `--doctor`
  reports the same count as a warning naming
  `coachhud --set memory.ttl_confirmed=true`. A fresh install and a configuration that
  already had a finite `ttl_days` are confirmed from the start, `ttl_days = 0` still means
  "keep forever", and `pending_expiry()`/`apply_expiry()` make the count and the deletion
  two separate, testable steps (`MemoryBackend.older_than` counts without removing, in
  both the SQLite and the Chroma backend).

- One chokepoint starts children, and the allowlist is the whole list. The architecture
  said `coachhud/security/spawn.py` was the only module allowed to import `subprocess`,
  but that module did not exist and five sites imported it directly — clipboard reads in
  `pipeline/context.py`, clipboard writes in `delivery/clipboard.py`, the system voice and
  the audio player in `delivery/tts.py`, and `llama-server` plus `nvidia-smi` in
  `llamacpp/server.py` and `llamacpp/device.py`. `spawn` now holds the five helpers the app
  may run (`start_server`, `start_speaker`, `start_player`, `run` for the short
  read-only ones and `reap` for a server left by a crash), the Windows no-console flag and
  the child's stdin policy live in one place instead of being repeated per call site, a
  helper never inherits the app's stdin so it cannot hang waiting for input, and the
  quarantine of every helper error is one tuple (`spawn.HELPER_ERRORS`). `tests/test_spawn.py`
  fails when another module imports `subprocess`, `scripts/check-hygiene.py` now flags a
  spawn call outside that one file instead of allowlisting five paths, and the contributing
  page states the rule. No behaviour change is intended: the same commands run with the same
  arguments, and the tests that pin the clipboard, the voice, the server and the GPU
  enumeration are unchanged and green.

### Fixed

- The remote Linux visual run finds the graphical session again. `visual-remote-linux.sh`
  picked the first logind session of the user, which on a GNOME desktop is the manager
  session that `systemd --user` creates — no seat, no display — so a machine with a live
  desktop reported `PENDING (no interactive session)` and level 3 never ran. It now prefers
  the session that owns a seat, falls back to the user object for `Display` (published there
  rather than on the session, as a bare number that needs its colon), takes `wayland-0` from
  the runtime directory when logind has no `WaylandDisplay`, and hands the session variables
  to `systemd-run --scope` explicitly instead of trusting the user manager's environment.
  Verified on the booted Linux host: the run renders 64 PNGs in the real GNOME Wayland
  session and reports `PASS`. Two offline tests drive the payload against a logind stand-in
  for the real answers of that machine.
- `make help` advertises the whole gate chain. The grep filter matched `^[a-zA-Z_-]+:` and
  silently dropped `i18n`, whose target name contains digits, and the `config` stage had no
  target at all, so a contributor saw a help text that disagreed with `run_steps.py` — the
  very drift the Makefile is supposed to prevent. The filter accepts digits, `make config`
  runs the round-trip step, and `tests/test_make_help.py` compares the advertised targets
  with the chain the executor declares.

## [1.13.1] - 2026-12-15

### Fixed

- The delivery thread helper no longer drags QtGui into a headless run. `run_in_gui_thread`
  lives in `coachhud/delivery/qtutil.py`, which imported `QtGui` and `QtWidgets` at module
  load; those need `libEGL`, so on a runner without it the import raised `libEGL.so.1: cannot
  open shared object file` and the `delivery` and `pipeline` self-tests failed even though
  they use recording channels and touch no widget. The painting helpers now import QtGui and
  QtWidgets lazily, inside the calls that paint, so the thread boundary is usable with no
  display. The toast surface test also polishes the widget and processes events before it
  renders, and guards the sampled pixel against a too-small image, so a slow or HiDPI runner
  cannot measure an unexposed translucent window as fully transparent.

## [1.13.0] - 2026-12-15

### Added

- The answers are browsable from inside the window. `History` in the top bar opens a panel on
  `history.jsonl`: newest first, a search field that filters on the question, the answer or the
  game while you type, and the selected answer below it as plain text — printed, never rendered, so
  a link stored in an old answer stays text. `Copy` puts the selection on the clipboard, `Export
  JSON` and `Export Markdown` write the whole file through the same store the history channel uses,
  the status line reports the number of answers and their size on disk, and `Delete all` arms itself
  on the first click and removes the file on the second, because a stray click must not destroy the
  record of a session. An answer delivered while the panel is open shows up immediately, the panel
  reads the file only when it is shown or refreshed, and a broken or unreadable file is a sentence
  in the status line instead of an exception. The path to the file is the one the channel already
  writes, so nothing is stored twice; issue 10 is closed and the capability ships as `works`. The
  panel is a new surface in `--visual-check` (baselines for `en`, `it` and `en-XA`, with the
  pseudo-locale asserted to reach its labels), its keys ship in all seven Tier 1 catalogues, the
  walkthrough drives the whole flow (switch the channel on, ask, open, search, copy, export) and
  `docs/delivery` (EN + IT) describes it instead of pointing at the export as the only way out.
- The system voice is declared, and the gate still cannot fail over it.
  `coachhud/delivery/tts.py` told a Linux user to *install speech-dispatcher (spd-say)* while
  no manifest group and no documentation named the package. The manifest now declares its
  `optional` group — `speech-dispatcher` and `espeak-ng`, each with a reason and a minimum
  version — and `scripts/system-deps.sh` gained the `--optional` mode the rule asks for: it
  reports that group, names what is missing with its reason, and always exits `0`, because the
  app works without a voice and the Voice tab already says why. `--check` and `make deps` keep
  covering the required group only, so an explicit gate action never drags in an optional
  package; `--list` now prints each package's group next to its resolved version. The
  manifest is parsed by group from a `# group: <name>` marker, `docs/development/
  system-dependencies.md` (EN + IT) documents the group and the fallback, and the tests cover
  a green `--check` with the voice absent, the `--optional` report, the quiet case and the
  group column.

### Fixed

- The overlay is built on the interface thread. An ask runs on a worker thread and the delivery
  channels own widgets, so the panel — or the toast stack — used to be created in that worker: the
  first answer left a widget owned by a thread that ended with the request, and the second ask
  handed it to a third, which Qt reports as `QObject::setParent` and which is undefined behaviour
  besides. `DeliveryRouter.deliver` now marshals the call through the
  `run_in_gui_thread` helper in `coachhud/delivery/qtutil.py`: direct on the interface thread (the CLI and the self-test are
  unaffected), posted and waited for from a worker with a bounded timeout, so a closed window ends
  the request instead of hanging it. The window keeps its event loop running while it waits for an
  in-flight request on close, and a test delivers from a real worker thread and asserts the panel
  belongs to the GUI thread.

## [1.12.0] - 2026-12-15

### Added

- The live capture probe can be run on a Linux host, inside the real session, without a desktop
  in front of you. `scripts/probe-remote-linux.sh` is the missing member of the harness group
  that already had `probe-remote-win.sh`, `visual-remote-win.sh` and `visual-remote-linux.sh`: it
  reads the graphical session from logind (`Active`, `Type`, `Display`, `WaylandDisplay`), hands
  those variables to `systemd-run --user --scope`, and runs `coachhud --capture-probe
  --probe-window …` there, because an SSH login has no session bus, no `XDG_RUNTIME_DIR` and
  therefore no display. The synthetic target follows the session: one `xterm` opened **inside**
  the scope and killed on every exit path including errors on X11, and no window at all on
  Wayland, where the target is the portal screen source (`portal:screen`) the compositor really
  offers. It reads the host from `--host`, `BUILD_HOST_LINUX`/`BUILD_HOST` or the same gitignored
  dotenv as the rest of the harness (`COACHHUD_BUILD_ENV` chooses one file, empty reads none),
  closes its payloads on the host, and speaks the project's exit codes: `0` PASS, `3` PENDING
  (`other-os: down`, `no interactive session`, `no venv at BUILD_DIR`, `portal denied`, `probe
  pending`), `1` setup error — a host without `xterm` is that error, with the hint, never a
  PENDING. `--dry-run` prints both payloads and runs nothing, and the offline tests drive the
  whole mapping from a remote report to an exit code against a stand-in `ssh`/`scp`.

## [1.11.0] - 2026-12-15

### Added

- The window says when the voice is speaking, and one click silences it. While an answer is
  being read the answer header shows a `Speaking…` pill and enables `Stop speaking`; the button
  stops this utterance and the next answer speaks again, so it stays distinct from the mute in
  the Voice tab, which persists. `TtsChannel.speaking` answers from what the channel really
  knows — a queued utterance, the worker inside `speak()`, or a backend whose process is still
  running — and the indicator polls it every 500 ms, so it also turns off when the answer ends
  on its own. The three new strings ship in every Tier 1 catalogue, the walkthrough drives the
  switch and the button, and the capability no longer ships as `missing`.

### Fixed

- Stopping a cloud-spoken answer now silences it. `OpenAISpeaker.stop()` deleted the WAV and
  never touched the player, so a `winsound` or `paplay` playback kept talking after the answer
  was stopped; `coachhud/delivery/tts.py` keeps the handle in `FilePlayer` and stops it, purges
  `winsound` on Windows, and reports `busy()` so the indicator can follow the audio.
- `--doctor` no longer names safe mode as the reason MCP is off when it is off for the ordinary
  reason: the line says the family is opt-in and adds the safe-mode clause only when safe mode
  is the one in force.
- A disabled ghost button is dimmed. The `QPushButton[variant="ghost"]` rule outranked
  `QPushButton:disabled`, so a control that could not be pressed looked exactly like one that
  could; the new rule dims it, and a test reads the stylesheet back.
- The remote harness no longer depends on the machine it runs on. `scripts/build-remote.sh`,
  `scripts/probe-remote-win.sh`, `scripts/visual-remote-win.sh` and
  `scripts/visual-remote-linux.sh` read a developer's gitignored `.build.env` from the checkout,
  so a local host made the offline gate red; `COACHHUD_BUILD_ENV` now selects the one dotenv to
  read, and an empty value reads none, which is what the tests set.

## [1.10.0] - 2026-12-15

### Added

- The voice reads a spoken form, not the panel. `delivery.tts_template` is rendered and then
  flattened by `coachhud/delivery/spoken.py`: fenced code drops, inline code loses its
  backticks, URLs disappear and a markdown link keeps its label, headings, bullets and table
  pipes become words, emoji are removed, and the truncation notices of the other channels are
  never read aloud. `delivery.tts_sentences` (default 2) cuts the answer to its first
  sentences, so the voice opens with the advice instead of finishing a paragraph after the
  fight, and the sentence split keeps decimals and honorifics whole. The known abbreviations of
  the answer language are expanded (`e.g.` reads `for example`, `es.` reads `per esempio`), and
  `delivery.tts_spell_numbers` reads every digit one by one for the languages whose voice gets a
  number wrong — tables ship for `en`, `it`, `de`, `fr`, `es`, `pt` and `ru`, and any other
  language is spoken as written rather than mangled by a guess. Both new keys are in the Voice
  tab, in the generated reference and in `--dump-config`.

### Fixed

- A new answer cancels the one being spoken. `TtsChannel.deliver()` queued every utterance, so
  asking twice made the voice read the first advice to the end before starting the second, with
  the panel already showing the new one; the queue is also capped at one utterance now, which is
  what continuous mode with the voice on needs. Mute and the new cancel path share one drain.

## [1.9.0] - 2026-12-15

### Added

- The voice speaks the language of the answer. `delivery.tts_voices` is a table of
  locale = voice (`"ru-RU" = "Milena"`, `"ru" = "Irina"`), resolved through one documented
  chain: the exact locale, then its base language, then `delivery.tts_voice`, and only then
  nothing — in which case the answer is not spoken and the Voice tab says which key would fix
  it, instead of a voice reading Russian with an English accent. Each backend declares what an
  id is: the `voice` field for `openai`, a SAPI voice name on Windows, a speech-dispatcher
  voice type on Linux. The language is always passed to the system voice, so an id the
  platform does not know still reads the answer in the right language and the tab says the id
  was ignored. The Voice tab has a row per shipped locale and per base language, shows the
  resolved voice while you type, and `--doctor` prints the same line. `map_str` is a new
  schema kind, rendered by its own screen and never by a generic text box.

### Fixed

- The Windows reference images are gone. `tests/visual/baseline/*-win32-*.png` were
  rendered by a CI runner whose offscreen plugin had no font directory: they recorded a
  textless render, not the product, which is why the panel baseline was 245 px tall for a
  panel that is 133 px once text is measured. A reference image is only meaningful for the
  machine and Qt build that rendered it, and no Windows display exists here to render a
  correct one, so Windows is verified by the level-3 run on a real session — where the
  gate asserts, reports the size of every surface, and never diffs against a stale image.
- CI on Windows went red for a reason that was not the product: the offscreen platform
  found no font directory inside the PySide6 wheel, painted no text at all, and then every
  character looked like a missing glyph — while a toast rendered as an empty image. The
  gate chain and `tests/conftest.py` now point the basic font database at the system fonts
  (`QT_QPA_FONTDIR`), and the tofu check asks a control character whether the platform
  paints text before it accuses a catalog, so a font-less environment reports that instead
  of failing every locale.

## [1.8.0] - 2026-12-15

### Added

- Plural forms are data, as the brief asks: a counted sentence is a base key plus the
  sibling forms its language needs (`mcp.saved`, `mcp.saved_one`, and `_few`/`_many` in
  Russian), and `tr(key, count=…)` picks one with the CLDR categories implemented in
  `coachhud/i18n/__init__.py`. Five interface strings that read `tool(s)`/`window(s)` now
  read correctly for any count — `1 server saved`, `3 сервера сохранено`,
  `5 серверов сохранено` — in all seven Tier 1 locales. `scripts/i18n-status.py --check`
  rejects a catalog that lacks a required form, so the gate is not only a pytest, and the
  key-parity test allows exactly the forms a language needs.
- `--locale <code>` on `scripts/visual-check.py`: one language instead of the whole
  matrix, which is what the remote level-3 run needs for a German or Russian layout check
  on a real display.
- The visual gate now fails on tofu: every distinct character a shipped catalog contains is
  drawn and compared with the box an unmapped codepoint paints, because
  `QFontMetrics.inFontUcs4` answers `True` for a codepoint no font maps on Qt 6. Reference
  images are now keyed `{surface}-{locale}-{platform}.png` and kept for `en`, `it` and
  `en-XA`; every other locale is asserted and never diffed.

### Fixed

- `scripts/gen-ts.py` dropped the keys a locale has and English does not, so the compiled
  catalog the interface actually reads carried no Russian plural form: the window would
  have said `3 серверов` for every count. Both the generator and the reader now take the
  union of the two catalogs.
- `scripts/docs-check.py` reported a catalogue key quoted in prose (`mcp.saved`) as a
  configuration key that does not exist: the interface namespace and the settings namespace
  overlap, and a page documenting the vocabulary is not drift.

## [1.7.0] - 2026-12-15

### Added

- `scripts/qa-walk.py`, the scripted walkthrough the brief names and the repository did not
  have: it starts the real wizard and the real main window with the offline boundary fakes
  (`echo` provider, `fake` capture backend, empty search chain, throwaway `COACHHUD_HOME`)
  and drives the flow with synthesized events on the widgets that own each action —
  `QTest.mouseClick` on the check box indicator, the inference card, the tree row and the
  buttons, `QTest.keyClicks`/`QTest.keyClick` for typing, arrow navigation, Enter and
  Escape. Every step asserts what the user gets (the page reached, the answer, the text on
  the overlay panel, the rows in the memory browser, the repainted window, the saved
  configuration) and writes a screenshot plus a record to `artifacts/qa/walk.json` with the
  mouse/keyboard driver, so "usable without a pointer" is proved rather than claimed. Exit
  codes follow the project: `0` pass, `3` skipped for a missing Qt runtime, `1` a named
  step failed. It is the new `qa` step of `run_steps.py`, a new CI job, a new `make qa`
  target, and it is documented in `docs/development/testing.md` (EN + IT).
- `tests/qa/capabilities.yaml`, the capability inventory, and its gate: every user-visible
  capability names the tests that prove it, a test reference is resolved against the file's
  syntax tree or against the step names the walk records, and anything that is not `works`
  must name the GitHub issue tracking it. The gate prints
  `qa: 39 capabilities, 33 works, 1 partial, 0 broken, 5 missing`.
- `tests/qa/test_qa_reachability.py`: every settings section is constructible and reachable
  with the arrow keys alone, no enabled button is a no-op, and the window's own action
  buttons are clicked and asserted on their effect.

### Fixed

- The window picker opened on an empty list. `WindowPicker` was only populated by an
  explicit `refresh()` that the caller never made — the tests made it themselves, which is
  why the flow was green and the product was not. The dialog now lists the windows when it
  is shown, and the fixture stops calling `refresh()` so the bug cannot come back.
- Choosing a theme changed the configuration and left the window on the old palette until
  the next start: the editor repainted its own preview and nothing else. The window now
  repaints its own subtree from the tokens as they are picked, reuses the sheet until the
  tokens change, and repaints again on save. Applying it to the application instance was
  measured at 145 s inside the full suite, because every widget alive in the process gets
  repolished; the window subtree is both faster and the surface the player is looking at.

## [1.6.0] - 2026-12-15

### Added

- `scripts/docs-check.py`, the documentation alignment gate the brief names and the repository did
  not have, now runs inside the `docs` step of `run_steps.py` — local, `check.ps1` and CI. It fails
  with `file:line:reason` when a page is missing from the mkdocs nav, a nav entry points at a page
  that does not exist, an Italian translation has no English page, a relative link or image does
  not resolve, a configuration key, CLI flag, `scripts/…` path or `make` target quoted in code does
  not exist, a shipped theme is undocumented, the README's provider count, language table,
  built-in-tool defaults or release asset names disagree with the schema, the catalog or
  `build.yml`, or `pyproject`, `coachhud.__version__`, the newest CHANGELOG section and the release
  history drift apart. The two generated pages stay delegated to their generators with `--check`,
  so there is still one renderer per page. The CHANGELOG archive is exempt from the "the key must
  exist now" rule: a release note describing a key that was later renamed is history, not drift.

### Fixed

- The README claimed 44 providers while `coachhud --providers` and the generated matrix list 45:
  the new gate caught it on its first run, and the count now says 45.

## [1.5.2] - 2026-12-15

### Fixed

- The bundled llama.cpp can download a model again. The shipped default pointed at
  `ornith-ai/Ornith-1.5-9B`, which publishes safetensors only, so the first-run download failed with
  "publishes no GGUF file" and the window, the CLI and the walkthrough had no weights to install. The
  default is now the GGUF release of the same model (`ornith-ai/Ornith-1.5-9B-GGUF`), and
  `resolve()` redirects any repository that ships no GGUF to its same-owner `-GGUF` repack, printing
  the substitution (`RepoPlan.origin`) instead of hiding it; a repository with no GGUF anywhere is
  refused with the search command to run.
- `--llamacpp start` starts the model that is installed. `ModelManager.entry()` returned the first
  *configured* entry, so after any download whose id differed from it the start failed with "no
  weights" while the weights were on disk. It now prefers the configured entry that has a file, then
  any installed record; `--llamacpp add` reuses the configured entry id for a repository and its
  `-GGUF` repack (one `slug_of` in `llamacpp/models.py`, used by the CLI and the window), and
  `--llamacpp-id` is accepted on `add`. The start error names the entries that do exist and shows
  the real flag (`--llamacpp add --llamacpp-repo … --llamacpp-accept-license`).

### Added

- `--doctor --live --llamacpp` resolves the active entry against HuggingFace without downloading it:
  files, size, vision state, whether it is on disk and the exact command to install it. An
  unreachable network is a `SKIP` with exit 0. `--self-test` now checks the default is a GGUF
  release and that a safetensors-only repository is redirected to its repack.

## [1.5.1] - 2026-12-15

### Fixed

- The memory badge and `--doctor` tell a broken database from an empty one. `read_stats()` caught
  every sqlite error and answered `{"entries": 0}`, so a corrupted file, a schema from a newer
  build or a file the user cannot read all resolved to `Memory · on`, and the ask failed later
  inside `recall()`. `read_stats()` now raises `MemoryError` naming the file for an existing
  database it cannot read, while an absent file and a zero-byte file stay empty (the schema is
  created on the first write, absence is not corruption). The new `probe_readable()` is the same
  check without the `COUNT`, used by the availability resolver on every badge repaint, so the
  badge says `needs setup` with the redacted path in the tooltip and `--doctor` fails the memory
  line instead of reporting zero entries.

### Changed

- `--doctor`'s memory line names the database it reads (`backend sqlite at <path>`), so the file
  the app will write to is explicit and a broken store can be found and replaced.

## [1.5.0] - 2026-12-14

### Added

- The top-bar badges show what a tool can actually do: `Search · needs setup` instead of a
  cheerful `Search · on` when the chain has no provider, with the missing piece in the tooltip
  (`mcp.enabled = false`, `searxng: no SearXNG URL …`). `coachhud/pipeline/availability.py` is the
  single resolver (`on` / `needs_setup` / `off`) that the badges, the ask notes and `--doctor` now
  read, so the three surfaces cannot disagree any more. Resolving is side-effect free: it reads the
  configuration and never the network, so the badge costs nothing per repaint. New key
  `badge.needs_setup` in all seven shipped locales.

### Fixed

- `scripts/check.ps1` survives its own chain's progress output when the caller redirects it.
  Windows PowerShell 5.1 turns every stderr line of a native program into an `ErrorRecord`, and
  `run_steps.py` writes real output there (Qt's `QFontDatabase` note, mkdocs INFO); with a fatal
  preference `powershell -File scripts\check.ps1 *> out.log` and `& .\scripts\check.ps1 | Tee-Object`
  died at the `visual` step and reported a red gate that did not exist. The call now folds both
  streams into plain text with a non-fatal preference, so a redirected run ends where a console run
  ends and the exit code is the only verdict — verified on the Windows host with PowerShell 5.1,
  identical chain output and exit `0`.

## [1.4.2] - 2026-12-14

### Fixed

- `scripts/bump.py` now adds the release row to `docs/release-history.md` and its Italian twin
  instead of leaving it to a human. The workflow test fails when a version in the CHANGELOG has no
  tag link there, so the old procedure meant a red gate at the exact moment a release was being cut,
  and `v1.4.1` shipped without its row. The text `bump.py` writes says "see the changelog"; theme
  and highlights stay an editorial choice made before the commit.

## [1.4.1] - 2026-12-14

### Fixed

- `coachhud --capture-probe` exits `3` when the probe is PENDING (no candidate window, no
  consent, exclusive fullscreen, a denied portal), which is what `docs/capture/live-probe` already
  documented and what every other skippable check does. It used to exit `0`, so an automated run
  could not tell a skipped probe from a validated one.

## [1.4.0] - 2026-12-14

### Added — the local model has a screen, and it actually runs

- **Settings → Model → Local model** is the bundled model end to end, in five steps: the
  `llama-server` engine with its build and a single download button, the weights on disk with quant,
  size, vision and state (*Use this model*, *Delete the files*), a Hugging Face search that shows
  what a repository would download before the first byte, the detected GPUs with
  automatic/manual/split and the VRAM left to the game, and the server with its last log lines.
  Long actions run on worker threads with a real progress bar.
- `llamacpp/releases.py` reads the release metadata and picks the archive for this platform,
  backend and architecture; the SHA256 comes from the same metadata, so
  `coachhud --llamacpp install` now downloads the pinned build with no hand-typed digest and no
  guessed asset name. The pin moves to `b13269` and the Linux/macOS assets are `.tar.gz`, which is
  what that release publishes.
- `llamacpp/runtime.py` owns the chain nothing owned before: readiness, the sentence that says what
  is missing and where to press, the start, and a provider pointed at the loopback server with the
  ephemeral key it was launched with. Renamed and no longer hardcoded: the server binary is
  resolved per platform instead of per machine.

### Fixed — asking the bundled model no longer demanded an API key

- Selecting **Local model (managed llama.cpp)** hid nothing: the Provider card asked for an API key
  and an endpoint for a server the app starts itself. The card now shows what is installed and a
  button that opens the local screen; the key row, the endpoint row and the save validation are
  gone in that mode, and the chosen entry survives a save instead of being cleared by the catalog
  presets.
- A request with `llamacpp-managed` used to be sent to the placeholder endpoint (`127.0.0.1:0`).
  The provider is now resolved per ask from the running server, so the first question starts it.
- The settings dialog is 760 px tall whatever it holds: each page scrolls inside the stack, so it
  fits a laptop screen instead of being clamped by the platform.
- `applog.shutdown()` releases the log file on teardown (Windows refused to delete a temporary
  folder while the handler held it), and `tests/conftest.py` and the gates ignore cleanup errors on
  a throwaway home.

### Changed — verification

- The Windows baselines are real offscreen renders again (a level-3 dump had been committed, so
  every Windows job failed a surface it had never produced), and the gate has a seventh surface,
  `local-model`, rendered per locale.

## [1.3.0] - 2026-12-14

### Changed — the window, the first run and the palette were redesigned around one job

- The daily window is no longer a wall of thirteen tabs. A top bar says what is attached and what
  answers (window, model, search, memory, tools, each a state pill), the attached window sits on a
  card with its live preview and state, the answer takes the room with a **Copy** button, and the
  question box owns the bottom with **Ask now** and the three per-ask switches. The thirteen
  settings screens move behind one **Settings** button, in a dialog with a grouped navigation list
  on the left and one page on the right, saved with the same **Save** as before.
- The default theme is `coachhud-dark`: deep slate panels, a teal accent on the one action that
  matters, pills for state, softer radii and a monospace surface for anything a process printed.
  `visual-studio-dark` and `high-contrast` still ship and still validate.
- The first run is a short walkthrough on big cards: fair play, language, **where the model runs**,
  the model or the provider, the window, the delivery channel, the built-in tools. The bundled
  local model is preselected and states its cost on the card — nothing leaves the machine, two GPUs
  are recommended (the game on one, the model on the other), a single GPU costs frame drops while
  the advice is produced, and CPU-only works but is slow. Choosing local offers one download of the
  default `Ornith-1.5-9B` with its licence and a **Download later** escape; choosing external asks
  for the provider and the key exactly as before.

### Added — the log lives in the app, not in a terminal

- `coachhud/applog.py`: one bounded ring buffer, one rolling `logs/coachhud.log` under the user
  data directory, every line redacted before it is stored, and no stream handler unless
  `COACHHUD_LOG_STDERR` asks for one. The `coachhud` logger never propagates to a host process.
- A **Log** panel in the top bar: level filter, Copy, Open the file, Clear, and the path in the
  status line. Requests, provider failures, the capture probe and the `llama-server` output all
  land there.
- A packaged build now detaches the console it inherits the moment the window opens
  (`coachhud.ui.app.detach_console`), so no black terminal stays behind the game; the CLI keeps its
  console for `--doctor`, `--providers` and `--mcp`.

### Fixed — the gates no longer touch the machine they run on

- `scripts/run_steps.py` sets `QT_QPA_PLATFORM` with `setdefault` (so `--display` is no longer
  silently rendered offscreen) and gives every step its own temporary `COACHHUD_HOME` and
  `COACHHUD_CONFIG_HOME`; `tests/conftest.py` does the same for pytest and fails the run if the
  real configuration or data folder changed. `coachhud/config/paths.py` honours both overrides.

## [1.2.1] - 2026-12-14

### Fixed — the release history lists what the CHANGELOG released

- The v1.2.0 tag went out with `docs/release-history.md` still ending at 1.1.0, so the gate that
  asserts every CHANGELOG version has its tag linked there failed on `main` right after publishing.
  The row exists now in both languages, and the "how a release is cut" steps start from
  `scripts/release-check.py` and name that row, so the next release does not rediscover it through
  a red gate.

## [1.2.0] - 2026-12-14

### Added — visual level 3 runs on the real Linux session too, and it is documented

- `scripts/visual-remote-linux.sh` is the Linux half of the mechanism: it resolves the remote
  `$HOME` on the host, asks logind for the user's graphical session (`Active`, `Type`,
  `Display`, `WaylandDisplay`, so Wayland and X11 are whatever the session actually is), and
  runs the renderer through `systemd-run --user --scope` with `XDG_RUNTIME_DIR` and
  `DBUS_SESSION_BUS_ADDRESS` set for that user. Payloads travel as two small shell scripts
  rather than as nested quoting, and are removed with the temporary folder on every exit path.
  Same exit codes, same enumerated PENDING reasons, plus `portal denied`. It has not been run
  on a live Linux session yet: the dual-boot host is on Windows this session, so the real run
  is PENDING (`other-os: down`).
- `docs/development/remote-visual-test.md` (EN + IT) explains why an SSH invocation renders
  nothing on either OS, what each script does step by step, which reasons may be PENDING, and
  why level 3 is a report while level 1 stays the gate.

### Added — visual level 3 runs on the real Windows desktop, from the dev machine

- `scripts/visual-remote-win.sh` renders the same surfaces the offscreen gate renders, but inside
  the logged-in Windows session, where the real DPI, the real fonts and the real compositor are.
  Over SSH a Qt process lands in session 0, which has no window station and paints nothing usable,
  so the payload is copied into the build directory, scheduled with `schtasks /create … /it`,
  started with `schtasks /run`, and the task is deleted on every exit path. The verdict comes from
  the payload's exit code on disk, not from `schtasks`'s message, which is localized.
- Exit codes follow the project convention and nothing else: `0` PASS, `3` PENDING with one of the
  enumerated reasons printed verbatim (`other-os: down`, `no interactive session`,
  `no venv at BUILD_DIR`, `dump failed`), `1` a setup error. A missing `BUILD_HOST_WIN` is a setup
  error, not a silent pass. PNGs are pulled back to `artifacts/visual/remote-win-<timestamp>/`,
  which is gitignored, and the baseline comparison lines are quoted in the report.
- `scripts/visual-check.py --out DIR` writes the PNGs elsewhere than
  `artifacts/visual/offscreen`, which is what lets the remote run keep its own folder and the same
  assertions compare it against the shipped baseline.

### Added — the release decision is a script, not a judgement call

- `scripts/release-check.py` answers one question and prints the answer: the last version tag, the
  commits since it classified by Conventional Commit type, the version the next release would carry
  and whether a release is due. Offline, deterministic, and following the project's exit codes —
  `0` due, `3` not due with the reason on stderr, `1` error. Before 1.0.0 the version is computed:
  any `feat:` bumps the minor, anything else the patch, a `!` the major; `--finalize X.Y.Z` is the
  only explicit exception and refuses a version that is not newer than the last tag.
- Two guards live in the same place: a tag that is not an ancestor of `HEAD` is an error instead of
  a silent "nothing to release", and a due release on a dirty tree exits `1`, because a release
  commit has to be cut from a clean checkout.
- `make release-check` runs it; it is deliberately **not** part of `make check`, which stays the
  gate chain and nothing else.

### Fixed — the ephemeral llama-server key can no longer read as a flag

- The managed server generated its one-shot `--api-key` with `secrets.token_urlsafe`, which can
  start with `-`. Passed as `--api-key -W1I9…`, the flag is parsed as a missing value by the
  server's argparse, the process exits and `/health` never answers — an intermittent start failure
  that showed up on one Windows CI runner. The key is now `secrets.token_hex`, alphanumeric by
  construction, with a regression test over 200 generated keys.

### Added — the answer says why a tool was skipped

- The pipeline already recorded the per-request tool state in `AskOutcome.notes` (`search: needs
  setup`, `memory: disabled`, `mcp: …`) and wrote it to the JSONL log, but the one line the window
  showed under the answer carried only provider, model, latency, tokens and frame size. A user who
  left search enabled without a SearXNG URL saw no reason it was skipped.
- `AskOutcome.status_line()` returns `describe()` with the notes appended, and the Ask tab prints
  it under the answer, with the full notes in the tooltip. The joining template is a catalogue key
  (`ask.status_notes`, translated in all seven shipped locales), so the layout is translatable even
  though the note bodies themselves are still English — that is the remaining slice of the i18n
  work tracked separately.
- `Answer` now carries the same notes, so a stored history record keeps the explanation
  (`to_dict`/`from_dict` round-trip) instead of only the answer text.

### Fixed — the Windows remote build runs on a stock Windows host

- `scripts/build-remote.sh` streamed the payload into `powershell -Command -`, and Windows PowerShell
  5.1 answers a piped script with `ReadLine method not supported` and executes none of it: the run
  printed nothing, produced no artefact path and left only a transcript. The payload is now copied
  to the host and run with `powershell -File`, then deleted, so a host without PowerShell 7 works.
- `scripts/build-remote.ps1` called `pwsh` unconditionally, which a stock Windows install does not
  have. It now uses `pwsh` when present and `powershell` otherwise, and it adopts a build directory
  left behind by an interrupted run instead of failing on `git clone`'s "already exists".
- The interpreter is checked before anything is installed: a host with only Python 3.11 prints
  `SKIP: Python 3.12+ is required; this host has 3.11.9 …` and `REMOTE: pending`, exit 3, and the
  wrapper maps that exit code to a pending round rather than a broken build. Installing an
  interpreter on the Windows machine is out of bounds, so the Windows round stays PENDING with that
  exact reason while the Windows job in CI keeps verifying the same code.
- `docs/building` (EN + IT) states what the script assumes about the host and what a pending round
  means.

### Fixed — the Search, Memory and MCP panels speak the interface language

- The catalogues were complete but three screens built their widgets with English literals, so a
  German, French, Spanish, Portuguese or Russian window still showed `Test search`, `Delete all`,
  `Load tools` and the English status lines in those tabs. `SearchSettings`, `MemorySettings`,
  `MemoryBrowser`, `MCPSettings` and the provider picker now take the translator like every other
  page, and every visible string — labels, placeholders, tooltips, group titles, table headers,
  dialog titles, badges, access tags and status lines — comes from a catalogue key.
- 148 new keys in all seven shipped locales (`common.*`, `unit.*`, `search.*`, `memory.*`, `mcp.*`,
  `picker.*`), with the placeholders kept and the translated text written for this context rather
  than copied from English. The compiled `.ts`/`.qm` are regenerated, so Qt still owns the plural
  rules.
- The status lines that carried a plural branch (`cleared 1 cached query`) are now count-labelled
  (`cache entries removed: 1`), which stays correct in Russian's three forms without a plural rule
  the JSON catalogue cannot express.
- A new source gate in `tests/test_i18n.py` parses every module under `coachhud/ui/` and fails when a
  literal reaches `QLabel`, `QPushButton`, `QCheckBox`, `QGroupBox`, `setText`,
  `setPlaceholderText`, `setToolTip`, `setWindowTitle`, header labels, tab labels or a dialog title.
  Only the values that *are* the configuration (a collection id, `sqlite`/`chroma`, the transport
  names, the `auto`/`ask`/`deny` keywords) are exempt. A test feeds the scanner a bad snippet and a
  good one, so the gate is proven to fail on the next hardcoded word — the pseudo-locale cannot see
  that class of bug, because an English literal renders as English in `en-XA` too.
- The `docs/i18n` page states what each gate catches: the visual matrix finds layout and truncation,
  the source gate finds literals, and neither replaces the other.

### Added — the memory browser is on the Memory tab

- `MemoryBrowser` was written, tested and exported but unreachable from the window: the Memory tab
  only showed the switches. The tab now holds the settings above and what was actually stored below,
  in one page that owns its scrolling instead of nesting a table inside a scroll area.
- The store is read when the tab is opened, not when the window is built, so a session that never
  looks at memory never opens the database; `Save` drops the cached store so a changed
  `memory.db_path` is honoured on the next visit. The export/import dialogs, `Delete selected`,
  `Delete all` and the `1 shown; …` status line were already covered by `tests/test_memory_ui.py`
  and are now reachable with the mouse.

### Added — the whole Tier 1 interface ships: seven languages, no gaps

- `de-DE`, `fr-FR`, `es-ES`, `pt-BR` and `ru-RU` catalogues join `en` and `it`: 163 strings each,
  every key of the English catalogue, every `{placeholder}` kept, no empty value. `--i18n-status`
  now reports seven shipped locales at 100% and only the Tier 2/3 batch as `PENDING`.
- The compiled Qt catalogues exist for all seven, so Qt owns the per-language plural rules. Russian
  is the first locale with three plural forms; the strings that would need a counted noun are
  written as label-and-value (`токенов: {tokens}`), which stays correct for any number without a
  plural branch the JSON cannot express.
- The language picker in the settings window shows each locale by name, code and coverage
  (`Deutsch (de-DE) · 100%`) instead of a bare code, and `SettingsForm.choose(name, value)` selects
  by value so a label can never be mistaken for a setting. Only locales with a catalogue are
  offered, because the schema reads the catalogues.
- The tests hold every shipped catalogue to the same rules, not just English and Italian: same
  keys, same placeholders, actually translated, no empty string, all parametrized over
  `available_languages()`. The visual gate renders the matrix from the same list, so a new locale
  is rendered, compared against English and checked for tofu the moment its file exists.
- The README language table, `docs/i18n` and the limitations page state the exact coverage, and
  the limitations page says plainly that the translations are written and reviewed for
  completeness and placeholders, not by a native speaker of every locale.

### Added — the picker speaks the UI language too

- The picker dialog had one English word left (`Cancel`, straight from Qt's standard button) and an
  English status line (`3 of 3 window(s), selected: …`), plus a hardcoded empty-preview message.
  All three now come from the catalogue (`picker.cancel`, `picker.summary`, `picker.selected`,
  `picker.nothing_selected`, `picker.preview_failed`), and `PickerModel.counts()` gives the dialog
  the numbers so its English `summary()` is no longer the only option.
- A test asserts the German picker says `von 3 Fenstern` and `Abbrechen`, and another asserts every
  `picker.*` key exists in every shipped catalogue — the gap the pseudo-locale cannot see, because
  a hardcoded English word renders the same in English and in pseudo.

### Changed — the build ships the compiled catalogues and not their sources

- `packaging/coachhud.spec` now filters collected data: `i18n/qt/*.ts` (the files a translator
  edits) no longer travel inside the packaged tree, because the interface reads the `.qm`. The
  `.ts` are committed and gated as before; they are simply not runtime data. A test runs the filter
  itself, so the rule is checked and not only present in the spec text.

### Added — the interface speaks Qt, the layout is tested in every language

- `scripts/gen-ts.py` turns each JSON catalogue into a Qt `.ts` file — one `<message>` per key,
  the key as its `<source>` — and compiles it with `pyside6-lrelease` from the wheel inside
  `.venv` into `coachhud/i18n/qt/<code>.qm`. The interface reads the compiled catalogue, so Qt
  owns the per-language plural rules; a command that never imports Qt still reads the JSON and
  works headless. `--check` fails when either artifact is stale, and CI has an `i18n` job.
- `scripts/i18n-status.py` is the coverage gate: Tier 1 at 100%, Tier 2 at 95%, and the locales
  the brief lists but that do not ship yet are printed as `PENDING` instead of silently
  disappearing. Also reachable as `coachhud --i18n-status`.
- The pseudo-locale `en-XA` is generated from English at load time: every string grows by ~30%
  with accented characters and keeps its `{placeholders}`, so formatting still works.
  `--locale <code>` renders it (or any shipped locale) in the real window without touching the
  configuration file.
- The visual gate now renders the main window, the picker, the panel and the toast once per
  shipped locale and once for `en-XA`, saving them under `artifacts/visual/offscreen/<locale>/`,
  and asserts that the pseudo render differs from English — a translator that never reaches a
  widget fails instead of passing quietly.
- `app.language` accepts exactly the locales that have a catalogue (plus `en-XA`), so the picker
  cannot offer a language that would fall back to English halfway through a window.
- The picker is translated: its title, filter placeholder, column headers, buttons, idle preview
  text and the "cannot list windows" message were hardcoded English, which is what the pseudo
  locale was built to find.

### Added — the model manager: what a GGUF is, what it costs, how it gets here

- `coachhud/llamacpp/models.py`: the GGUF header is parsed before a model is offered —
  architecture, layers, context, quantization, MoE shape — and the weight size comes from where
  the tensor data actually starts, so a misleading file name cannot inflate or hide the estimate.
  Vision is a property of the bound `mmproj`, never of the entry: the shipped default
  (`ornith-ai/Ornith-1.5-9B`, 9B dense) is text-only, which the UI, the CLI and `--doctor` now say
  instead of letting it pose as multimodal.
- The memory estimate is weights + projector + KV cache at the chosen context + 512 MB of buffers,
  compared with free VRAM minus `llamacpp.vram_headroom_mb`. A model that does not fit alongside
  the game is named as such, with the smaller quant to try.
- Browsing uses the public HuggingFace API (`filter=gguf`, sorted by downloads) and the repository
  tree endpoint, where the LFS `oid` gives the published SHA256. `HF_TOKEN` is read from the
  environment when present and never written or logged.
- Downloads are resumable and verified: a `.part` file, a `Range` request to continue, a hash
  computed while the bytes stream, and a rename only when the size and the digest match. A
  mismatch deletes the partial file and says why. Disk space is checked before the first byte, and
  `add` refuses without `--llamacpp-accept-license`.
- `[[llamacpp.models]]` entries are configuration, with validation that names the offending table:
  id, repo or a local path, context, gpu layers, threads, batch, flash attention, sampling, extra
  arguments, idle unload. `ModelEntry.server_args()` turns one entry into `llama-server` flags, and
  `llamacpp.models_dir` moves the weights out of the data directory.
- `llamacpp-managed` is a catalog row again, with a `managed_loopback` auth kind: the base URL,
  the port and the ephemeral key are resolved at runtime from the server, and the vision
  capability comes from the bound projector.
- CLI: `--llamacpp models|search|add|rm` with `--llamacpp-id`, `--llamacpp-query`,
  `--llamacpp-repo`, `--llamacpp-accept-license`, `--llamacpp-purge`; `--llamacpp start` resolves
  an installed entry (model + projector + parameters) instead of demanding a file path.
  `--doctor --llamacpp` gained `local model`: quant, layers, context, estimate, text-only or
  vision, and "will not fit alongside the game" when the headroom says so.
- `--self-test` grew a `llamacpp models` check (21/21): a synthetic GGUF parsed byte by byte, the
  estimate, the entry validation and the vision-from-projector rule.


### Changed — the two built-in tools ship enabled, which is what the product says

- `search.enabled`, `memory.enabled` and `memory.autocapture` now default to **true**. The brief
  asked for this in three places and the code contradicted it: a first run gave a coach that
  could not search and did not remember, and `--doctor` reported `SKIP … disabled (opt-in)`.
  Memory stays local; search still sends nothing until a provider exists.
- `--doctor` follows the new state: `PASS search` / `PASS memory` on a fresh configuration, and a
  chain with no usable provider is `WARN search: needs setup: …; asks continue without search`,
  never a `FAIL`. `1` is still reserved for something actually broken.
- The Ask page switches now start from the configuration instead of an unchecked box: they read
  `search`, `memory` and `tools` at load and again after every save, so the per-request override
  cannot silently overrule the default it was overriding. `MainWindow.sync_toggles()` is the hook.
- The onboarding step is the disclosure the brief asks for: it lists the two tools with what each
  one does and what leaves the machine, arrives with both switched on, and offers one click to
  disable either. MCP stays off, as third-party code has to.
- The pipeline names the state it is in — `search: needs setup (no provider is usable); the model
  is not offered the tool and the answer is produced without it` — and the packaged `--self-test`
  asserts the three defaults, so a build that ships them off cannot pass.
- Safe mode still forces search, memory and MCP off, and the walkthrough cannot re-enable them.
  Docs, the generated configuration reference, the limitations page and the README now say the
  same thing as the code.

### Fixed — a packaged Windows build that could not load its own libraries

- `CoachHUD.exe` built on a Windows box whose interpreter keeps its DLLs outside `DLLs` — conda
  installs them in `Library\bin` — started and then failed every check that touches ctypes or
  SQLite: `DLL load failed while importing _ctypes` and `_sqlite3`, 7 of 19 self-test checks. The
  standard PyInstaller hooks look in `DLLs` only, so libffi, sqlite3 and OpenSSL were simply
  absent from the tree. `packaging/coachhud.spec` now resolves what the extension modules
  actually import, following the chain transitively, and bundles the libraries that live inside
  the interpreter's own prefix — with the interpreter's `DLLs`, `Library\bin` and `bin` as search
  hints. System DLLs stay on the system. Verified on the packaged tree: `19/19 checks passed`,
  `ffi.dll`, `sqlite3.dll`, `libssl-3-x64.dll` and `libcrypto-3-x64.dll` present in `_internal`,
  and `--doctor` running from the exe.
- The three PowerShell scripts are now ASCII-only. Windows PowerShell 5.1 decodes a script
  without a BOM using the ANSI code page, and the em dash inside two strings of
  `build-exe.ps1` made the file unparseable there — `powershell -File scripts\build-exe.ps1`
  died in the tokenizer, before a single line ran, on a Windows box where `pwsh` was not
  installed yet. A test keeps them ASCII.

### Added — the managed llama-server: binary, device policy, process lifecycle

- `coachhud/llamacpp/` exists. `binary.py` downloads a pinned release asset, checks the
  SHA256 **before** unpacking, extracts into a temporary directory beside the final home,
  switches with a pointer written through a temporary file and a rename, and keeps the
  previous build for `--llamacpp rollback`. `external` mode points at your own binary.
  An archive without a digest, with a wrong digest, or without a `llama-server` inside is
  refused instead of installed.
- `device.py` enumerates GPUs read-only — `/sys/class/drm` with `mem_info_vram_*`, or
  `nvidia-smi` — and applies `auto` / `manual` / `split`. `auto` picks the card with the
  most free VRAM that is not the primary display adapter and says why; a single GPU is
  reported as `coexistence` with its cost; no GPU is CPU-only, never a refusal. The
  pinned builds are x64, and another architecture is told to use `external` instead of
  being handed a download that 404s.
- `server.py` spawns `llama-server` on `127.0.0.1` with a kernel-assigned port and an
  ephemeral API key per start, waits for `/health` with a timeout, keeps a 400-line ring
  buffer, restarts a crash with backoff up to a cap, unloads after
  `llamacpp.idle_unload_s`, holds a single-instance lock naming its pid, and reaps the
  child on exit through `atexit`.
- `--llamacpp status|install|start|stop|rollback`, `--doctor --llamacpp` (a `needs setup`
  warning until a binary exists, never a failure) and a `llamacpp` section in the
  configuration with the binary mode, update policy, backend, device policy, VRAM
  headroom, port, startup timeout, idle unload and extra arguments.
- The self-test now proves the whole path without a network: device fixtures for two, one
  and zero GPUs, build resolution, and a verified install into a temporary root (20/20).
- Tests are offline: `tests/test_llamacpp_binary.py`, `tests/test_llamacpp_device.py`,
  `tests/test_llamacpp_server.py` and the stdlib `tests/fixtures/fake_llama_server.py`
  (`/health` with a configurable delay, `/v1/models`, aggregated and streaming
  completions, a `--fail` mode); no GPU, no model, no download.
- `check-hygiene.py` now enforces the launcher ban mechanically: the four launcher
  primitives the contract names are refused everywhere outside the build scripts, and a
  `subprocess` call site inside `coachhud/` is refused unless it sits in one of the five
  declared modules (the managed server, the read-only GPU enumeration, the clipboard
  helper, the speech engine, the clipboard reader), each with its reason.
- Still missing, and said so in `docs/local-models`: the model manager (HuggingFace
  search, GGUF headers, `mmproj`, memory estimate, resumable download), the
  `llamacpp-managed` provider row and the Local model page in the interface.

### Changed — the suite runs on every supported interpreter

- `ci.yml` runs pytest on Python 3.12, 3.13 and 3.14 for Linux and Windows (six jobs), so the
  `requires-python = ">=3.12"` claim is checked by the suite and not only by a PyInstaller build.

### Changed — the build is proved on every supported interpreter

- `build.yml` compiles the same spec on Python 3.12, 3.13 and 3.14 for Linux and Windows. Only the
  `3.12` combinations upload the release archives; the other four run `build-*.sh` / `build-exe.ps1`
  and the packaged `--self-test` and `--doctor`, so a wheel that does not exist yet for the newest
  interpreter is a red build job instead of a surprise on the tag. `pyproject.toml` declares 3.14
  alongside 3.12 and 3.13.

### Added — the live capture probe, and the flag privacy already promised

- `coachhud --capture-probe` (plus `--probe-window <substring>` and `--debug-capture`) is the
  opportunistic proof that a **real** window goes through the **real** capture path: it lists
  the windows it could read, reads exactly one frame of the window you named — the name you
  typed *is* the consent — asserts that the frame is not blank, respects `capture.max_width` and
  matches the window's client rectangle, pushes it through the local pipeline with the `echo`
  provider on a copy of the config with delivery, search, memory and MCP off, and throws it
  away. Windows owned by a known kernel anti-cheat are dropped from the list with one log line;
  the desktop, panels and CoachHUD's own windows never appear. The Window page gets **Probe
  capture…**, with the same confirmation. Outcome is one line and never red:
  `capture-probe: PASS (window: game.exe)` or `PENDING (<exact reason>)`.
- The probe never launches, resumes or foregrounds anything; the flags mirror the contract's
  "gate ≠ probe" split, so the gates keep running on the `fake` backend while a real desktop can
  be proven on demand. `capture.probe_allowlist` narrows the offered windows and
  `capture.probe_consent` records the one-time acknowledgement — a run with neither captures
  nothing.
- `--debug-capture` is now a real flag, which is what `docs/privacy` and
  `docs/troubleshooting` had been promising: it is the only mode that writes a frame, and it
  writes it inside `artifacts/capture-probe/`, purged at the start of every run.
- Tests (`tests/test_probe.py`, 16 cases) stay offline: fake enumerator, fake grabber, blank
  frame, cap and aspect violations, allowlist, anti-cheat filtering, consent refusal, the debug
  directory purge and the echo-only request. Documentation: `docs/capture/live-probe.md`, EN and
  IT, in the nav.
- `--doctor` gains a `probe` line: `SKIP` until the acknowledgement is recorded, then the
  allowlist it would apply, so a support question starts from one command.

### Added — Windows, proven instead of assumed

- `scripts/probe-remote-win.sh` runs the live probe on a Windows host over SSH, where it is
  otherwise impossible: `sshd` children live in session 0, with no interactive window station,
  so a probe started that way sees no windows and can only say `PENDING (no candidate
  window)`. The script copies a one-shot `.cmd` into the build directory, schedules it with
  `/it` so it runs inside the logged-in desktop, opens one plain application window, probes
  it, prints the report, and deletes the task, the `.cmd` and the window on every exit path.
  Host and user come from `--host`/`BUILD_HOST_WIN`/dotenv, never from the repository, like
  `build-remote.sh`. First real run: `capture-probe: PASS (window: Notepad.exe)` with
  `frame: 1280x682 from windows_capture`, `not blank: pixel deviation 13.1`, client area
  matched at `1908x1017`.
- **Windows visual baseline**: `tests/visual/baseline/*-win32-AMD64.png`, rendered offscreen on
  a real Windows box (`--update-baseline`), so the Windows job now compares pixels instead of
  only asserting "it rendered". Baselines stay tagged per platform, so the Linux set is
  untouched.

### Fixed — a small display is no longer mistaken for a design change

- Running `scripts/visual-check.py --display` on a screen smaller than a surface let the
  platform plugin clamp the window, and the gate then advised "rerun with --update-baseline":
  following that advice would freeze a clamped render as the reference for every future run.
  It now names the display, says the surface was clamped, points at `Xvfb -screen 0
  1920x1080x24` (what CI uses) and explicitly says not to update the baseline from it. A
  genuine size change still offers the update.

### Added — the visual gate the contract asked for

- `scripts/visual-check.py` renders the **real widgets** offscreen — the main window with the
  shipped defaults, the picker with the deterministic fake windows, and the answer panel and
  toast with sample text — saves one PNG per surface under `artifacts/visual/offscreen/`,
  asserts each surface is non-blank and has a plausible size, and compares a coarse signature
  against `tests/visual/baseline/` (tolerance for font antialiasing; `--update-baseline` writes
  the baselines and must be justified in the commit message). Baselines are tagged with the
  platform and machine they were rendered on, because fonts and Qt builds differ; the first
  set ships in the repository, `run_steps.py` runs the check before `mkdocs --strict`, `make visual` runs it
  alone, and CI uploads the artefacts.
- The render immediately paid for itself: menu-less widgets were captured before their layouts
  ran, and the preview kept a 320-pixel minimum inside a 300-pixel card, so its first line of
  explanatory text was painted underneath the frame border. Both are fixed.

### Added — Wayland capture through the desktop portal

- The `wayland_portal` backend closes the last platform gap: on a Wayland session the app now
  asks `org.freedesktop.portal.Screenshot` on the session bus (pure Python, `dbus-next`) and
  reads the file the desktop writes, with a typed error for every outcome — no portal, a
  desktop without the interface, a denied request, an unanswered dialog. It never bypasses the
  permission dialog, and it deletes the portal's temporary file as soon as the frame has been
  read — GNOME writes it into the user's Pictures folder, and exactly that file is removed,
  so "no image is saved" still holds. D-Bus calls are sent as raw messages because
  current portal releases expose property names that `dbus-next`'s strict introspection parser
  rejects.
- `capture.backend = "auto"` resolves to the portal on Wayland, `capture.region = "x,y,w,h"`
  is the crop that becomes the target (the compositor does not expose other applications'
  windows to an ordinary client), and the Window page edits it next to the frame settings.
  The picker shows the screen source and says the region lives there; the live preview stays
  off on that session, because every frame would be a new permission request.
- `--doctor` gains a `portal` line that names the exact reason when the portal is missing, the
  Xwayland message now points at the portal instead of sending you back to X11, and the
  native handle is stored for every backend (`capture.target_handle`), so an attached screen
  source is found again.
- Tests run offline: `tests/test_portal.py` pins the request path, the `handle_token`, the
  `Response` mapping, denial, timeout, the region crop and the temporary-file cleanup against
  an injected stand-in bus, plus a fake portal client for the grabber. Documentation:
  [docs/capture](docs/capture/index.md) with a page per backend, EN and IT.

### Added — a Provider page that lets you set the endpoint, and a simpler window

- The **Model** page replaces the flat provider form. The endpoint is always visible, editable and
  prefilled with the URL the app would use, with **Use default** to drop an override; self-hosted
  providers (Ollama, LiteLLM, llama.cpp, vLLM, a custom OpenAI-compatible server) can finally be
  pointed at the user's own address. The model list is editable, the API key is masked with its
  source line, and **Test connection** asks the endpoint for its real model list on a worker thread
  and reports the real error when it fails. An endpoint that is not `http://`/`https://` blocks the
  save with the reason instead of failing on the first ask.
- The window now opens on an **Ask** page that holds the attached window, the question, the three
  per-request switches and the answer; the settings moved to their own pages and every page scrolls
  instead of forcing a 1500-pixel window. Tabs were renamed for plain language: **Model**, **Window**,
  **Tools**. The header is one compact strip with an attached/no-window status pill, and the Ask
  page states which model answers.
- The stylesheet was rewritten around cards, pills and a primary button variant, with taller
  inputs, rounded lists, slimmer scrollbars and a focus ring, still entirely token-driven: nothing
  hardcodes a colour. `tests/test_provider_settings.py` (10 tests) pins the endpoint contract.

### Changed — readable Window, Overlay, Popup and Voice pages

- The Window page leads with the one action that matters — **Choose a window…** — on a card of its
  own, keeps the frame settings together and demotes the target identity fields to a separate card,
  since the picker writes them. Overlay, Popup and Voice share that card layout, forms inside cards
  are width-limited so a 1280-pixel window no longer stretches a spin box across the screen, and a
  connection probe result is cleared as soon as the endpoint changes, because it belonged to the URL
  that was tested.

### Changed — a README and a documentation site for a shipped project

- `README.md` is now the project's front page instead of a build log: the milestone table is gone,
  the badges include CI, and the page covers features, what the app is and is not, install on
  Windows and Linux (release assets and from source), a four-step quickstart, the CLI equivalents,
  the provider tiers, the security model, the documentation map, contributing, support and licence.
- The documentation home page (English and Italian) mirrors it: no "packaging is the last
  milestone" status section, the 44-provider catalog, the five delivery channels, the Model page
  with its editable endpoint, and the same install tabs and quickstart as the README, with a map of
  the pages. The getting-started page and the delivery and theming captions were corrected at the
  same time: the current `--doctor` sample, the real gate list, 44 catalog entries, five channels,
  onedir packaging, and a pipeline that already routes every answer through the configured
  channels. The install tabs render as tabs now: `mkdocs.yml` was missing `pymdownx.tabbed`, so
  the `=== "Windows 10/11"` blocks were printed verbatim.
- All four screenshots were regenerated on a real X11 display with the reworked window, so the
  README, the documentation home page, and the getting-started, delivery and theming pages show the
  application as it ships: the Ask page with the live preview and the model line, the Model page
  with Ollama's endpoint filled in, the Theme page, and the panel and toast composited over the
  synthetic placeholder scene.

### Fixed — the overlay surfaces the real desktop showed missing

- The panel and the toast now paint the surface, border and radius their stylesheet
  declares. `WA_TranslucentBackground` implies `WA_NoSystemBackground`, so Qt skipped the styled
  background and both overlays rendered as text on fully transparent pixels — visible in a real
  screenshot, invisible to every flag-based test. A shared `paint_styled_background()` draws
  `PE_Widget`, and two new tests read the rendered pixels and assert the surface colour and its
  opacity.

### Fixed — X11 window listing on a real desktop

- The X11 enumerator no longer aborts the process with `free(): invalid size` when it reads a
  window's `WM_CLASS`: `_XClassHint` declared its fields as `c_char_p`, so ctypes returned Python
  `bytes` and `XFree` was handed the address of a temporary buffer instead of the pointer Xlib
  allocated. The fields are now `POINTER(c_char)` and the hint is freed through its real address.
  Found by running `--list-windows` on a real X11 desktop, reproduced here by a unit test with a
  stand-in libX11.
- Window properties are fetched with `AnyPropertyType` and decoded by the format the server
  reports: asking for `CARDINAL` made `_NET_WM_NAME` (a `UTF8_STRING`) come back empty, so titles
  and the owning pid were silently missing. A 32-bit property is re-read as little-endian words
  instead of being truth-tested as a ctypes pointer.
- Window lists are built from the window manager's `_NET_CLIENT_LIST` (falling back to
  `XQueryTree`, descending from a decoration frame to the client). Walking the root's children
  surfaced the decoration frames of a reparenting window manager, so a real desktop listed
  `mutter-x11-fram` as the process of both Discord and Teams. The client's origin is translated to
  root coordinates with `XTranslateCoordinates` and the grabbed region is kept inside the screen.
- A rootless **Xwayland** display is now detected through the `XWAYLAND` server extension and
  reported as "log in with X11" by `display_available()`, instead of letting `mss` raise a raw
  X protocol error on the first grab. Documented in `docs/window-targeting.md` (EN and IT).

### Changed — GitHub Actions on their current majors

- The pinned actions used by `ci.yml`, `build.yml`, `pages.yml` and `version-guard.yml` moved to
  their current majors: `actions/checkout` v4 → v7, `actions/setup-python` v5 → v7,
  `actions/cache` v4 → v6, `actions/upload-artifact` v4 → v7, `actions/download-artifact`
  v4 → v8. Nothing else in the workflows changed: same jobs, same permissions, same gates. The
  full matrix (ubuntu and windows on 3.12 and 3.13), `app`, `docs`, `hygiene`, `security`,
  `all-green`, CodeQL and version-guard were green on the pull request before it was merged.

## [1.1.0] - 2026-12-13

### Added — release hardening and the complete documentation set

- `.github/workflows/build.yml` builds both onedir trees on `ubuntu-latest` and `windows-latest`
  for every push to `main`, every tag `v*` and a manual dispatch, smoke-tests each with
  `--self-test` and `--doctor`, and publishes `coachhud-win64.zip`,
  `coachhud-linux-x64.tar.gz` and a combined `SHA256SUMS` with
  `softprops/action-gh-release@v2`. A preflight `gh release view "v$VERSION"` makes a tag build
  idempotent: an existing release skips the whole matrix and the publish, and the Docs workflow is
  invoked again afterwards so the site reflects the release.
- `.github/workflows/version-guard.yml` fails a push or pull request when `pyproject.toml`,
  `coachhud.__version__` and the newest CHANGELOG section disagree, on top of the existing unit
  test that checks the same three places.
- `.github/dependabot.yml` adds weekly, grouped updates for `github-actions` and `pip` with an
  explicit open-PR limit.
- `ci.yml` gains the `app` job (`--self-test`, `--doctor` and the config round-trip with no
  network), includes it in the required `all-green` check, and runs the CodeQL job on a weekly
  schedule as well as on push and pull request.
- `scripts/build-local.sh` builds for the current platform and stops cleanly on macOS;
  `scripts/build-remote.sh win` drives a real Windows host over SSH — `BUILD_HOST` from the
  environment, `.build.env` or `~/.config/coachhud/build.env`, a workspace under
  `G:\coachhud-build` with a `%TEMP%` fallback when the drive is missing, `check.ps1`,
  `build-exe.ps1`, the packaged smoke tests and the collected archives. An unreachable host is a
  reported skip (`exit 3`, `REMOTE: pending`), never a silent success.
- Documentation is now complete in English and Italian: troubleshooting, limitations, privacy,
  contributing and release history, plus the local/remote build flow in the building page. Tests
  assert that every page has an Italian twin, that the nav lists only existing pages and lists
  every page, and that the release history covers every released version.

### Added — packaged builds

- `packaging/coachhud.spec` builds one onedir tree with PyInstaller: `CoachHUD` on Windows and
  `coachhud` on Linux. It collects the whole package (catalog TOMLs, themes, default prompt, i18n
  catalogs) and `sqlite-vec` with its `vec0.so`, adds the three MCP transports that the session
  imports inside functions, and keeps a console so `--doctor`, `--providers` and `--mcp` still
  print from a packaged build.
- `scripts/build-linux.sh` builds `dist/coachhud/`, runs `--self-test` on the result and packs
  `dist/coachhud-linux-x64.tar.gz` with a `SHA256SUMS`; `scripts/build-exe.ps1` does the same on
  Windows and packs `coachhud-win64.zip`. Both refuse to run outside `.venv` and never install
  anything globally.
- Icons are generated from the default theme tokens: `scripts/make-icons.py` writes
  `packaging/icons/coachhud.png` and a multi-size `coachhud.ico`, so the icon cannot drift from
  the palette. A test fails when the committed PNG is stale.
- `docs/building` (EN+IT) documents the two scripts, what is bundled, the smoke test and the
  icon regeneration.

### Added — the application window

- `coachhud` with no arguments now opens the window (`coachhud --gui` asks for it explicitly;
  `COACHHUD_NO_GUI` keeps a headless session on the command line). One window: the attached
  window with a live preview and its state, one question box, `Ask now`, the three switches valid
  for the next ask (search, memory, tools), the last answer, and twelve tabs — Provider, Capture,
  Overlay, Popup, Voice, Search, Memory, MCP, Prompt, Triggers, Theme, Advanced. The ask runs on a
  worker thread, one request at a time, and the answer is shown as plain text: no link or markup
  coming back from a model is ever made clickable.
- Every tab is built from `coachhud/config/schema.py` (`coachhud/ui/form.py`): one editor per key,
  with the same text as the generated reference as its tooltip, ranges taken from the schema, and
  a test that walks every section and fails when a key loses its editor. Server lists stay in
  their own screens.
- First run: `coachhud/ui/onboarding.py` walks language and the fair-play notice → provider → key
  → window → delivery → optional subsystems. It will not continue until the notice is
  acknowledged, the key goes to the keyring through an injected callback (never into the file, and
  a locked keyring is reported instead of blocking setup), and the result is stored in
  `app.fair_play_ack` / `app.onboarded` so the notice is shown once.
- Themes as data: `coachhud/themes/visual-studio-dark.json` (default) and `high-contrast.json`,
  seventeen colour tokens, the whole UI painted from them (`coachhud/ui/styling.py`), no hex
  literal in any Python module (a test enforces it). The Theme tab is a picker, a token editor
  with a swatch and a live preview, *use this theme* and *reset to the shipped tokens*; an edited
  theme is saved as the user theme `custom` in `<config-dir>/themes/` and shadows a shipped id,
  while `save_theme` / `delete_user_theme` keep the repository untouched.
  `coachhud --dump-theme` prints the active theme, its source and every token.
- Prompt tab: monospace editor, variable legend, preview against the sample context, save as
  global or per-profile override, diff against the shipped default, reset, and the
  "default updated" notice when an override was saved by an older version.
- i18n: `coachhud/i18n/{en,it}.json` with a `Translator` that falls back to English and reports a
  missing key instead of raising, used for the window, the walkthrough, the theme and the prompt
  screens; the catalogs are asserted to have the same keys and the same placeholders.
- `provider.vision` now overrides the catalog capability (the catalog remains the default), the
  provider picker states the catalog capability when a provider is chosen, and the window opens on
  the configured provider instead of the first row.
- Docs: `docs/theming/` (EN + IT), a real screenshot of the window and of the Theme tab in the
  README and the site, refreshed status sections, and the walkthrough described in
  *Getting started*.

## [1.0.0] - 2026-12-13

### Added — web search

- `coachhud/search/`: an opt-in chain behind one interface,
  `search(query, max_results) -> [Hit]`. SearXNG's JSON API first, the same instance's HTML page
  as fallback, DuckDuckGo's HTML endpoint as the keyless last resort, and four keyed APIs
  (Tavily, Brave, Serper, Google CSE) that join the chain only when their environment variable is
  set. The SearXNG URL lives in the config or the environment, never in the repo.
- The model decides: the pipeline offers one `web_search` tool, runs it only when the model asks,
  caps the queries at `search.max_queries` (default 2), stops at `search.budget_s` (default 20 s,
  page fetch included), and re-renders the system prompt with the results before the final answer.
  A search failure is a note in the answer, never an error that loses it.
- Every result is untrusted data: hits, snippets and the fetched page enter the prompt and the
  tool result inside `<<<UNTRUSTED source=web>>>` blocks that the payload cannot close early, and
  the default prompt requires the URLs used to be cited as plain text. The screenshot is never
  sent to a search provider.
- Local cache: one JSON file per query under `<data-dir>/search-cache`, TTL from
  `search.cache_ttl_s`, trimmed to `search.cache_max_mb` oldest-first. A repeated question costs
  nothing. The top page is fetched as text only, with a byte cap and a character cap that says so.
- Settings: `coachhud/ui/search_settings.py` is the Search tab — master switch, reorderable
  chain, one field per setting, live chain state, "Test search" (injected tester, no search in
  tests) and "Clear cache". `profiles.<name>.search` is `inherit` / `on` / `off`;
  `--ask --ask-search` and `--ask --ask-no-search` override it for one question.
- `--doctor` reports the chain offline (usable providers, skipped ones and why, cache size) and
  `--doctor --live --search` runs one real query with the usual clean `SKIP` when nothing is
  configured. `--self-test` exercises the chain, the cache, the HTML parsers, the page text and a
  full tool round through the pipeline, offline.
- Adapters: all four families now encode tool results back to the model (OpenAI `role: tool`,
  Anthropic `tool_result` blocks, Gemini `functionResponse` parts), so the tool round works on any
  of them; golden tests assert the wire shape of each.
- New `[search]` keys (`chain`, `budget_s`, `cache_max_mb`, `fetch_max_bytes`, the key environment
  variables, the CSE engine id) and the per-profile switch; regenerated configuration reference.
  No new dependency.

### Added — shared memory

- `coachhud/memory/`: one interface (`remember`, `recall`, `forget`, `export`, `import`) over two
  backends: a local SQLite file at `<data-dir>/memory.db` ranked with `sqlite-vec` when the
  extension is available (and with plain cosine otherwise), or Chroma over HTTP
  (`memory.chroma_url`, env `COACH_CHROMA_URL`) to share the same notes across machines. The
  local backend is the default and needs no service.
- Collections: `global` for preferences, `profile:<name>` per game, `session` for the current
  run. Each one has a toggle and a weight, and retrieval merges the selected ones by
  `score * weight`. Memory is off by default (`memory.enabled = false`, safe mode forces it off);
  `profiles.<name>.memory` can turn it on per game and `--ask --ask-memory` /
  `--ask --ask-no-memory` override it for one question.
- Write path: text only — never a screenshot, never a frame. The text is redacted at runtime
  (API-key patterns, private addresses, e-mail, absolute user paths) before the hash, dedupe by
  content hash refreshes the existing entry instead of adding a twin, `ttl_days` expires old
  notes and `max_entries` evicts the oldest beyond the cap. Writes happen on an explicit
  "remember this" or, with `memory.autocapture`, as a short `Q: … / A: …` summary after an
  answer.
- Retrieval: top-k above `memory.min_similarity`, injected as an untrusted block labelled with
  each note's age. Nothing at all is injected when memory is off, and a broken backend is a note
  in the answer, never a lost answer.
- Embeddings: a catalog provider that declares `embeddings: yes` (`memory.embeddings =
  provider`, OpenAI-compatible `/embeddings` endpoint implemented) or a deterministic local
  hashing embedder that keeps tests and offline use working with no network and no model.
- UI: `coachhud/ui/memory_settings.py` is the Memory tab — master switch, backend and embeddings
  choice, the guards above, one weight per collection, and a browser that lists, filters, edits,
  deletes, deletes-all and exports/imports JSON. The tabs are hidden behind the headless-safe
  import guard, so nothing changes for `--self-test`.
- `--doctor` reports the selected backend, its size and the embedder offline and creates no file;
  `--doctor --live --memory` stores, recalls and deletes a probe note, with the usual clean
  `SKIP` when memory is off. `--self-test` covers dedupe, redaction, eviction, collections,
  weights, export/import and the fenced prompt block, offline.
- New `[memory]` keys (`db_path`, `collections`, `weights`, `ttl_days`, `dedupe`, `embeddings`,
  `embeddings_model`) plus `embeddings_path` in the provider catalog; regenerated configuration
  reference.

### Added — MCP tools

- `coachhud/mcpclient/`: a client for the official `mcp` SDK over `stdio` and streamable HTTP
  (plus `sse`), with every server lifecycle explicit — start on demand, health check, restart,
  stop. Nothing is started at import time and a server the user did not enable is never touched.
- `[[mcp.servers]]` tables with `id`, `label`, `transport`, `command`/`args`/`env`/`cwd`,
  `url`/`headers`, `enabled`, `startup` (`on_demand` | `manual`), `timeout_s`, `allowlist_mode`,
  `exclude`, `max_output_chars`, `note` and a per-tool rule table (`policy`, `description`,
  `note`, `read_only`, `max_output_chars`). `${VAR}` references are expanded at start time, so
  no token has to live in the file. Parsing reports every problem at once, and the configuration
  validation runs it, so a malformed server fails `--dump-config` instead of a request.
- Policy engine: `auto` / `ask` / `deny` per tool, `ask` by default, a mutating tool needing a
  confirmation before `auto`, an allowlist mode and an explicit exclude list. A tool set to
  `ask` without an approver is refused, never silently run, and a failing approver is a refusal.
- Fair-play denylist in `coachhud/security/policy.py`: tool names — and the property names of
  their input schema — that look like input synthesis, process or memory access or screen
  control are refused whatever the configuration says. The MCP settings screen shows such a tool
  as `denied` with the policy locked, and a config that tries to enable one fails validation.
- Guards: at most `mcp.max_tool_iterations` rounds per request (cap 8), a sliding
  `mcp.max_calls_per_hour` budget shared by every server, `mcp.call_timeout_s` per call (a
  timeout fails the call, not the app) and `mcp.output_char_cap` with a visible truncation
  notice. SDK-level request timeouts are mapped to our own typed error, and a short configured
  timeout no longer makes the handshake impossible.
- Untrusted by construction: a tool output is truncated and fenced as
  `<<<UNTRUSTED source=mcp-<server>>>` before the model reads it, the declaration warns the model
  the result is data, and no tool ever receives the screenshot.
- Per-call JSONL log in `<data-dir>/logs/mcp-calls.jsonl`: server, tool, policy, status, the
  argument *keys* with a short digest and never the values, duration, result size and whether it
  was truncated, all through runtime redaction; the server's own stderr goes to a separate file
  so third-party noise never looks like app output.
- Pipeline: the enabled tools join `web_search` in the same tool round, the round limit counts
  both, approval failures and tool errors become notes on the answer, and the JSONL request log
  records which tools ran.
- UI: `coachhud/ui/mcp_settings.py` is the MCP tab — status badges, add/duplicate/remove, test
  connection, transport-specific validation, and the tool matrix with the policy selector.
- CLI: `coachhud --mcp list | --mcp tools <id> | --mcp test <id>` (with `--mcp-server`), the
  `--ask-tools` / `--ask-no-tools` override, `--doctor` reporting the servers and guards offline,
  and `--doctor --live --mcp` completing the handshake with every enabled server.
- Tests: `tests/fixtures/fake_mcp_server.py` (three tools: `echo`, `add_numbers`, `always_fail`)
  driven over the real SDK for the handshake, discovery, a call, a failure, a timeout and the
  full pipeline round; the rest of the suite is offline with a fake session. `--self-test`
  covers the denylist, the specs, the budget and the log. No new dependency.

## [0.7.0] - 2026-12-13

### Added — ask pipeline

- `coachhud/pipeline/`: one ask, end to end. Capture of the attached window, context assembly,
  system-prompt rendering, the provider request, delivery on the configured channels and one
  JSONL request line. `Pipeline.ask` is the single entry point the GUI, the triggers and the CLI
  share; one request is in flight at a time and a second caller gets `PipelineBusy` instead of a
  doubled bill.
- Editable system prompt: `coachhud/prompts/coach.default.md` ships the role, the output
  contract, the fair-play limits and the untrusted-content rules. Layers resolve profile
  override → global override → default; `--prompt`, `--prompt-set`, `--prompt-diff` and
  `--prompt-reset` work today, the GUI editor lands with M11. An override records the app
  version that saved it: a newer default reports *default updated* with a diff and never
  overwrites the user's text.
- Prompt templates validated like the channel templates: they must compile, only the eleven
  documented variables are allowed and an unknown one is named in the error before any request
  is sent. A test asserts the shipped default still states the untrusted-content rules.
- `coachhud/security/`: the fence builder that every foreign text goes through
  (`<<<UNTRUSTED source=...>>>`), unable to be closed early by its own payload, and the runtime
  redaction (provider keys, bearer tokens, private addresses, internal hostnames, e-mail
  addresses, absolute user paths) that runs before a log line or a memory entry is written.
- Context for an ask: `pipeline.context_files` (fenced per file, size-capped, missing files
  reported), the clipboard read only on explicit request through the documented Win32 or
  desktop helper (`--ask-clipboard`), and the last `pipeline.history_turns` question/answer
  pairs, all as untrusted blocks.
- Request log: one redacted JSONL line per ask in the data folder (`time`, build, profile,
  provider, sizes, frame size, tokens, latency, delivery report, notes), trimmed to
  `pipeline.log_max_entries`. Screenshots are never logged.
- CLI: `coachhud --ask [QUESTION]` with `--ask-no-frame`, `--ask-clipboard` and `--ask-deliver`,
  printing the answer plus the facts about the request. `--doctor` reports the prompt in use,
  `--self-test` exercises the fence, the redaction, the prompt layers and a full offline ask.
- New `[pipeline]` configuration section and the prompt version keys; regenerated configuration
  reference. No new dependency.

### Added — triggers

- `coachhud/triggers/`: *Ask now* as one callable, the optional hotkey and continuous mode,
  wired to a single ask function. The package only decides *when* the model is asked.
- One ask in flight at a time and a configurable minimum spacing
  (`triggers.ask_min_interval_s`, default 2 s), so a double click or a bouncing key cannot spend
  the budget twice; an ask with no attached window is refused, not queued.
- Hotkey as data: an accelerator parser (`Ctrl+Alt+H`, `F9`, `Shift+Page Up`, forgiving
  spelling) that rejects plain keys, unknown modifiers, unknown keys, duplicates and empty
  parts with the fix in the message. Binding on Windows through the documented, non-elevated
  `RegisterHotKey` call and a message-pump thread — no keyboard hook, no input synthesis; the
  `NullHotkeyBackend` explains why other platforms cannot bind yet, and the button keeps working.
- Continuous mode behind guards that cannot be configured away: off by default, forced off on
  `online` profiles with a warning, requires an attached window, interval clamped to 5–600 s, a
  bounded ask count (`continuous_max_asks`), stops on the first error
  (`continuous_stop_on_error`), pause/resume and a clean thread shutdown.
- Four new configuration keys under `[triggers]`, plus `ask_hotkey` validated by a new `hotkey`
  field type at load time; regenerated configuration reference.
- `coachhud --triggers` prints Ask now, the resolved hotkey, the continuous state and the profile
  context; `--doctor` reports the same facts on one line and `--self-test` exercises the parser,
  the debounce, the ask cap and the online refusal offline.
- Documentation: `docs/triggers` in English and Italian, with the accelerator rules, the
  platform binding table, the guard list and the fair-play note.

### Added — delivery

- Delivery subsystem behind one contract: `panel`, `toast`, `tts`, `history` and `clipboard`
  channels, each with its own template and brevity limit, routed by `DeliveryRouter` with one
  result per channel and a failing channel that never stops the others.
- Overlay panel: six anchors plus explicit x/y, monitor selection, safe margin, width, opacity,
  border, shadow, fade-in, auto-hide, click-through, always-on-top and no-activate; clamped
  inside the monitor, plain text only, hidden when no window is attached.
- Toast stack: corner, duration, queue cap, stacking or replace, line cap, optional sound;
  dropped instead of drawn over the screen edge.
- Voice: the system voice (Windows `SpeechSynthesizer`, `spd-say` on Linux) or an
  OpenAI-compatible `/audio/speech` endpoint, with rate, volume, an instant mute and a worker
  that never blocks the caller.
- History: `history.jsonl` in the per-user data directory, text only, cap with atomic trim,
  search across question/answer/game/profile, JSON and Markdown export.
- Clipboard channel: Qt when the app runs, `clip` on Windows, `wl-copy`/`xclip`/`xsel` on Linux;
  write-only, never a background reader.
- Channel templates with documented variables, unknown variables rejected, answers flattened to
  plain text (HTML stripped, markdown links turned into `label (url)`) and every truncation
  announced with a visible notice.
- Themes as data: `visual-studio-dark` (default) and `high-contrast` token sets with a strict
  loader and validator; no module hardcodes a colour, the window picker paints with the same
  tokens, and tests check contrast and a stray-colour scan.
- 30+ new configuration keys for delivery (`panel_*`, `toast_*`, `tts_*`, `history_*`,
  `clipboard_*`, `app.reduced_motion`) and the regenerated configuration reference.
- `--self-test` covers delivery end to end with fake channels, `--doctor` reports channels,
  theme and panel position, and the test suite covers templates, anchors, history, both voices,
  clipboard backends, the router and the no-focus guarantees (Windows foreground window
  included).
- Documentation: the README and the site home now show a real capture of the panel and a toast,
  rendered from this build on a headless X display over a synthetic placeholder window.

### Fixed

- `windows-capture` compatibility with the 2.x decorator API (`event` handlers,
  `start_free_threaded()` without arguments) and a `window_hwnd` target instead of a
  title match; the dependency floor is now `windows-capture>=2.0`.
- Win32 enumeration now passes a real `WINFUNCTYPE` callback to `EnumWindows`, so
  `--doctor` and `--self-test` work on Windows.
- The `mss` grabber honours a display check only when it is not given an injected
  backend, so its region and conversion tests run headless as intended.

### Added

- Provider catalog as data: `coachhud/catalog/providers/*.toml` with a strict
  loader (required keys, family, tier, auth, https docs URL, model presets,
  capability flags, one default model, tier C off by default) and the bundled
  entries `openai`, `anthropic`, `gemini`, `bedrock` and the `litellm-hybrid`
  vision test profile.
- Four request families behind the existing provider contract:
  `openai_compatible` (bearer or Azure `api-key` + `api-version`, images as data
  URLs, reasoning fallback, tool calls), `anthropic` (Messages API, system field,
  image blocks), `gemini` (`:generateContent`, inline data, function calls) and
  `bedrock` (`InvokeModel` signed with a stdlib AWS SigV4 implementation,
  Anthropic-compatible body).
- One HTTP transport for every adapter: timeouts, one retry with jitter on 5xx
  and timeouts, never on 4xx, and error messages that say what to check for 401,
  403, 404, 429 and 400.
- API keys resolved keyring first, then the provider environment variable, then an
  opt-in plaintext config value; `--doctor` reports where the key comes from.
- `--doctor --live`: model list, the configured model and a minimal completion,
  plus a synthetic frame with `--vision`; `SKIP` with exit 0 when no key or no live
  provider is configured.
- Golden request/response tests for all four families against a mock transport,
  SigV4 derivation checked against the AWS documented value, and key-resolution
  tests (keyring, environment, plaintext, missing) — all offline.

- Full provider catalog as data: 44 `coachhud/catalog/providers/*.toml` entries across
  tier A (17 official APIs), tier B (21 gateways and self-hosted servers, keyless
  local endpoints included) and tier C (6 best-effort subscription bridges, off by
  default with a warning), each with auth, model presets, capability flags and a
  public docs link.
- `coachhud --providers` prints the capability matrix: id, tier, vision,
  embeddings, state, family and default model.
- `scripts/gen-provider-docs.py` generates `docs/providers/index.md` from the
  catalog and takes `--check`; the gate chain and CI fail when the page is stale.
- Provider picker dialog: catalog-driven, grouped by tier, filterable, with a detail
  pane; local providers authenticate with nothing and text-only models (vision `no`)
  drop the captured frame instead of sending a rejected request, with a visible
  text-only notice.

### Added — capture and window targeting

- Window enumeration through documented user-mode APIs only: `Win32Enumerator`
  (user32 metadata plus the executable name through a limited-information query),
  `X11Enumerator` (libX11 through ctypes, `WM_CLASS` and `_NET_WM_PID` included) and
  `FakeEnumerator` for tests, CI and `--self-test`; minimized and noise windows are
  filtered, Wayland and headless sessions are refused with an explanation.
- Window identity stored as data: process name, window class, optional title pattern
  and the native handle as a cache; a stale handle falls back to the constraints and a
  missing window is reported instead of substituting another one.
- Real grabbers: `mss` grabs the attached window's client rectangle (X11 and Windows)
  and `windows-capture` uses Windows Graphics Capture, with the library imported
  lazily and a visible fallback to `mss` when it cannot load; frames are downscaled to
  `capture.max_width`, never upscaled, and never written to disk unless asked.
- OBS-style window picker: filterable list, live preview of the selected window,
  click-through highlight border that never takes focus, and an explicit Attach that
  stores the identity in the configuration.
- CLI: `--list-windows` prints handle, process, class, size and title; `--capture`
  grabs and reports one frame; `--capture-save PATH` writes it as PNG on explicit
  request. `--self-test` gains a window-picker check (11 total) and `--doctor` gains a
  `windows` line plus honest `SKIP` when no display is reachable.
- Tests for targets, identity, grabbers, picker model and the offscreen dialog, plus an
  import-allowlist test that fails if `capture`/`picker` import anything outside a
  declared set or pull `mss`/`windows_capture`/Qt in at import time.
- Documentation: `docs/window-targeting.md` in English and Italian, linked in the nav.

## [0.4.1] - 2026-12-13

### Fixed

- `windows-capture` compatibility with the 2.x decorator API (`event` handlers,
  `start_free_threaded()` without arguments) and a `window_hwnd` target instead of a
  title match; the dependency floor is now `windows-capture>=2.0`.
- Win32 enumeration now passes a real `WINFUNCTYPE` callback to `EnumWindows`, so
  `--doctor` and `--self-test` work on Windows.
- The `mss` grabber honours a display check only when it is not given an injected
  backend, so its region and conversion tests run headless as intended.

### Added

- Provider catalog as data: `coachhud/catalog/providers/*.toml` with a strict
  loader (required keys, family, tier, auth, https docs URL, model presets,
  capability flags, one default model, tier C off by default) and the bundled
  entries `openai`, `anthropic`, `gemini`, `bedrock` and the `litellm-hybrid`
  vision test profile.
- Four request families behind the existing provider contract:
  `openai_compatible` (bearer or Azure `api-key` + `api-version`, images as data
  URLs, reasoning fallback, tool calls), `anthropic` (Messages API, system field,
  image blocks), `gemini` (`:generateContent`, inline data, function calls) and
  `bedrock` (`InvokeModel` signed with a stdlib AWS SigV4 implementation,
  Anthropic-compatible body).
- One HTTP transport for every adapter: timeouts, one retry with jitter on 5xx
  and timeouts, never on 4xx, and error messages that say what to check for 401,
  403, 404, 429 and 400.
- API keys resolved keyring first, then the provider environment variable, then an
  opt-in plaintext config value; `--doctor` reports where the key comes from.
- `--doctor --live`: model list, the configured model and a minimal completion,
  plus a synthetic frame with `--vision`; `SKIP` with exit 0 when no key or no live
  provider is configured.
- Golden request/response tests for all four families against a mock transport,
  SigV4 derivation checked against the AWS documented value, and key-resolution
  tests (keyring, environment, plaintext, missing) — all offline.

- Full provider catalog as data: 44 `coachhud/catalog/providers/*.toml` entries across
  tier A (17 official APIs), tier B (21 gateways and self-hosted servers, keyless
  local endpoints included) and tier C (6 best-effort subscription bridges, off by
  default with a warning), each with auth, model presets, capability flags and a
  public docs link.
- `coachhud --providers` prints the capability matrix: id, tier, vision,
  embeddings, state, family and default model.
- `scripts/gen-provider-docs.py` generates `docs/providers/index.md` from the
  catalog and takes `--check`; the gate chain and CI fail when the page is stale.
- Provider picker dialog: catalog-driven, grouped by tier, filterable, with a detail
  pane; local providers authenticate with nothing and text-only models (vision `no`)
  drop the captured frame instead of sending a rejected request, with a visible
  text-only notice.

### Added — capture and window targeting

- Window enumeration through documented user-mode APIs only: `Win32Enumerator`
  (user32 metadata plus the executable name through a limited-information query),
  `X11Enumerator` (libX11 through ctypes, `WM_CLASS` and `_NET_WM_PID` included) and
  `FakeEnumerator` for tests, CI and `--self-test`; minimized and noise windows are
  filtered, Wayland and headless sessions are refused with an explanation.
- Window identity stored as data: process name, window class, optional title pattern
  and the native handle as a cache; a stale handle falls back to the constraints and a
  missing window is reported instead of substituting another one.
- Real grabbers: `mss` grabs the attached window's client rectangle (X11 and Windows)
  and `windows-capture` uses Windows Graphics Capture, with the library imported
  lazily and a visible fallback to `mss` when it cannot load; frames are downscaled to
  `capture.max_width`, never upscaled, and never written to disk unless asked.
- OBS-style window picker: filterable list, live preview of the selected window,
  click-through highlight border that never takes focus, and an explicit Attach that
  stores the identity in the configuration.
- CLI: `--list-windows` prints handle, process, class, size and title; `--capture`
  grabs and reports one frame; `--capture-save PATH` writes it as PNG on explicit
  request. `--self-test` gains a window-picker check (11 total) and `--doctor` gains a
  `windows` line plus honest `SKIP` when no display is reachable.
- Tests for targets, identity, grabbers, picker model and the offscreen dialog, plus an
  import-allowlist test that fails if `capture`/`picker` import anything outside a
  declared set or pull `mss`/`windows_capture`/Qt in at import time.
- Documentation: `docs/window-targeting.md` in English and Italian, linked in the nav.

## [0.4.0] - 2026-12-13

### Added

- Provider catalog as data: `coachhud/catalog/providers/*.toml` with a strict
  loader (required keys, family, tier, auth, https docs URL, model presets,
  capability flags, one default model, tier C off by default) and the bundled
  entries `openai`, `anthropic`, `gemini`, `bedrock` and the `litellm-hybrid`
  vision test profile.
- Four request families behind the existing provider contract:
  `openai_compatible` (bearer or Azure `api-key` + `api-version`, images as data
  URLs, reasoning fallback, tool calls), `anthropic` (Messages API, system field,
  image blocks), `gemini` (`:generateContent`, inline data, function calls) and
  `bedrock` (`InvokeModel` signed with a stdlib AWS SigV4 implementation,
  Anthropic-compatible body).
- One HTTP transport for every adapter: timeouts, one retry with jitter on 5xx
  and timeouts, never on 4xx, and error messages that say what to check for 401,
  403, 404, 429 and 400.
- API keys resolved keyring first, then the provider environment variable, then an
  opt-in plaintext config value; `--doctor` reports where the key comes from.
- `--doctor --live`: model list, the configured model and a minimal completion,
  plus a synthetic frame with `--vision`; `SKIP` with exit 0 when no key or no live
  provider is configured.
- Golden request/response tests for all four families against a mock transport,
  SigV4 derivation checked against the AWS documented value, and key-resolution
  tests (keyring, environment, plaintext, missing) — all offline.

- Full provider catalog as data: 44 `coachhud/catalog/providers/*.toml` entries across
  tier A (17 official APIs), tier B (21 gateways and self-hosted servers, keyless
  local endpoints included) and tier C (6 best-effort subscription bridges, off by
  default with a warning), each with auth, model presets, capability flags and a
  public docs link.
- `coachhud --providers` prints the capability matrix: id, tier, vision,
  embeddings, state, family and default model.
- `scripts/gen-provider-docs.py` generates `docs/providers/index.md` from the
  catalog and takes `--check`; the gate chain and CI fail when the page is stale.
- Provider picker dialog: catalog-driven, grouped by tier, filterable, with a detail
  pane; local providers authenticate with nothing and text-only models (vision `no`)
  drop the captured frame instead of sending a rejected request, with a visible
  text-only notice.

### Added — capture and window targeting

- Window enumeration through documented user-mode APIs only: `Win32Enumerator`
  (user32 metadata plus the executable name through a limited-information query),
  `X11Enumerator` (libX11 through ctypes, `WM_CLASS` and `_NET_WM_PID` included) and
  `FakeEnumerator` for tests, CI and `--self-test`; minimized and noise windows are
  filtered, Wayland and headless sessions are refused with an explanation.
- Window identity stored as data: process name, window class, optional title pattern
  and the native handle as a cache; a stale handle falls back to the constraints and a
  missing window is reported instead of substituting another one.
- Real grabbers: `mss` grabs the attached window's client rectangle (X11 and Windows)
  and `windows-capture` uses Windows Graphics Capture, with the library imported
  lazily and a visible fallback to `mss` when it cannot load; frames are downscaled to
  `capture.max_width`, never upscaled, and never written to disk unless asked.
- OBS-style window picker: filterable list, live preview of the selected window,
  click-through highlight border that never takes focus, and an explicit Attach that
  stores the identity in the configuration.
- CLI: `--list-windows` prints handle, process, class, size and title; `--capture`
  grabs and reports one frame; `--capture-save PATH` writes it as PNG on explicit
  request. `--self-test` gains a window-picker check (11 total) and `--doctor` gains a
  `windows` line plus honest `SKIP` when no display is reachable.
- Tests for targets, identity, grabbers, picker model and the offscreen dialog, plus an
  import-allowlist test that fails if `capture`/`picker` import anything outside a
  declared set or pull `mss`/`windows_capture`/Qt in at import time.
- Documentation: `docs/window-targeting.md` in English and Italian, linked in the nav.

## [0.1.0] - 2026-12-13

### Added

- Project foundations: Python package `coachhud` with a minimal `coachhud --version`
  entry point, MIT license and repository metadata.
- Single, gitignored virtual environment created by `scripts/dev-env.sh` (POSIX) and
  `scripts/dev-env.ps1` (Windows); `scripts/require-venv.py` guards every gate.
- Single test/quality executor `scripts/run_steps.py` (`lint`, `test`, `docs`,
  `hygiene`, `all`) wired to `make check` and `scripts/check.ps1`.
- `scripts/check-hygiene.py`: fails on private IPs and hostnames, key patterns,
  forbidden files, input-synthesis and process-tampering symbols and on any
  elevation request.
- Documentation site (mkdocs-material + mkdocs-static-i18n, English default, Italian
  under `/it/`): home, fair-play notice and support page in both languages.
- GitHub Actions: CI (`quality`, `test` on Linux and Windows, `docs`, `hygiene`,
  `security`, `all-green`) and GitHub Pages deployment; `FUNDING.yml`.

### Added — configuration core

- Declarative configuration schema (`coachhud/config/schema.py`): every key with
  type, default, range, enum choices and description, plus per-profile play
  context (`singleplayer` / `online`).
- Loader with deep merge against the defaults, validation that reports every
  problem at once with its dotted path, schema migrations (version-less files are
  upgraded, files from a newer release are refused) and atomic writes.
- Hot reload: an edited file is picked up on the next check, never applied half-way.
- CLI: `--config`, `--profile`, `--set key=value`, `--dump-config`, `--safe-mode`,
  `--doctor [--live [--vision]] [--search] [--memory] [--mcp]`, `--self-test`,
  `--version`.
- `--doctor`: environment, runtime, config file, writable config and data
  directories, keyring backend, provider, capture backend, delivery channels and
  every optional subsystem, each as PASS / WARN / SKIP / FAIL; offline unless
  `--live`, and `SKIP` with exit 0 when no live provider is configured.
- `--self-test`: ten deterministic headless checks (defaults, round-trip,
  migrations, typed `--set`, validation, safe mode, online profile, echo provider,
  fake grabber, doctor) usable on a packaged binary without a display.
- Offline `echo` provider with the shared provider contract
  (`Completion`, `ToolCall`, `Usage`, typed errors) and a registry ready for the
  family adapters.
- `fake` capture backend producing deterministic synthetic frames, with the
  `Frame` / `Grabber` contract and honest `CaptureUnavailable` for real backends
  that are not wired yet.
- Gate chain extended: `--self-test`, `--doctor`, config round-trip and generated
  docs now run inside `make check` and CI.
- `scripts/gen-config-docs.py` generates `docs/configuration/reference.md` (and
  fails `--check` when stale); `scripts/bump.py` updates pyproject, package and
  CHANGELOG in one idempotent command.
- Documentation: getting-started and configuration pages in English and Italian.

### Notes

- This release is the foundation plus the configuration core: real capture,
  providers, overlay, search, memory and MCP arrive in the following milestones.
  The fair-play rules in `docs/fair-play.md` already describe what the finished
  product will and will not do, and `--doctor` never claims more than it checked.

[Unreleased]: https://github.com/blastbeng/coachhud/compare/v1.50.3...HEAD
[1.50.3]: https://github.com/blastbeng/coachhud/releases/tag/v1.50.3
[1.50.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.50.2
[1.50.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.50.1
[1.50.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.50.0
[1.49.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.49.0
[1.48.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.48.2
[1.48.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.48.1
[1.48.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.48.0
[1.47.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.47.0
[1.46.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.46.0
[1.45.5]: https://github.com/blastbeng/coachhud/releases/tag/v1.45.5
[1.45.4]: https://github.com/blastbeng/coachhud/releases/tag/v1.45.4
[1.45.3]: https://github.com/blastbeng/coachhud/releases/tag/v1.45.3
[1.45.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.45.2
[1.45.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.45.1
[1.45.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.45.0
[1.44.7]: https://github.com/blastbeng/coachhud/releases/tag/v1.44.7
[1.44.6]: https://github.com/blastbeng/coachhud/releases/tag/v1.44.6
[1.44.5]: https://github.com/blastbeng/coachhud/releases/tag/v1.44.5
[1.44.4]: https://github.com/blastbeng/coachhud/releases/tag/v1.44.4
[1.44.3]: https://github.com/blastbeng/coachhud/releases/tag/v1.44.3
[1.44.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.44.2
[1.44.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.44.1
[1.44.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.44.0
[1.43.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.43.1
[1.43.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.43.0
[1.42.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.42.2
[1.42.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.42.1
[1.42.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.42.0
[1.41.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.41.1
[1.41.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.41.0
[1.40.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.40.1
[1.40.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.40.0
[1.39.5]: https://github.com/blastbeng/coachhud/releases/tag/v1.39.5
[1.39.4]: https://github.com/blastbeng/coachhud/releases/tag/v1.39.4
[1.39.3]: https://github.com/blastbeng/coachhud/releases/tag/v1.39.3
[1.39.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.39.2
[1.39.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.39.1
[1.39.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.39.0
[1.38.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.38.2
[1.38.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.38.1
[1.38.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.38.0
[1.37.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.37.1
[1.37.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.37.0
[1.36.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.36.1
[1.36.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.36.0
[1.35.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.35.1
[1.35.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.35.0
[1.34.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.34.0
[1.33.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.33.0
[1.32.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.32.0
[1.31.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.31.0
[1.30.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.30.1
[1.30.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.30.0
[1.29.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.29.0
[1.28.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.28.0
[1.27.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.27.0
[1.26.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.26.0
[1.25.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.25.0
[1.24.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.24.0
[1.23.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.23.0
[1.22.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.22.0
[1.21.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.21.1
[1.21.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.21.0
[1.20.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.20.2
[1.20.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.20.1
[1.20.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.20.0
[1.19.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.19.0
[1.18.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.18.0
[1.17.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.17.2
[1.17.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.17.1
[1.17.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.17.0
[1.16.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.16.0
[1.15.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.15.1
[1.15.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.15.0
[1.14.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.14.0
[1.13.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.13.1
[1.13.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.13.0
[1.12.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.12.0
[1.11.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.11.0
[1.10.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.10.0
[1.9.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.9.0
[1.8.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.8.0
[1.7.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.7.0
[1.6.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.6.0
[1.5.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.5.2
[1.5.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.5.1
[1.5.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.5.0
[1.4.2]: https://github.com/blastbeng/coachhud/releases/tag/v1.4.2
[1.4.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.4.1
[1.3.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.3.0
[1.2.1]: https://github.com/blastbeng/coachhud/releases/tag/v1.2.1
[1.2.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.2.0
[1.1.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.1.0
[1.0.0]: https://github.com/blastbeng/coachhud/releases/tag/v1.0.0
[0.7.0]: https://github.com/blastbeng/coachhud/releases/tag/v0.7.0
[0.4.1]: https://github.com/blastbeng/coachhud/releases/tag/v0.4.1
[0.4.0]: https://github.com/blastbeng/coachhud/releases/tag/v0.4.0
[0.1.0]: https://github.com/blastbeng/coachhud/releases/tag/v0.1.0
