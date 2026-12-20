# Languages

Two decisions are independent and the interface never conflates them:

- **`app.language`** is the language of the interface. A catalogue has to exist for a
  value to be accepted, so the picker cannot offer a language that would fall back to
  English halfway through a window.
- **`app.answer_language`** is the language the model writes advice in. It is a free
  field — a player can keep an English interface and get Italian answers. A game profile can
  override it with `profiles.<name>.answer_language`; when that is empty the global field is
  used, and when both are empty the interface language is. See [Profiles](../profiles.md).
  While the active profile overrides it, the Language screen says so under the field, because
  the field itself edits the global value.

The interface language is stored by the settings page and takes effect on the next start:
the window, the overlay and every screen are built with one vocabulary, so a half-switched
window never appears mid-session. `--locale <code>` overrides it for a single command,
which is how a language is checked without touching the configuration.

On a first run the interface opens in the language the desktop asks for — Qt's system
locale on Windows, the same setting on Linux — whenever a catalogue exists for it, and in
English otherwise: a German desktop opens the walkthrough in German. The walkthrough then
stores that choice, so a player who picks another language is never asked again and never
overridden on the next start. A config that already names a language (written by hand, or
with `--set app.language=…`) is left alone, and `--locale` wins over all of it.

## What ships today

| Locale | Language | Tier | Coverage | State |
| --- | --- | --- | --- | --- |
| `en` | English | 1 | 100% | shipped, the fallback for everything |
| `it` | Italiano | 1 | 100% | shipped |
| `de-DE` | Deutsch | 1 | 100% | shipped |
| `fr-FR` | Français | 1 | 100% | shipped |
| `es-ES` | Español | 1 | 100% | shipped |
| `es-419` | Español (Latinoamérica) | 1 | 100% | shipped, an override layer on `es-ES` |
| `pt-BR` | Português (Brasil) | 1 | 100% | shipped |
| `ru-RU` | Русский | 1 | 100% | shipped |
| `ja-JP` | 日本語 | 2 | 100% | shipped |
| `ko-KR` | 한국어 | 2 | 100% | shipped |
| `th-TH` | ไทย | 2 | 100% | shipped |
| `zh-CN` | 简体中文 | 2 | 100% | shipped |
| `pl-PL` | Polski | 3 | 100% | shipped |
| `tr-TR` | Türkçe | 3 | 100% | shipped |
| `en-XA` | — | — | generated | the pseudo-locale, for layout tests only |

That is the whole Tier 1 set plus every locale of the Tier 2 CJK/Thai batch and the Tier 3
pair: 14 shipped catalogues, all at 100% coverage. `es-419` is deliberately **not** a
second translation: its file holds only the keys whose wording differs in Latin America, and
`load_catalog` merges the Castilian catalogue underneath it, so a key corrected in `es-ES`
reaches both and the regional file can never go stale. The test that guards it fails if the
layer turns into a copy. `--i18n-status` prints the exact coverage of every shipped locale on
every run and has no PENDING tier left; a locale appears in the picker on the day its
catalogue appears.

### Plural forms are data, not a branch

A counted sentence is a set of sibling keys, one per plural form, and the catalogue of a
language carries only the forms that language needs:

```json
{
  "mcp.saved": "{count} servers saved",
  "mcp.saved_one": "{count} server saved"
}
```

`mcp.saved` is the fallback and the "other" form; English, Italian, German, French,
Spanish and Portuguese add `_one`; Russian and Polish add `_one`, `_few` and `_many`;
Japanese, Korean, Thai, Chinese and Turkish need no sibling at all. `tr("mcp.saved", count=…)`
selects the form from the CLDR categories `coachhud/i18n/__init__.py` implements, so
`1 сервер сохранён`, `3 сервера сохранено` and `5 серверов сохранено` all come out right
and `{count}` is still available to the sentence. Nothing is glued together at runtime:
`"tool(s)"` is not a string any catalogue may contain, and a test refuses it.

The forms are gated twice. `tests/test_i18n.py` fails when a pluralised key lacks a form
its language requires, and `scripts/i18n-status.py --check` — part of `make check` and of
the CI `i18n` job — rejects the same catalog at the gate, so a Russian file with only
`_one` cannot ship. Adding a plural form to English means adding it to every catalogue
that needs it in the same commit: that is what the key-parity test enforces.

The other half of the rule is a warning, and it never fails a release:
`scripts/i18n-status.py` scans the package with the AST — plain literals, f-strings,
concatenation and the plural siblings of a key that is used — and prints
`warning: <n> key(s) no code references: …` when a catalogue carries a string nothing can
show. Deleting the key is the fix; the gate stays green meanwhile, because a key that is
built in a way a static scan cannot follow is not a defect.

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

## Settings rows and the schema

