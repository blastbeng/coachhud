# Configuration

CoachHUD is configured by a single TOML file. Every key has a default, so the file
only contains what you decide to change, and unknown keys are rejected: a typo
fails loudly instead of being ignored.

## Where the file lives

| Platform | Configuration | Data, logs, memory |
| --- | --- | --- |
| Linux | `$XDG_CONFIG_HOME/coachhud/config.toml` (default `~/.config/coachhud/`) | `$XDG_DATA_HOME/coachhud` (default `~/.local/share/coachhud`) |
| Windows | `%APPDATA%\coachhud\config.toml` | `%LOCALAPPDATA%\coachhud` |

Precedence, highest first: `--config PATH`, then `COACHHUD_CONFIG`, then the
platform directory. A missing file is not an error — you are simply running on the
defaults, and `--doctor` reports that as a `WARN`.

## Inspect and change without an editor

```sh
coachhud --dump-config                  # the complete effective configuration as TOML
coachhud --set provider.max_tokens=900  # validate, then write atomically
coachhud --set delivery.channels='["panel", "toast"]'
coachhud --dump-config > my-config.toml
```

`--set` parses the value as TOML when it can (`900` is an integer, `true` a
boolean, `["a", "b"]` a list) and as a plain string otherwise, so
`app.language=it` works without quotes. The file is written to a temporary file and
moved into place: an interrupted write never leaves half a configuration.

## Shape of the file

```toml
schema_version = 2
active_profile = "default"

[app]
language = "en"          # en | it
safe_mode = false        # force search, memory and MCP off

[provider]
id = "echo"              # provider id from the catalog
model = "echo-1"
max_tokens = 700

[capture]
backend = "auto"         # auto | windows_capture | mss | fake
max_width = 1280

[delivery]
channels = ["panel"]

[search]
enabled = false

[memory]
enabled = false

[mcp]
enabled = false

[profiles.default]
game = ""
context = "singleplayer"  # singleplayer | online
```

An MCP server is one table per server, appended to the same file; it starts disabled and the
dumped configuration never writes `servers = []`, so the block can follow any other section:

```toml
[mcp]
enabled = true

[[mcp.servers]]
id = "local"
transport = "stdio"
command = "mcp-server"
args = ["--stdio"]
enabled = true

[mcp.servers.tools.echo]
policy = "auto"
```

The [reference](reference.md) lists every key, its type, default and range. It is
generated from the schema, so it cannot drift from the code.

## Profiles

A profile is a game. `active_profile` selects one, `--profile NAME` overrides it
for a single run, and a profile is created with one command:

```sh
coachhud --set profiles.ranked.context=online
```

`context` is a fair-play switch:

- `singleplayer` (default) — the optional subsystems are available and continuous
  mode stays off until you turn it on.
- `online` — continuous mode never starts on; the UI warns if you try to enable
  it. The app does not become "safer" by itself: it still only reads pixels, and
  the game's terms of service still come first.

## Schema version and migrations

`schema_version` records the shape of the file. A file written by an older release
is migrated on load, one step at a time; a file written by a *newer* release is
refused with a clear message instead of being half-understood. Downgrading the app
never silently degrades the configuration.

## Secrets

API keys do not belong in this file by default. The lookup order is:

1. the OS keyring (`provider.api_key_storage = "keyring"`, the default),
2. the environment variable named by `provider.api_key_env` (default
   `COACH_API_KEY`),
3. a plaintext value in the local configuration, only if you explicitly choose
   `api_key_storage = "plaintext"` — the app warns you about it.

Test credentials and endpoints belong in `config.local.toml` (gitignored) or in the
environment, never in the repository.

## Hot reload and validation

The loader validates the whole tree on every load and reports every problem at once,
each with its dotted path. The GUI reloads the file when it changes on disk; nothing
is applied half-way. `coachhud --doctor` prints the file in use, its schema version,
the active profile and its play context: one doctor screenshot tells the whole story.
