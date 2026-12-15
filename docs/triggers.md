# Triggers

Triggers decide *when* CoachHUD asks the model. They never decide what it answers, and they
never touch the game: no key is pressed, no click is simulated, nothing is observed.

There are three triggers:

| Trigger | What it is | Default |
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
- a minimum spacing between two asks, `triggers.ask_min_interval_s` (default 2 seconds): extra
  clicks and key presses inside that window are ignored.

With no window attached nothing is asked and nothing is shown: the same rule the delivery
channels follow.

## The optional hotkey

```toml
[triggers]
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

Binding is per platform:

| Platform | How | State |
| --- | --- | --- |
| Windows | `RegisterHotKey`, the documented, non-elevated call every overlay uses | Works today |
| Linux (X11 and Wayland) | No system-wide accelerator in this build | *Ask now* is the trigger; the GlobalShortcuts portal is tracked |

On Windows the accelerator is captured while the app runs and is bound: while it is active the
game will not receive that combination. Choose one the game does not use, and leave
`ask_hotkey` empty when in doubt. There is no keyboard hook and no typing observation behind
this — CoachHUD registers one combination and receives only that.

If Windows refuses the combination because another program already owns it, the app says so and
keeps working through the button; a hotkey is never required.

### What the app really did

The *Triggers* page shows the live state under the two settings, because a stored value and a
registered accelerator are not the same fact:

| Line | Meaning |
| --- | --- |
| *Hotkey … is bound through …* | The combination is registered in this process right now. |
| *Hotkey … is configured for …; it is bound when the window opens* | The platform can bind it, the window is not open yet (`--triggers` prints this). |
| *Hotkey … was refused: …* | The system refused it — usually another program owns the combination. |
| *Hotkey … is configured but unavailable here: …* | This platform has no system-wide accelerator; *Ask now* still works. |

Saving the settings re-registers the accelerator immediately: the old combination is released
and the new one bound, so the page never describes a process that no longer exists. Closing the
window releases it, so the game gets the combination back.

## The coach loop

The coach is what CoachHUD is for. While a window is attached it looks at the screen again on
an interval and tells you the next thing to do — a quest step, a route, an item, where to stand,
which target to hit — grounded in what is on screen *now* and in the advice it already gave in
this session. Typing a question is optional: it becomes an extra focus, never the thing that
starts the coach.

```toml
[triggers]
continuous_enabled = true        # on by default, on every profile
continuous_interval_s = 30       # minimum 5, maximum 600
continuous_max_asks = 20         # one run stops after this many asks
continuous_stop_on_error = true  # stop on the first failed ask
```

Each tick asks a coaching question ("look at the screen now, give the single next thing, build
on the advice already given"), not the question you typed, so two ticks never produce two copies
of the same sentence. The advice the coach already gave comes back as the history block; if the
screen has not changed, the answer says which checkpoint is still open instead of repeating the
plan.

The guards are in the code, not in the documentation:

| Guard | Behaviour |
| --- | --- |
| On by default | The coach arms itself as soon as a window is attached. |
| One switch | *Stop the coach* on the first screen or on *Triggers* silences it; a stop is remembered, attaching another window does not talk over you. |
| Online profiles | `context = "online"` runs the coach like any other profile, with a warning that it keeps reading the screen during a live match. |
| Attached window | With no window attached the timer never starts and says why. |
| Interval floor | Below 5 seconds the interval is raised to 5. |
| Ask cap | The run stops after `continuous_max_asks` asks. |
| Errors | The first failed ask stops the run by default, so a broken key does not burn the budget. |
| One at a time | A tick while a request is still in flight is skipped, not queued. |

It is never an autopilot: it does not press keys, does not play, and the answer reaches you
through the channels you chose. Pause and resume keep the ask count; stopping starts from zero
next time. The loop is per run: closing the app ends it.

The first screen shows the loop and its switch; the *Triggers* page shows the same state with
the accelerator line, the ask count (`{asks} of {max}`) and the exact reason it stopped.

## Inspect the configuration

```sh
coachhud --triggers
```

```
ask         Ask now button (always available)
hotkey      Ctrl+Alt+H configured, unavailable on this platform
continuous  off (profile online)
profile     default (online)
interval    30s, max 20 asks
```

`--doctor` prints the same facts on one line, and `--self-test` exercises the parser, the
debounce, the ask cap and the online refusal without a display, a network or a real key.

## Fair play

A hotkey is an accelerator for a person, not a way for the app to act: CoachHUD never
synthesises input, never hooks the keyboard and never plays for you. Continuous mode repeats a
*question*, not an action. Read [fair play](fair-play.md) for the boundaries and for the
residual risks that stay with you under each game's terms.

## Related settings

| Key | Meaning |
| --- | --- |
| `triggers.ask_hotkey` | Optional accelerator; empty means no hotkey. |
| `triggers.ask_min_interval_s` | Minimum spacing between two asks; default 2 seconds. |
| `triggers.continuous_enabled` | Whether the timer may start. |
| `triggers.continuous_interval_s` | Seconds between asks; clamped to 5–600. |
| `triggers.continuous_max_asks` | Asks in one continuous run. |
| `triggers.continuous_stop_on_error` | Stop the run on the first failed ask. |
| `profiles.<name>.context` | `singleplayer` (default) or `online`, which forces continuous mode off. |
