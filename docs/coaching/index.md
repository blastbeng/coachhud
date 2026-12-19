# Coaching

The coach decides *when* CoachHUD asks the model. It never decides what the model answers, and
it never touches the game: no key is pressed, no click is simulated, nothing is observed.

There are three ways to drive it:

| Way | What it is | Default |
| --- | --- | --- |
| The coach loop | Looks at the attached window on an interval and says the next thing to do, inside fixed guards. | On |
| *Ask now* | A button in the app window. One click, one request, any time. | Always available |
| Hotkey | An optional system-wide accelerator that does the same as the button. | Off |

No feature needs a hotkey. The button and the overlay work with no accelerator configured.

## Ask now

Clicking *Ask now* asks one question about the attached window and sends the answer to your
active delivery channels. Two rules keep a double click from spending twice:

- one request in flight at a time — a second click while the model is thinking is ignored, not
  queued;
- a minimum spacing between two asks, `coach.ask_min_interval_s` (default 2 seconds): extra
  clicks and key presses inside that window are ignored.

With no window attached nothing is asked and nothing is shown: the same rule the delivery
channels follow.

## The optional hotkey

```toml
[coach]
ask_hotkey = "Ctrl+Alt+H"   # empty means no hotkey
```

An accelerator is written as one or more modifiers and one key:

| Part | Accepted values |
| --- | --- |
| Modifiers | `Ctrl` (or `Control`), `Alt` (or `Option`), `Shift`, `Win` (or `Meta`, `Super`, `Cmd`) |
| Keys | `A`–`Z`, `0`–`9`, `F1`–`F24`, `Space`, `Tab`, `Enter`, `Escape`, `Backspace`, `Insert`, `Delete`, `Home`, `End`, `Page Up`, `Page Down`, `Left`, `Up`, `Right`, `Down` |

Spelling is forgiving (`ctrl + alt + h` is the same as `Ctrl+Alt+H`) and the canonical form is
what `--triggers` prints. Two limits exist on purpose:

- a plain letter or digit is refused — it would be captured system-wide while the app runs and
  the game would stop receiving it. Add a modifier, or use a function key;
- an unknown modifier, an unknown key, a repeated modifier or an empty part around `+` is a
  configuration error, reported with the fix.

Binding is per platform, and each platform uses the documented user-mode call for it:

| Platform | How | Notes |
| --- | --- | --- |
| Windows | `RegisterHotKey`, the non-elevated call every overlay uses | Works today |
| Linux, X11 | `XGrabKey` on the root window of the display | Grabbed with the CapsLock and NumLock variants too, so a lock key does not disarm it |
| Linux, Wayland | `org.freedesktop.portal.GlobalShortcuts` | The desktop owns the combination and asks once; without that portal the app says which package provides it |

On Windows and on X11 the accelerator is captured while the app runs: while it is active the
game will not receive that combination. Choose one the game does not use, and leave
`ask_hotkey` empty when in doubt. There is no keyboard hook and no typing observation behind
this — CoachHUD registers one combination and receives only that one.

On a Wayland desktop the app never falls back to the X11 grab: a grab on XWayland only sees keys
while an X11 client has focus, so it would not be a system-wide accelerator. The shortcut lands
in the desktop's own settings list under the label *CoachHUD: Ask now*, the desktop asks for
confirmation once, and a desktop that exposes no `GlobalShortcuts` portal is reported in the
*Coaching* page and in `--triggers` with the package that provides it.

If the system refuses the combination — another program already owns it on Windows or X11, or the
permission dialog is cancelled on Wayland — the app says so and keeps working through the button;
a hotkey is never required.

The Linux paths are proved without a keyboard: `tests/test_triggers_linux.py` drives a stand-in
libX11 and an injected session bus, and `tests/test_triggers_x11_live.py` takes a real `XGrabKey`
grab on a real server (the `test-x11` job, under Xvfb) — including the `BadAccess` case, which
without an error trap would abort the process. Nothing synthesises a keystroke, in the tests or in
the app.

### What the app really did

The *Coaching* page shows the live state under the two settings, because a stored value and a
registered accelerator are not the same fact:

