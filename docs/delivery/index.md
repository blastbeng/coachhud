# Delivery

Delivery answers one question: *how does the model talk to the player without interfering with
the game?* Five channels share one contract. Every answer is plain text, every channel shows
nothing when no window is attached, and no channel ever takes focus from the game or intercepts
a click meant for it.

![Panel top-right and toast bottom-right over Path of Exile 2](../assets/screenshots/overlay-panel.png)

*The panel and one toast from the shipped build, over a real single-player session: the advice
answers the quest tracker visible on the right, and the game kept the keyboard and the mouse.*

## Channels

| Channel | What it does | Key settings |
| --- | --- | --- |
| `panel` | A persistent overlay panel that stays until the next answer. | `panel_anchor`, `panel_monitor`, `panel_width`, `panel_opacity`, `panel_max_lines`, `panel_auto_hide_s` |
| `toast` | Short-lived popup that disappears on its own. | `toast_monitor`, `toast_corner`, `toast_duration_ms`, `toast_max_queue`, `toast_stack`, `toast_max_lines` |
| `tts` | Speaks the answer through a voice; never blocks. | `tts_enabled`, `tts_backend`, `tts_voice`, `tts_voices`, `tts_rate`, `tts_volume`, `tts_max_chars`, `tts_sentences`, `tts_spell_numbers` |
| `history` | Appends every answer to a local, searchable file. | `history_max_entries`, `history_template` |
| `clipboard` | Keeps the last answer on the clipboard. | `clipboard_copy`, `clipboard_template` |

`delivery.channels` lists the active ones, for example:

```toml
[delivery]
channels = ["panel", "toast"]
```

The clipboard channel is allowed only when `delivery.clipboard_copy = true`, and the voice only
when `delivery.tts_enabled = true`: turning a channel on in the list never surprises you by
copying or speaking.

## Keeping the coach quiet on one channel

The coach pushes its advice on its own, and some channels are better kept for the questions you
type. `delivery.coach_muted` names them: the channel stays active — an ask still uses it — and
only the advice the loop produces skips it.

```toml
[delivery]
channels = ["panel", "tts"]
coach_muted = ["tts"]   # the voice speaks only when you ask
```

The same list is a checklist on the *Coaching* page, next to the continuous switch, because that
is where the coach lives. Empty means "the coach may speak everywhere", so a channel you enable
later is never silently left out.

## Templates and brevity

Each channel has its own template and its own limit, so a panel can show six lines while a toast
shows one or two and the voice reads a few hundred characters:

```toml
[delivery]
panel_template = "{{game}} — {{answer}}"
toast_template = "{{answer}}"
panel_max_lines = 6
toast_max_lines = 2
tts_max_chars = 600
```

Available variables in every template:

| Variable | Meaning |
| --- | --- |
| `{{answer}}` | The model's answer. |
| `{{question}}` | What you asked. |
| `{{game}}` | The game name of the active profile. |
| `{{profile}}` | The profile name. |
| `{{provider}}`, `{{model}}` | Who answered. |
| `{{channel}}` | The channel rendering the text. |
| `{{max_lines}}` | The line cap applied to this channel. |
| `{{time}}` | When the answer was produced. |

An unknown variable is an error, not a silent empty string. Everything cut off says so: the
panel ends with `… (3 more lines not shown)`, a capped text with `… (truncated)`.

The answer is untrusted data. Before it reaches a channel it is flattened to plain text: HTML
tags are removed, markdown links become `label (url)` and bare URLs stay plain text. Nothing is
ever rendered clickable, and a link in an answer cannot launch anything.

## The overlay panel

The panel is a frameless, translucent, always-on-top window with four properties that keep it
out of the game's way:

- **click-through** — every click goes to the game;
- **no-activate** — appearing never takes the foreground;
- **plain text only** — no HTML, no clickable link;
- **nothing without a window** — with no attached window the panel hides instead of showing an
  orphan answer.

On Wayland the panel is anchored in the compositor's layer shell when the optional
`[layer-shell]` extra (pywayland) is installed and the compositor advertises
`zwlr_layer_shell_v1`; otherwise it is the same frameless window and the compositor decides
where it lands. `--doctor` names the path in use. See [Wayland](../capture/wayland.md).

Where it appears:

