# Shared memory

Memory is **off by default**. When you turn it on, CoachHUD can recall what it learned about a
game and write a short note after an answer. It stores **text only** — never a screenshot,
never a frame — and it stays on your machine: a recalled memory leaves it only as prompt text
to the provider you selected.

## What happens on a request

```
memory.enabled
  -> recall: the question is embedded, the selected collections are ranked
  -> top-k above memory.min_similarity, merged across collections with their weights
  -> <<<UNTRUSTED source=memory>>> block, each line labelled with collection and age
  -> the answer
  -> memory.autocapture writes a short "Q: … / A: …" summary (optional)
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

| Collection | Holds |
| --- | --- |
| `global` | preferences that apply everywhere |
| `profile` | what the model learned about the active game (alias for `profile:<name>`) |
| `session` | notes you want for one sitting, when you list it |

`memory.collections` lists what is recalled, in order. `memory.weights` ranks one collection
above another (`global=1.5`, `profile=0.8`); an unlisted collection counts as 1.0 and a weight
of 0 removes it from the ranking.

## Settings

| Key | Default | What it does |
| --- | --- | --- |
| `memory.enabled` | `false` | master switch, opt-in |
| `memory.backend` | `sqlite` | `sqlite` locally, `chroma` over HTTP |
| `memory.db_path` | empty | database file; empty uses the data folder |
| `memory.top_k` | `5` | memories injected per request |
| `memory.min_similarity` | `0.2` | similarity floor for a hit |
| `memory.collections` | `["global", "profile"]` | recalled collections |
| `memory.weights` | `[]` | `name=weight` ranking |
| `memory.max_entries` | `5000` | per-collection cap, oldest evicted |
| `memory.ttl_days` | `0` | drop entries older than this; 0 keeps them |
| `memory.dedupe` | `true` | one row per distinct text |
| `memory.autocapture` | `false` | store a short summary after each answer |
| `memory.embeddings` | `local` | deterministic hashing, or the provider's endpoint |
| `memory.embeddings_model` | empty | model used when `memory.embeddings = provider` |

The Memory tab edits the same keys and adds a browser over what is stored: filter by text,
switch collection, delete one entry or all of them, delete everything, export and import JSON,
and a size indicator. "What the model remembered about this game" is just that browser with the
`profile` collection selected.

## Writing memories

- Explicitly, from the UI or through `--ask --ask-memory`: the answer can note something
  worth keeping.
- Automatically, only when `memory.autocapture` is on: a short `Q: … / A: …` summary in the
  profile collection, capped at 600 characters.
- Never from a screenshot, never an image, never a raw frame. The write path has no image
  parameter at all.

Before a write, text is normalised, redacted (key shapes, private addresses, internal
hostnames, e-mail addresses, absolute user paths) and hashed. A repetition of the same text in
the same collection refreshes the existing row instead of adding a second one.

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

Memory never leaves the machine except as prompt text to the chosen provider, and the dedicated
privacy page arrives with the GUI milestone. A memory describes what you saw and what you decided; it
must not become a way to store hidden state the game does not show — the same rule as the rest
of the app, stated in [Fair play](../fair-play.md).
