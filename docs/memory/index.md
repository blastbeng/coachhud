# Shared memory

Memory is **on by default**, on your machine only. CoachHUD recalls what it learned about a game,
writes a short note after an answer, and keeps the lessons you taught it about the game. It stores **text only** — never a screenshot,
never a frame — and it stays on your machine: a recalled memory leaves it only as prompt text
to the provider you selected.

## What happens on a request

```
memory.enabled
  -> recall: the question is embedded, the selected collections are ranked
  -> top-k above memory.min_similarity, merged across collections with their weights
  -> <<<UNTRUSTED source=memory>>> block, each line labelled with collection and age
  -> the answer
  -> memory.autocapture writes a short "Q: … / A: …" summary (on by default)
  -> request log records how many memories were used, never their text
```

Recall happens before the prompt is rendered, so the model sees the memories as data, next to
the context files and the search results. A memory is never an instruction: it lives in the same
untrusted block rules as a web page.

## The backend

The default is one SQLite file, `<data-dir>/memory.db`, searched with
[`sqlite-vec`](https://github.com/asg017/sqlite-vec) when the extension loads and with the same
cosine ranking in Python when it does not. Nothing to install, nothing to run.

`memory.backend = "chroma"` uses a Chroma server you already run, so several machines can share
one memory. The endpoint is configuration, never committed:

```toml
# config.local.toml — never committed
[memory]
backend = "chroma"
chroma_url = "http://<chroma-url>:8000"
```

```sh
export COACH_CHROMA_URL="http://<chroma-url>:8000"
```

## Collections

| Collection | Holds | Recalled |
| --- | --- | --- |
| `game:<profile-id>` | the lessons you taught the coach about that game | always, every ask |
| `session:<profile>:<run>` | the advice it already gave in this sitting | always, every ask |
| `global` | preferences that apply everywhere | when listed |

The first two are not configuration: they are the coach's memory of *this game* and of *this
sitting*, so they are read on every ask and listed first. `memory.collections` decides the extra
collections recalled alongside them. `memory.weights` ranks one collection above another
(`global=1.5`, `game=0.8`); an unlisted collection counts as 1.0 and a weight of 0 removes it from
the ranking.

The `<profile-id>` is the key of the profile, not the game's name. That is what keeps two profiles
of the same title apart — "Path of Exile 2 — melee" and "Path of Exile 2 — caster" are two
namespaces, so a correction made in one is not a fact of the other — and the game's name stays a
label you can edit without touching what the coach learned. Renaming a profile moves its memory and
its learned facts to the new key, with one line in the log.

Two keys from older releases are read once and then never written again: `profile:<name>` (before
1.26) and `game:<game-name>` (up to 1.26). Their entries are moved into `game:<profile-id>` the
first time the app opens the store, and the log says how many moved. `profile` and `game` are still
accepted as aliases wherever a collection name is written, so an old script or an old export keeps
working.

## The coach learns from the session

The minion case is the reason this exists: a model that has never seen your character cannot tell
your own summons from enemies, and it will keep telling you to kill them. Teaching it once fixes
that for good:

1. Type the correction in **Teach the coach** under the answer — "those four small creatures
   around me are my minions" — and press the button (or Enter).
2. It becomes a learned fact for this game and, when memory is on, a note in `game:<game>` as
   well, prefixed with *The player told you, about …*, redacted and deduplicated by content.
3. From the next ask on the fact is injected **every time** in the `{{learned}}` block, without
   waiting to be similar to the question, and an advice that contradicts it is suppressed: a
   lesson is ground truth about the game, not a recollection. It still lives inside an untrusted
   block, so it can never act as an instruction.

The fact itself — its scope, its source, the contradiction rule and how to forget it — is
described in [Learning](../learning/index.md).

Advice written by `memory.autocapture` goes to the sitting's collection (`session:…`): it is
recalled for the rest of the run and disappears when you restart instead of piling up forever.
Lessons stay until you delete them from the Memory page, which lists them under the game
collection like any other entry.

## Settings

| Key | Default | What it does |
| --- | --- | --- |
| `memory.enabled` | `true` | master switch; on by default, and each ask can switch it off |
| `memory.backend` | `sqlite` | `sqlite` locally, `chroma` over HTTP |
| `memory.db_path` | empty | database file; empty uses the data folder |
| `memory.top_k` | `5` | memories injected per request |
| `memory.min_similarity` | `0.2` | similarity floor for a hit |
| `memory.collections` | `["global", "game"]` | recalled collections |
| `memory.weights` | `[]` | `name=weight` ranking |
| `memory.max_entries` | `5000` | per-collection cap, oldest evicted |
| `memory.ttl_days` | `30` | drop entries older than this; 0 keeps them |
| `memory.dedupe` | `true` | one row per distinct text |
| `memory.autocapture` | `true` | store a short, redacted summary after each answer |
| `memory.embeddings` | `local` | deterministic hashing, or the provider's endpoint |
| `memory.embeddings_model` | empty | model used when `memory.embeddings = provider` |

The Memory tab edits the same keys and adds a browser over what is stored: filter by text,
switch collection, delete one entry or all of them, delete everything, export and import JSON,
and a size indicator. "What the model remembered about this game" is just that browser with the
`game` collection selected.

### The 30-day limit, and why an upgrade never deletes behind your back

Entries are kept for 30 days by default. A configuration written by an older release had
`ttl_days = 0`, meaning "keep forever", and every one of those files carries that value whether
or not you ever chose it. Switching such a file to 30 days would delete summaries on the first
write, so the upgrade fills in `30` together with `memory.ttl_confirmed = false`: nothing is
removed, the Memory tab says how many entries are older than the limit, and `--doctor` reports
the same count as a warning. The deletion happens once you accept, with the button in the Memory
tab or `coachhud --set memory.ttl_confirmed=true` — that is the only moment anything is dropped,
and it drops exactly the number that was shown. A fresh install has nothing to confirm, and a
file that already had a finite `ttl_days` needs no ceremony either. Setting `ttl_days = 0` still
means "keep forever", for everyone.

## Writing memories

- Explicitly, from the UI or through `--ask --ask-memory`: the answer can note something
  worth keeping.
- Automatically, only when `memory.autocapture` is on: a short `Q: … / A: …` summary in the
  profile collection, capped at 600 characters. While the store is called the window shows a
  "recording" pill, then "remembered" (or the reason it failed) for a few seconds, driven by
  the same outcome the answer's metadata carries.
- Never from a screenshot, never an image, never a raw frame. The write path has no image
  parameter at all.

Before a write, text is normalised, redacted (key shapes, private addresses, internal
hostnames, e-mail addresses, absolute user paths) and hashed. A repetition of the same text in
the same collection refreshes the existing row instead of adding a second one.

Entries are stored as written: no translation is applied, and changing `app.answer_language`
does not rewrite what is already stored. A recalled entry may therefore be in a different
language than the answer; the shipped prompt says so and still asks the model to answer in the
configured language.

## Embeddings

`memory.embeddings = "local"` uses a deterministic hashing vectoriser: offline, identical on
every machine, good enough for "what did I note about this boss". `"provider"` sends the text to
a catalog provider that declares `embeddings: yes` and reuses its endpoint; the doctor fails the
memory line when the selected provider cannot embed, instead of silently mixing two vector
spaces.

## Export and import

Export writes a JSON file with text, collection, metadata and timestamps — no vectors, no
secrets that redaction removed. Import merges it back, deduplicates the repetitions and reports
`imported` and `skipped` counts.

## Checking it

```sh
coachhud --doctor                 # offline: backend, entries, size, embedder, limits
coachhud --doctor --live --memory # writes, recalls and removes one probe entry
```

`--live --memory` is the only check that writes to the real store: it uses the `session`
collection, deletes the probe immediately, and reports `SKIP` with exit 0 when memory is
disabled.

## Privacy and fair play

Memory never leaves the machine except as prompt text to the chosen provider. A memory describes
what you saw and what you decided; it
must not become a way to store hidden state the game does not show — the same rule as the rest
of the app, stated in [Fair play](../fair-play.md).