| Line | Meaning |
| --- | --- |
| *Hotkey … is bound through …* | The combination is registered in this process right now. |
| *Hotkey … is configured for …; it is bound when the window opens* | The platform can bind it, the window is not open yet (`--triggers` prints this). |
| *Hotkey … was refused: …* | The system refused it — usually another program owns the combination. |
| *Hotkey … is configured but unavailable here: …* | Nothing on this session can bind it (no graphical session, or a Wayland desktop without the GlobalShortcuts portal); *Ask now* still works. |

Saving the settings re-registers the accelerator immediately: the old combination is released
and the new one bound, so the page never describes a process that no longer exists. Closing the
window releases it, so the game gets the combination back.

### Silencing the voice without alt-tabbing

```toml
[coach]
stop_hotkey = "Ctrl+Alt+S"   # empty means no hotkey; the Stop control always works
```

The voice is a delivery channel, and a player whose window sits behind the game cannot reach the
*Stop* control. `coach.stop_hotkey` is a second accelerator, registered on its own, that cuts
the answer being spoken and nothing else: it opens no request, it spends no tokens and it never
touches the game. The same rules apply as for `ask_hotkey` — one modifier plus one key, canonical
form printed by `--triggers`, refused combinations reported and non-fatal — and the *Coaching*
page shows both registrations separately, so a stop hotkey that Windows refused is visible instead
of silently missing.

A *Stop the voice* line with no accelerator (`coach.stop_hotkey` empty) is the normal case:
the button in the answer header is the control, the hotkey is an accelerator on top of it.

## The coach loop

The coach is what CoachHUD is for. While a window is attached it observes the screen on its
own cadence and says the next thing to do — a quest step, a route, an item, where to stand,
which target to hit — grounded in what is on screen *now* and in the advice it already gave in
this session. Typing a question is optional: it becomes an extra focus, never the thing that
starts the coach.

```toml
[coach]
enabled = true                   # on by default, on every profile, online included
tick_interval_s = 4              # how often the screen is looked at; 1-600
max_asks = 0                     # 0 means the coach never stops on its own
stop_on_error = false            # an unreachable provider pauses and retries, it does not stop
change_threshold = 0.02          # share of the frame that must change to count as a new scene
debounce_ticks = 2               # observations a change must persist before advice
advice_min_gap_s = 45            # floor between two pieces of advice
advice_per_minute = 6
advice_per_hour = 60
frames_per_minute = 6            # hard ceiling on frames sent to a remote model
fingerprint_ttl_s = 900          # how long an identical advice stays suppressed
warmup_frames = 2                # no advice until the window has settled
stuck_after_s = 90               # a static screen is reported as stuck, not narrated
ocr_enabled = true               # optional local OCR pass (the [ocr] extra)
ocr_languages = "eng"            # tesseract language codes, e.g. "eng ita"
```

Those keys are global defaults. Any game can pace itself differently with the sparse
`profiles.<name>.coach` table — for example `profiles.<name>.coach.tick_interval_s = 2` for a
turn-based game — and every key left out inherits the `[coach]` value. The *Coaching* tab writes
that table for the active profile; see [Profiles](../profiles.md).

One tick is `observe → decide → advise → cooldown`:

1. **Observe** — one frame of the attached window is captured, downscaled and compared with
   the previous one. No image is written anywhere, and the frame is released after the tick.
   The reading of the frame — a short scene label and the visible text — arrives with the
   model's reply and is kept for that frame, so every tick compares "now" with "before".
2. **Decide** — the pixel change signal is compared with `change_threshold`, and a change in
   the visible text or scene label read by the local OCR pass counts even under the pixel
   threshold; a static screen means silence. A change must then persist for
   `debounce_ticks` observations, so a one-frame flicker that returns to the previous screen
   is ignored. The cooldown, the per-minute and per-hour ceilings and the frames-per-minute
   ceiling are checked before the model is asked anything. The frames-per-minute ceiling counts
   **sends**, not sentences: an advice the fingerprint rejects afterwards has already cost a
   request and a screenshot, so counting the advice instead would let a screen that never
   settles spend the whole budget on answers nobody hears.
3. **Advise** — one request goes to the model with the frame the policy just judged and the
   advice already given; one short message reaches the active channels.
4. **Cooldown** — the floor between two pieces of advice starts when one is produced.