| Key | Meaning |
| --- | --- |
| `panel_anchor` | `top-left`, `top-center`, `top-right`, `bottom-left`, `bottom-center`, `bottom-right` |
| `panel_monitor` | Zero-based monitor index. |
| `panel_offset_x`, `panel_offset_y` | Explicit position in pixels; `-1` follows the anchor instead. |
| `panel_safe_margin` | Distance kept from the screen edges (taskbar included). |
| `panel_width` | Width in logical pixels; the height follows the text. |
| `panel_opacity` | Readability over gameplay, `0.2`–`1.0`. |
| `panel_border`, `panel_shadow` | Outline and soft shadow, both off or on by choice. |
| `panel_fade_in_ms`, `panel_auto_hide_s` | Fade-in and optional self-hide; `0` disables each. |

Positions and margins are logical pixels: Qt multiplies them by the monitor's device pixel
ratio, so the same 24 px margin looks the same on a 100% and a 150% screen, and the font size is
expressed in points so it scales with the system setting. The panel is clamped inside the
monitor, never half off screen.

Colours are never hardcoded: the panel paints with the active theme's tokens
(`coachhud-dark` by default, `high-contrast` as the alternative). An unknown theme falls back to
the default and the doctor reports why.

## Toasts

Toasts grow from `toast_corner` on `toast_monitor` (the same zero-based numbering as
`panel_monitor`, and an index that no longer exists falls back to the first screen), stack with a
small gap (or replace the previous one with `toast_stack = false`), keep at most `toast_max_queue`
on screen and disappear after `toast_duration_ms`. `toast_opacity` sets the popup's background
opacity (`0.2`–`1.0`, `0.95` by default) just as the panel has its own; `toast_sound` adds a short
system sound. When the monitor has no room left, a toast is dropped instead of being drawn over the
screen edge.

## Voice

The voice is a channel of its own with its own page: engines, the per-language voice chain, the
spoken form, cancellation and what leaves the machine are documented in
[Voice and speech](../tts/index.md). Two things matter here and only here: `tts` has to be listed
in `delivery.channels`, and `delivery.tts_enabled` has to be on, or the voice is a channel with
nothing to play.

## History

Every answer is appended to `history.jsonl` in the per-user data directory as
`{time, profile, game, mode, provider, model, question, answer}` — text only, never a
screenshot, never a frame path, and redacted on the way in the same way the request log is: a key,
an e-mail, a private address or a user path that an answer quoted from the screen is stored masked,
so the file you export and attach to an issue holds the advice and not the secret. `mode` is `ask`
when you typed the question and `coach` when
the loop pushed the advice, so the record says who started it. The file keeps the newest `history_max_entries` records, is trimmed
atomically and survives a corrupt line.

**History** in the top bar opens the viewer on that file, inside the window: the newest answer
first, a search field that filters on the question, the answer or the game as you type, and the
selected answer below it as plain text — printed, never rendered, so a link in an old answer is
text and not something to click. A row also says *Coach advice* or *You asked*; a pushed
advisory does not replay the loop's internal question, which would only crowd the list. **Copy** puts the selection on the clipboard, **Export JSON** and
**Export Markdown** write the whole history, the status line says how many answers there are and
how much space they take, and **Delete all** needs a second click before it removes the file, so a
stray click cannot destroy the record of a session. An answer delivered while the panel is open
appears in it immediately, with no second click and no timer. The panel reads the file only when it
is shown or refreshed, so a closed history costs nothing.

## Clipboard

The clipboard channel copies the rendered answer with the platform clipboard: Qt when the app is
running, `clip` on Windows, `wl-copy`, `xclip` or `xsel` on Linux. It writes and never reads:
CoachHUD is not a clipboard monitor, and clipboard text is read only when you explicitly ask
for it in a request.

## Try it offline

The subsystem is deterministic and needs no display in the gates:

```sh
coachhud --self-test    # includes the delivery check
coachhud --doctor       # prints channels, theme and the panel position
```

`--self-test` routes one answer through fake panel, toast, voice, history and clipboard
channels, asserts that untrusted text was flattened, that the bottom-left anchor landed where
it should, and that a detached target shows nothing at all. The ask pipeline routes every real
answer through the channels enabled in `delivery.channels`, each with its own template.
