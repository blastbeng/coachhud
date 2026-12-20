# Voice and speech

The voice reads the answer out loud while your eyes stay on the game: same advice the panel
shows, same continuity, spoken in the language of the answer. It is a channel like the others —
it shows nothing while the target is detached, it never takes focus, and it never blocks the
panel, because synthesis runs off the drawing path.

It is off until you turn it on (`delivery.tts_enabled`), and adding `tts` to `delivery.channels`
is what puts it on the answer. `delivery.coach_muted` keeps it for the questions you type while
the coach stays silent on it, which is how most players use it. The full channel contract is on
[Delivery](../delivery/index.md); this page is the voice itself.

## Engines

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
which is why this is not the mute switch — muting is `tts_enabled` in the *Voice* page and it
persists across sessions. The indicator reads the channel's own state (queued, synthesizing, or a
player whose process is still running) and turns off on its own when the answer ends; a backend
that cannot know, like a fire-and-forget player with no handle, says nothing instead of guessing.
The button is reachable from the keyboard like every other control.

## One voice per language

A single voice reads Russian with an English accent, so the voice follows the language of the
answer — the active profile's `profiles.<name>.answer_language`, then `app.answer_language`, or
the interface language when both are empty:

```toml
[delivery]
tts_voice = "alloy"          # the default, and the last step of the chain
[delivery.tts_voices]
"ru-RU" = "Milena"           # exact locale
"ru" = "Irina"               # every other Russian
```

The chain is fixed and visible in the window, which shows what the current language resolves to
while you type:

1. the active profile's own voice (`profiles.<name>.tts.voice`);
2. the exact locale (`ru-RU`);
3. its base language (`ru`);
4. the default voice (`tts_voice`);
5. nothing — the answer is not spoken, and the reason is one line in the *Voice* page and in the
   delivery report, never a silent failure.

## Voice and rate per profile

TTS is the low-vision path, so the voice and the speech rate a player needs are remembered per
profile, like the coaching cadence: the same app can read a puzzle with one voice and a shooter
with another, without editing the shared language map. Both keys live in the sparse
`[profiles.<name>.tts]` table; an absent key inherits the global `[delivery]` value.

```toml
[profiles.arpg.tts]
voice = "nova"   # wins over the per-language map for this profile
rate = 1.3       # 0.5-2.0, wins over delivery.tts_rate for this profile
```

The *Voice* page shows the rows with a checkbox: tick one to override it, untick it to inherit the
global value again, and every control is reachable from the keyboard. Any edit — or a profile
switch — reloads the rows and rebuilds the speaker for the next utterance, so a voice, rate, volume
or backend change is never queued behind the old one. Set one from the terminal with the full key
path:

```sh
coachhud --set profiles.arpg.tts.voice=nova
coachhud --set profiles.arpg.tts.rate=1.3
```

What an id means depends on the backend, and the backend says so rather than guessing:

| Backend | A voice id is | If it does not exist |
| --- | --- | --- |
| `openai` | the `voice` field of `/audio/speech` (`alloy`, `nova`, a cloned voice) | the endpoint rejects the request and the channel reports it |
| `system` on Windows | a SAPI voice name (`Microsoft Katja`) | the language is still selected, and the default voice reads the answer |
| `system` on Linux | a speech-dispatcher voice type (`male1`, `female2`, `child_female`) | the language (`-l`) still applies, the id is ignored and the tab says so |

The language is always sent to the system voice, so even an id the platform does not know
produces an answer read in the right language instead of the wrong one.

## Auditioning a voice before you rely on it

A voice id is a guess until you hear it, so the *Voice* page has **Say this**: it reads one sample
sentence through the same channel the answers use — same backend, same resolved voice, same rate
and volume, same queue — and says whether it was queued or why it could not be. Cancelling it is
the ordinary **Stop speaking**, because it is the same worker and not a second player, and a real
answer replaces the sample exactly like a second answer replaces the first.

The sample is written in the language the voice will read (the profile's `answer_language`, then
`app.answer_language`, then the interface language), so a voice you audition for Russian is
auditioned in Russian instead of in English. Nothing is recorded, nothing is sent anywhere the answers do not already go, and the
button works with the `system` backend and with `needs setup` alike: a refused speech says the
reason in one line instead of leaving the button looking broken.

## What the voice reads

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

The abbreviation and digit tables ship for every shipped answer language: `en`, `it`, `de`,
`fr`, `es`, `pt`, `ru`, `pl`, `tr`, `ja`, `ko`, `zh` and `th`; in any other language the text
is spoken as the model wrote it, never mangled by a guess. A new answer
cancels the sentence being spoken and replaces it: the queue never holds more than one
utterance, so asking twice does not leave the voice a minute behind the screen.

The voice is handed the spoken form **one sentence at a time**, not as one block: the first
sentence starts as soon as it is ready, while the rest is still waiting, so a two-sentence
advice begins talking immediately instead of after the last word has been prepared. The text is
the same — the pieces join back to exactly the capped spoken form — and a new answer, a stop or
a mute abandons the remaining sentences of the old one between two of them, which is why the
stop is as instant as it was with one block.


## What leaves the machine

The `system` engine is entirely local: Windows `SpeechSynthesizer` and speech-dispatcher keep the
text on your machine, and that is the recommendation in
[Privacy](../privacy.md) — it is the same machine, the same privacy as the panel.

The `openai` engine sends the spoken text to the provider's `/audio/speech` endpoint, so the
answer leaves the machine a second time, in the same request family as the chat call and to the
same provider you already configured. Nothing else is added — no screenshot ever reaches the
speech endpoint, and the WAV that comes back exists in a temporary file for the length of one
utterance.

## Proving the voice without a speaker

The gates never need a sound card: the fake engine records what would have been spoken, so the
spoken-form template, the voice fallback chain and the cancellation are asserted offline.

```sh
coachhud --self-test    # routes one answer through every channel, voice included
coachhud --doctor       # once tts is an active channel: the voice it resolved, and where from
```

`--doctor` stays quiet about the voice while `tts` is not in `delivery.channels`, because then
nothing would be spoken: the line it prints for an active voice names the voice and the step of the
chain that produced it (`delivery.tts_voices.ru-RU`, a base language, or `delivery.tts_voice`), and
adds the switch it still needs when `delivery.tts_enabled` is off.
