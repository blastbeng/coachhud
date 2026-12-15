# Languages

Two decisions are independent and the interface never conflates them:

- **`app.language`** is the language of the interface. A catalogue has to exist for a
  value to be accepted, so the picker cannot offer a language that would fall back to
  English halfway through a window.
- **`app.answer_language`** is the language the model writes advice in. It is a free
  field — a player can keep an English interface and get Italian answers.

The interface language is stored by the settings page and takes effect on the next start:
the window, the overlay and every screen are built with one vocabulary, so a half-switched
window never appears mid-session. `--locale <code>` overrides it for a single command,
which is how a language is checked without touching the configuration.

## What ships today

| Locale | Language | Tier | Coverage | State |
| --- | --- | --- | --- | --- |
| `en` | English | 1 | 100% | shipped, the fallback for everything |
| `it` | Italiano | 1 | 100% | shipped |
| `de-DE` | Deutsch | 1 | 100% | shipped |
| `fr-FR` | Français | 1 | 100% | shipped |
| `es-ES` | Español | 1 | 100% | shipped |
| `pt-BR` | Português (Brasil) | 1 | 100% | shipped |
| `ru-RU` | Русский | 1 | 100% | shipped |
| `en-XA` | — | — | generated | the pseudo-locale, for layout tests only |

That is the whole Tier 1 set: every locale the brief calls complete before a release is
complete here. The Tier 2 CJK/Thai batch (`ja-JP`, `ko-KR`, `th-TH`, `zh-CN`) and the
Tier 3 pair (`pl-PL`, `tr-TR`) are **pending**: `--i18n-status` lists them on every run,
and `--doctor`/the release notes repeat the exact coverage. They are missing
translations, not broken ones — the app says so instead of offering a half-translated
window, and a locale appears in the picker only on the day its catalogue appears.

Russian is the first locale whose plurals do not follow the English/Germanic pattern
(three forms, not two). Qt owns that rule through the compiled catalogue, which is why
the interface reads `.qm` and not the JSON: a hand-rolled `n == 1 ? … : …` would be
wrong in every Slavic language. Strings that would need a counted noun are written as
label-and-value instead (`токенов: {tokens}`), so the sentence stays correct for any
number without a plural branch the JSON cannot express.

## How a catalogue works

The JSON files in `coachhud/i18n/` are what a translator edits. They hold one flat
object of full sentences with named placeholders:

```json
{ "picker.cannot_list": "Cannot list windows: {reason}" }
```

Two rules come with that shape: no string is built by concatenating fragments (a
sentence has to be translatable as a sentence), and every placeholder is named, so a
translation can move it.

`scripts/gen-ts.py` turns each JSON file into a Qt `.ts` catalogue — one `<message>` per
key, the key as its `<source>`, the translation as its `<translation>` — and compiles it
with `pyside6-lrelease` from the wheel inside `.venv` into `coachhud/i18n/qt/<code>.qm`.
Qt's own tools are never installed system-wide. At runtime the compiled catalogue is
what the interface reads, which is what lets Qt own the per-language plural rules; a
command that never imports Qt falls back to the JSON file and works the same.

Both artifacts are committed and both are gated:

```sh
python scripts/gen-ts.py          # regenerate .ts and .qm
python scripts/gen-ts.py --check  # fail when the tree is stale
python scripts/i18n-status.py --check  # fail when a shipped locale is below its tier
```

`make check` runs both before the tests, and CI has an `i18n` job that runs the same
script, so a translation that is committed but not compiled cannot pass.

## The pseudo-locale

`en-XA` is generated from English at load time: every string grows by about 30% and
gets accented characters, while `{placeholders}` are left intact so formatting still
works. `--locale en-XA` renders it in a real window, and the visual gate renders the
main window and the picker in English, in every shipped locale and in `en-XA`, then
asserts that the pseudo render actually differs from English — a translator that never
reaches a widget fails the gate instead of silently passing it.

What that catches is exactly the class of bug a translation review misses: a label that
only fits because English is short, a fixed width, a column that truncates.

## The source gate: no literal bypasses the translator

The pseudo-locale cannot see a hardcoded English word — `"Refresh"` renders as
`"Refresh"` in English and as `"Refresh"` again in `en-XA`, because no catalogue was
asked. So a second gate reads the source instead: `tests/test_i18n.py` parses every
module under `coachhud/ui/` and fails when a string literal is handed to
`QLabel`, `QPushButton`, `QCheckBox`, `QGroupBox`, `setText`, `setPlaceholderText`,
`setToolTip`, `setWindowTitle`, header labels, tab labels or a dialog title. The only
exemptions are the values that *are* the data — a collection id, `sqlite`/`chroma`, the
transport names, the `auto`/`ask`/`deny` policy keywords — because translating them
would change the configuration rather than the interface. A test feeds the scanner a bad
snippet and a good one, so the gate is proven to fail when the next English word is
added.

## Adding a language

1. Copy `coachhud/i18n/en.json` to `<locale>.json` and translate the values, keeping
   every `{placeholder}`.
2. `python scripts/gen-ts.py` — the `.ts` and `.qm` appear next to the others.
3. `python scripts/i18n-status.py` — the coverage has to reach the locale's tier
   (Tier 1 100%, Tier 2 ≥95%), otherwise the gate fails.
4. `make check` — the visual matrix renders the new locale automatically, because the
   list of locales is read from the catalogues.
5. Add the language to the README table and to the release notes with its exact
   coverage.