The tick that reaches the model is not a blank slate. The prompt carries three blocks the app
fills from the loop itself: `{{observation}}` (this frame — size, change signal, how long the
screen has been still, the scene label and the visible text (read locally on this frame when the
optional OCR pass is installed, otherwise carried from the previous reply), and at most three
regions the tracker kept in view, described by identity and position and never by a name — see
[Learning](../learning/index.md)),
`{{recent}}` (the bounded window of earlier observations in this sitting, each with the scene it
was and the text that was readable) and `{{advice_history}}` (the advice already given, with its
age and fingerprint).

What the coach is looking at comes from the model that is already looking at it. The prompt asks
for one machine-readable line before the advice:

```
<<<SEEN scene="quest log" text="Find the smith; 0/3 wolves killed">>>
Turn left at the arch, then block.
```

The app strips that line before the advice is shown, spoken, logged or remembered — so the
fingerprint, the dedupe and the correction history all describe the advice the player actually
reads — and stores it on that frame's slot in the observation window. The next tick therefore
knows the quest log is the same one, that the boss is still at 40%, that the menu is open. Nothing
leaves the machine to get that reading. The optional `[ocr]` extra installs a local pass
(`pytesseract` plus the system `tesseract` binary) that reads the frame *before* the request, so
`{{observation}}` can carry the text and a scene label even before the model answers; without the
extra `--doctor` reports `needs setup` and the model that reads the pixels is the only source. When
both exist the model wins: its line replaces the local reading, and a model that forgets the line
still produces advice while the window says plainly what was read locally instead of inventing a
reading. That is what makes
"acknowledge the first advice, do not repeat it" an assertion instead of a hope: `--replay` prints
how many advisories referenced an earlier one. When the model finds nothing worth saying it
answers with the single word `SKIP`, and the tick becomes silence: nothing is shown, spoken,
recorded or remembered.

The guards are in the code, not in the documentation:

| Guard | Behaviour |
| --- | --- |
| On by default | The coach arms itself as soon as a window is attached, on `singleplayer` and `online` profiles alike, cloud or bundled engine. |
| One control | The prominent coach bar on the first screen — and *Coaching* — has the *Stop the coach* / *Start the coach* switch; it pauses or resumes immediately, and the pause is remembered per profile and survives a restart. |
| Warm-up | A loading screen, a cutscene fade or the moment the window appears gets no advice: the first frames only warm the window. |
| Change | Under `change_threshold` with no change in the visible text the screen counts as static and nothing is said. |
| Debounce | A change must persist for `debounce_ticks` observations; a transient flicker that returns to the previous screen is ignored. |
| Cooldown | At least `advice_min_gap_s` between two pieces of advice, plus the per-minute, per-hour and frames-per-minute ceilings. A menu, tutorial, pause or loading scene lowers the cadence: the gap becomes three times the configured value, with a two-minute floor. |
| Dedupe | An advice identical to one given inside `fingerprint_ttl_s` is suppressed: it is not shown, spoken, recorded or remembered. |
| One at a time | A tick while a request is still in flight is dropped and counted, never queued, so a slow model cannot build a backlog of stale advice. |
| Typed pause | Every pause is a state with a visible reason, never a stale "thinking". |
| Attached window | With no window attached nothing is captured and the coach waits. |
| Online profiles | `context = "online"` keeps the coach armed, with a one-time warning that it reads the screen during a live match. |

### The state the indicator shows

| State | Meaning |
| --- | --- |
| `armed` | Running, nothing observed yet. |
| `observing` | Frames are being compared; no advice was due. |
| `thinking` | One request is in flight. |
| `advising` | The last request produced advice. |
| `paused` | A typed pause, with its reason on screen and in `--doctor`. |

The pause reasons are fixed, because a pause must never look like a crash:

