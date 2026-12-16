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
on screen and disappear after `toast_duration_ms`. `toast_sound` adds a short system sound. When
the monitor has no room left, a toast is dropped instead of being drawn over the screen edge.

## Voice

Two backends, both fire-and-forget so the app never stalls:

- `system` — the voice the operating system already has (Windows `SpeechSynthesizer`,
  `spd-say` on Linux). No network, no key.
- `openai` — an OpenAI-compatible `POST {base_url}/audio/speech` on the provider you configured,
  with `tts_model`, `tts_voice` and `tts_rate` in the request. The WAV is written to a temporary
  file, played asynchronously and deleted. The catalog states speech per provider (`yes`, `no`,
  `unknown`, visible in `coachhud --providers`): a provider that reports `no` is refused with its
  id and the fix before any request is made, instead of failing HTTP 404 in the middle of a
  sentence.

The speech request itself is not delivery's: it is `speak(text, voice, locale)` on the
provider contract, next to `complete()` and `embed()`, and the OpenAI-compatible family owns
the wire — URL, auth header, payload and the actionable failure text. The endpoint comes from
the catalog entry (`speech_path`, `/audio/speech` when the TOML says nothing), so a gateway
that serves speech elsewhere is one data file and no code change, and the key story is the same
one a chat request follows. A local server without a key may still speak: a missing key on that
endpoint is the server's decision, not a configuration error.

`tts_rate` and `tts_volume` map onto each backend's scale. Muting is instant: it drops the
queue and stops the current sentence. If no voice or no audio player is available, the channel
says exactly what to install instead of failing silently.

While an answer is being spoken the window says **Speaking…** over the answer and enables
**Stop speaking** next to it: one click ends this utterance and the next answer speaks again,
which is why this is not the mute switch — muting is `tts_enabled` in the Voice tab and it
persists across sessions. The indicator reads the channel's own state (queued, synthesizing, or a
player whose process is still running) and turns off on its own when the answer ends; a backend
that cannot know, like a fire-and-forget player with no handle, says nothing instead of guessing.
The button is reachable from the keyboard like every other control.

### One voice per language

A single voice reads Russian with an English accent, so the voice follows the language of the
answer — `app.answer_language`, or the interface language when that is empty:

```toml
[delivery]
tts_voice = "alloy"          # the default, and the last step of the chain
[delivery.tts_voices]
"ru-RU" = "Milena"           # exact locale
"ru" = "Irina"               # every other Russian
```

The chain is fixed and visible in the window, which shows what the current language resolves to
while you type:

1. the exact locale (`ru-RU`);
2. its base language (`ru`);
3. the default voice (`tts_voice`);
4. nothing — the answer is not spoken, and the reason is one line in the Voice tab and in the
   delivery report, never a silent failure.

What an id means depends on the backend, and the backend says so rather than guessing:

| Backend | A voice id is | If it does not exist |
| --- | --- | --- |
| `openai` | the `voice` field of `/audio/speech` (`alloy`, `nova`, a cloned voice) | the endpoint rejects the request and the channel reports it |
| `system` on Windows | a SAPI voice name (`Microsoft Katja`) | the language is still selected, and the default voice reads the answer |
| `system` on Linux | a speech-dispatcher voice type (`male1`, `female2`, `child_female`) | the language (`-l`) still applies, the id is ignored and the tab says so |

The language is always sent to the system voice, so even an id the platform does not know
produces an answer read in the right language instead of the wrong one.

### Hearing the voice before you rely on it

A voice id is a guess until you hear it, so the Voice tab has **Say this**: it reads one sample
sentence through the same channel the answers use — same backend, same resolved voice, same rate
and volume, same queue — and says whether it was queued or why it could not be. Cancelling it is
the ordinary **Stop speaking**, because it is the same worker and not a second player, and a real
answer replaces the sample exactly like a second answer replaces the first.

The sample is written in the language the voice will read (`app.answer_language`, or the
interface language), so a voice you audition for Russian is auditioned in Russian instead of in
English. Nothing is recorded, nothing is sent anywhere the answers do not already go, and the
button works with the `system` backend and with `needs setup` alike: a refused speech says the
reason in one line instead of leaving the button looking broken.

### What the voice reads

The spoken text is its own render, never the panel text: `tts_template` is rendered, then the
result is flattened into something a voice can read without spelling punctuation.

```toml
[delivery]
tts_template = "{{answer}}"
tts_sentences = 2          # the answer is cut here
tts_spell_numbers = false  # read 450 as "four five zero"
```

Before synthesis:

- fenced code blocks are dropped, and inline code loses its backticks;
- URLs disappear, and a markdown link keeps its label only;
- markdown markers, headings, bullets and table pipes become plain words;
- emoji are removed;
- the truncation notices of the other channels (`… (truncated)`) are never read;
- the known abbreviations of the answer language are expanded — `e.g.` becomes `for example`,
  `es.` becomes `per esempio`;
- the text is cut to its first `tts_sentences` sentences, so the voice starts with the advice
  instead of finishing a paragraph after the fight;
- with `tts_spell_numbers = true` every digit is read one by one, which is what an id, a level
  or a cooldown needs.

The abbreviation and digit tables ship for `en`, `it`, `de`, `fr`, `es`, `pt` and `ru`; in any
other language the text is spoken as the model wrote it, never mangled by a guess. A new answer
cancels the sentence being spoken and replaces it: the queue never holds more than one
utterance, so asking twice does not leave the voice a minute behind the screen.

The voice is handed the spoken form **one sentence at a time**, not as one block: the first
sentence starts as soon as it is ready, while the rest is still waiting, so a two-sentence
advice begins talking immediately instead of after the last word has been prepared. The text is
the same — the pieces join back to exactly the capped spoken form — and a new answer, a stop or
a mute abandons the remaining sentences of the old one between two of them, which is why the
stop is as instant as it was with one block.

## History

Every answer is appended to `history.jsonl` in the per-user data directory as
`{time, profile, game, mode, provider, model, question, answer}` — text only, never a
screenshot, never a frame path. `mode` is `ask` when you typed the question and `coach` when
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
