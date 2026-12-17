# Game profiles

A profile is one configuration layer for one game: its name, whether it is a single-player or an
online game, and — optionally — its own system prompt. Everything else (provider, capture target,
channels, search, memory) stays shared unless you switch profile and change it.

## What a profile holds

| Key | Meaning | Default |
| --- | --- | --- |
| `profiles.<name>.game` | the human name of the game | empty, falls back to the profile name |
| `profiles.<name>.context` | `singleplayer` or `online` | `singleplayer` |
| `profiles.<name>.prompt_override` | the system prompt for this game | empty, inherits the global layer |
| `profiles.<name>.prompt_override_version` | the version that saved it | set automatically |
| `profiles.<name>.coach` | sparse coaching cadence and cap overrides for this game | empty, inherits `[coach]` |

```toml
active_profile = "default"

[profiles.default]
game = ""
context = "singleplayer"
prompt_override = ""
prompt_override_version = ""

[profiles.arpg]
game = "Sample ARPG"
context = "online"
prompt_override = ""   # set it with --prompt-set --prompt-target profile
```

Create or change one from the command line — the profile is created on first use:

```sh
coachhud --set profiles.arpg.game="Sample ARPG"
coachhud --set profiles.arpg.context=online
coachhud --profile arpg --ask "what now?"
```

`coachhud --profiles` lists them with the game, the play context and the knowledge namespace each
one owns (`game:<id>`), and marks the active one. `coachhud --profiles rename <old> <new>` is the
supported way to rename one from a terminal:

```sh
coachhud --profiles rename arpg arpg-season-2
```

It writes the new key to the file and moves the profile's memory and learned facts to the new id in
the same step, because the namespace *is* the profile id. Hand-editing `[profiles.*]` or using
`--set` renames the key and strands the knowledge under an id nothing reads again, which is why the
command exists; the Profiles screen runs the same move.

## The Profiles screen

Settings → Profiles is the same thin layer, with widgets instead of a text editor. It lists every
profile with its game name, its `context` flag and which one is active, and it can:

- create a profile from a name (`a-z`, `0-9`, `-`, `_`; the game name is optional and follows the
  name until you change it);
- rename one (the `default` profile cannot be renamed — it is the fallback every unknown name
  resolves to). A rename moves the profile's memory and its learned facts to the new key with one
  line in the log, because the game namespace *is* the profile id: see
  [Memory](memory/index.md) and [Learning](learning/index.md);
- remove one (the `default` profile and the active profile cannot be removed; deleting another
  profile never changes what is captured);
- set `context` to `singleplayer` or `online` — picking `online` first asks for confirmation and
  only then flips the flag and shows the warning;
- switch the active profile, which saves the current page first so unsaved edits are not lost.

The footer of the main window also carries a profile switcher next to the state label: choosing a
profile runs the same save-then-switch path, so a profile change is never a silent mutation of the
file. Switching to an `online` profile from the footer asks for the same confirmation as the
screen.

## The `context` flag

`context` is a fair-play setting, not a label:

- `singleplayer` — **the default**. The coach loop watches the window and gives advice, because
  there is nobody else in the game to gain an advantage over.
- `online` — the same coach loop runs, and the app shows the warning: it keeps reading the screen
  during a live match. It never plays for you, and the game's terms remain your responsibility.

Switching the flag never disables asking, and it never changes what is captured: the pipeline is
the same. It only removes the feature that would play the game for you in the background.

## Per-profile prompt

The prompt layer resolves in this order: the profile override, the global override, the shipped
default. `coachhud --prompt` prints which one is in use, and `coachhud --prompt-diff` shows how
it differs from the default. See [the prompt page](prompt/index.md).

An override saved by an older version is never overwritten when a new version ships a different
default: the app reports *default updated* and lets you review the diff.

## Per-profile coaching cadence

Every profile may override the coaching cadence and caps without touching the global `[coach]`
values. The table is sparse: a key that is absent inherits the global value, and `--dump-config`
prints only the keys that were really overridden. A puzzle and a shooter can therefore coach at two
different paces with one shared provider, window and channel setup.

```toml
[profiles.arpg.coach]
tick_interval_s = 2
advice_min_gap_s = 30
advice_per_minute = 8
```

The overrideable keys are `tick_interval_s`, `change_threshold`, `advice_min_gap_s`,
`advice_per_minute`, `advice_per_hour`, `frames_per_minute`, `fingerprint_ttl_s`, `warmup_frames`,
`stuck_after_s`, `observation_window`, `ask_min_interval_s`, `max_asks` and `stop_on_error`.
`coach.enabled`, the pause list, the hotkeys, `coach.session_persist` and `coach.learning` stay
global: they describe the coach itself, not a game.

Set one from the command line with the full key path, or from the Coaching page on the window:

```sh
coachhud --set profiles.arpg.coach.tick_interval_s=2
```

## Notes

- Profiles never store keys: credentials live in the OS keyring or the environment, shared by
  every profile.
- The capture target is shared too. If two games need two different windows, re-attach with the
  picker after switching profile — the app never guesses which window you mean.
- Nothing in a profile can re-enable a forbidden feature: fair-play limits are enforced by the
  code and by the hygiene gate, not by configuration.
