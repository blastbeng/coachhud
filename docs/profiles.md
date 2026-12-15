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

## The Profiles screen

Settings → Profiles is the same thin layer, with widgets instead of a text editor. It lists every
profile with its game name, its `context` flag and which one is active, and it can:

- create a profile from a name (`a-z`, `0-9`, `-`, `_`; the game name is optional and follows the
  name until you change it);
- rename one (the `default` profile cannot be renamed — it is the fallback every unknown name
  resolves to);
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

- `singleplayer` — **the default**. Continuous mode is available, because there is nobody else
  in the game to gain an advantage over.
- `online` — continuous mode is forced **off** and the app shows the warning: re-asking on a
  timer in a competitive game is the kind of automation CoachHUD does not do. You can still ask
  whenever you want, with the button, the optional hotkey or `--ask`.

Switching the flag never disables asking, and it never changes what is captured: the pipeline is
the same. It only removes the feature that would play the game for you in the background.

## Per-profile prompt

The prompt layer resolves in this order: the profile override, the global override, the shipped
default. `coachhud --prompt` prints which one is in use, and `coachhud --prompt-diff` shows how
it differs from the default. See [the prompt page](prompt/index.md).

An override saved by an older version is never overwritten when a new version ships a different
default: the app reports *default updated* and lets you review the diff.

## Notes

- Profiles never store keys: credentials live in the OS keyring or the environment, shared by
  every profile.
- The capture target is shared too. If two games need two different windows, re-attach with the
  picker after switching profile — the app never guesses which window you mean.
- Nothing in a profile can re-enable a forbidden feature: fair-play limits are enforced by the
  code and by the hygiene gate, not by configuration.