Most of the interface is hand-written dialogs, but the settings pages are built from
`coachhud.config.schema`: one row per configuration key, with its type, its range and its
default. The label of that row is a catalogue entry too, under a key derived from the
schema — `field.<section>.<name>.label`, so `delivery.panel_opacity` is
`field.delivery.panel_opacity.label`. `coachhud/ui/labels.py` holds that derivation and the
fallback behind it: when a schema key is added and nobody has translated it yet, the row
reads the label the field name produces (`max_lines` → "Max lines"), which is what makes a
new key usable the day it is written.

The English catalogue carries exactly the text that fallback produces, so a row never
changes between the two paths. A translation is one entry per row, and the fourteen shipped
catalogues carry all of them. `tests/qa/test_qa_labels.py` is the gate: it builds the real
window and the real settings dialog, collects every row they draw, and fails when a row has
no catalogue entry in a shipped locale, when an entry names a key the schema does not
declare, or when the English entry drifts from the derived label.

Units stay inside the label, never a runtime concatenation: the same row reads
`Timeout (secondi)` in Italian and `Timeout s` in English, and no catalogue may contain a
`(s)` glued onto a word — the plural gate refuses that string in every language.

## The pseudo-locale

`en-XA` is generated from English at load time: every string grows by about 30% and
gets accented characters, while `{placeholders}` are left intact so formatting still
works. `--locale en-XA` renders it in a real window, and the visual gate renders the
main window and the picker in English, in every shipped locale and in `en-XA`, then
asserts that the pseudo render actually differs from English — a translator that never
reaches a widget fails the gate instead of silently passing it.

What that catches is exactly the class of bug a translation review misses: a label that
only fits because English is short, a fixed width, a column that truncates.

Two more checks belong to the same gate:

- **No tofu.** Every distinct character a shipped catalogue contains is drawn with the
  interface font and compared against the box an unmapped codepoint paints; a label that
  renders as `▯▯▯` fails the gate instead of reaching a player. `QFontMetrics.inFontUcs4`
  cannot answer this on Qt 6 — it returns `True` for a codepoint no font maps — so the
  comparison is on pixels.
- **A reference image per locale.** `tests/visual/baseline/{surface}-{locale}-{platform}.png`
  is kept for `en`, `it` and `en-XA` only; every other locale is asserted (non-blank,
  right size, no tofu) and never diffed, so the folder stays small and shipping a
  translation does not require a reference render.

**No font file is bundled.** The interface draws with the platform's own UI font — the window
stylesheet names none, the monospace surfaces ask for `Consolas` → `DejaVu Sans Mono` →
`monospace`, the overlay takes `delivery.panel_font_family` (empty follows the platform UI
font), and the toasts take `delivery.toast_font_family` (empty follows the panel family) — and Qt
resolves the rest through the system fallback chain. The application font lists
the system CJK, Thai and symbol faces (`Noto Sans CJK JP`/`KR`/`SC`, `Noto Sans Thai`, `Yu Gothic
UI`, `Malgun Gothic`, `Microsoft YaHei UI`, `Leelawadee UI` and their macOS equivalents) after
the platform UI font, so a script-neutral codepoint such as U+30FC resolves instead of painting
the missing-glyph box; a family the machine does not have is skipped. The chain is rebuilt for the
active UI language with that script's face first (Japanese leads with `Yu Gothic`/`MS Gothic`,
Simplified Chinese with `Microsoft YaHei`/`SimSun`), because a Windows Server image has no single
Han face covering both and the first Han family in the chain wins. Installed faces the font
database reports for Japanese, Chinese, Korean or Thai are added in that script's group when none
of the named faces covers it yet. A locale whose script the
installed system fonts cannot draw fails the tofu check above instead of shipping a font blob;
the fix is installing the system's own script fonts. On Debian and Ubuntu `fonts-noto-cjk` and
`fonts-thai-tlwg` are in `scripts/system-deps.txt`, so `make deps` installs the glyphs the CJK
and Thai catalogues need and the tofu check verifies them on every shipped locale.

`python scripts/visual-check.py --locale <code>` renders a single language, which is what
the remote level-3 run uses to check a German or Russian layout on a real display without
rendering the whole matrix.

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
2. Add the plural forms the language needs (`_one`, `_few`, `_many`) for every key that
   already has a sibling, and declare them in `PLURAL_FORMS` if the language is new:
   `scripts/i18n-status.py` names each form that is missing.
3. `python scripts/gen-ts.py` — the `.ts` and `.qm` appear next to the others.
4. `python scripts/i18n-status.py` — the coverage has to reach the locale's tier
   (Tier 1 100%, Tier 2 ≥95%) and the plural forms have to be there, otherwise the gate
   fails.
5. `make check` — the visual matrix renders the new locale automatically, because the
   list of locales is read from the catalogues.
6. Add the language to the README table and to the release notes with its exact
   coverage.