| Reason shown | Cause | How it ends |
| --- | --- | --- |
| `user paused` | The Stop control was clicked. | Start, or the profile is resumed later. |
| `target lost or minimised` | The attached window vanished or was minimised. | Re-attach the window. |
| `exclusive fullscreen` | The grabber produced no frame and the window covers its whole monitor, read from the window geometry. | Switch the game to borderless: the coach retries alone. |
| `provider unreachable (retrying in Ns)` | A typed provider failure. | The loop retries alone after the delay. |
| `budget exhausted` | The session spend ceiling was reached. | Raise the ceiling or start a new session. |
| `safe-mode` | Safe mode forces every optional subsystem off. The loop enters this pause before its first tick, so nothing is captured, and the switch cannot lift it. | Leave safe mode. |
| `model unloaded` | The server manager unloaded the bundled model to free memory, and the loop is told at once instead of waiting for a request to fail. | The retry returns to observing and the next ask starts the server again. |
| `needs setup` | No usable model is configured. | Finish the model setup. |

A pause belongs to the profile it was made on: it is written to `coach.paused_profiles`, so
closing the app and attaching the same game again keeps the coach quiet until you press Start,
and `--triggers` and `--doctor` report `paused: user paused` instead of claiming it is armed.

It is never an autopilot: it does not press keys, does not play, and the answer reaches you
through the channels you chose. The first screen shows the loop and its switch; the *Coaching*
page shows the same state with the accelerator line, the advice count, the suppressed and
dropped counters, and the exact pause reason.

The loop has been proved on recorded footage: `scripts/coach-replay.py` runs it over a frame
directory with a fake clock, and `coachhud --coach [--ticks N]` drives the same loop over the
synthetic grabber. `--ticks N` counts **advisories**, not scheduler ticks: the loop keeps
ticking until it has collected N of them, and stops early when the frames or the session budget
run out — which is why a run of `--ticks 9` can print seven advisories and the pause reason that
ended it. `--self-test` checks the warm-up, the debounce, the change threshold, the cooldown,
the dedupe and the typed pause without a display, a network or a real key.

## Inspect the configuration

```sh
coachhud --triggers
```

```
ask          Ask now button (always available)
hotkey       none configured
stop_hotkey  none configured (Stop control only)
continuous   armed, waits for an attached window (profile singleplayer)
profile      default (singleplayer)
interval     4s, no ask cap
guards       change threshold 0.02, debounce 2 tick(s), 6/min and 60/h advice caps, 6 frame(s)/min to the model, stuck after 90s
```

The `guards` row is the pacing clause in one place: the share of the frame that must change,
both advice caps, the ceiling on frames sent to the model and the silence that counts as stuck.
`--doctor` prints the same numbers on its `coach:` line.

The continuous line reports the configuration, not a run: the coach is *armed* on every profile
and starts on its own once a window is attached. While it runs the same line reads
`observing every 4s, N advice given, no ask cap, profile singleplayer`, and a typed pause adds
`, paused: <reason>`. `--doctor` prints the same facts on one line, and `--self-test` exercises
the parser, the debounce, the coach policy and the online warning without a display, a network
and a real key.

## Fair play

A hotkey is an accelerator for a person, not a way for the app to act: CoachHUD never
synthesises input, never hooks the keyboard and never plays for you. Continuous mode repeats a
*question*, not an action. Read [fair play](../fair-play.md) for the boundaries and for the
residual risks that stay with you under each game's terms.

## Related settings

| Key | Meaning |
| --- | --- |
| `coach.ask_hotkey` | Optional accelerator; empty means no hotkey. |
| `coach.ask_min_interval_s` | Minimum spacing between two asks; default 2 seconds. |
| `coach.enabled` | Whether the coach may start. |
| `coach.tick_interval_s` | Seconds between two looks at the screen; clamped to 1–600. |
| `coach.max_asks` | Advice in one run; `0` means the coach never stops on its own. |
| `coach.stop_on_error` | Stop on the first failed ask instead of a typed pause with backoff. |
| `coach.paused_profiles` | The profiles whose coach the player paused, remembered across restarts. |
| `coach.change_threshold` | Share of the frame that must change, or the visible text that must differ, to count as a new scene. |
| `coach.debounce_ticks` | Observations a change must persist before advice; `1` disables debounce. |
| `coach.advice_min_gap_s` | Cooldown floor between two pieces of advice. |
| `coach.fingerprint_ttl_s` | How long an identical advice stays suppressed; `0` switches dedupe off. |
| `profiles.<name>.context` | `singleplayer` (default) or `online`; both keep the coach armed, with a warning on `online`. |
