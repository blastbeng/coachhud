# Getting started

This build ships the **foundations, the configuration core, the provider catalog and
capture**: a real command line, a validated configuration file, `--doctor`,
`--self-test`, an offline `echo` provider, the full provider catalog and window
targeting with a real capture backend plus the synthetic `fake` one. The picker
window and the overlay arrive in the next milestones, and this page says honestly
what you can do today.

## Requirements

- Windows 10/11, or Linux with an X11 session (Wayland is not supported for
  capture and the app will say so).
- Python 3.12 or newer when running from source. The packaged build bundles its
  own interpreter.

## From source

```sh
git clone https://github.com/blastbeng/coachhud
cd coachhud
scripts/dev-env.sh            # Windows: pwsh scripts/dev-env.ps1
```

`dev-env.sh` creates **one** virtual environment at `.venv` and installs the
project plus the dev extras into it. Nothing is installed globally, ever. Use the
environment through `make` or directly:

```sh
make check                    # every gate: lint, tests, self-test, doctor, docs
.venv/bin/python -m coachhud --version
.venv/bin/python -m coachhud --self-test
```

On Windows the same chain is `pwsh scripts/check.ps1`.

## First run: check the machine

```sh
coachhud --doctor
```

Typical output on a fresh Linux checkout, before any configuration exists:

```text
CoachHUD 0.1.0 doctor
PASS python: 3.13.5 on Linux x86_64
PASS runtime: source checkout in .../.venv
WARN config: no file at ~/.config/coachhud/config.toml: built-in defaults are in use
PASS config dir: ~/.config/coachhud
PASS data dir: ~/.local/share/coachhud
WARN keyring: no OS keyring backend available; keys fall back to the environment variable
PASS provider: echo/echo-1 — offline, no key required
SKIP capture: mss unavailable: no X11 display (DISPLAY is unset): headless session
SKIP windows: x11: no X11 display (DISPLAY is unset): headless session
PASS delivery: channels: panel
SKIP search: disabled
SKIP memory: disabled
SKIP mcp: disabled
doctor: 6 PASS, 2 WARN, 0 FAIL, 5 SKIP
```

Read it as a promise: `PASS` is observed, `WARN` is degraded but usable, `SKIP`
is a subsystem that is not part of this build or is disabled, `FAIL` is the only
status that makes the command exit non-zero.

`--self-test` is the other half: it runs deterministic, headless checks of the
configuration, the echo provider, the fake grabber and the picker model, so a
packaged binary can prove it is sane without a display or a key.

## Configure the app

Everything has a default; the file only needs the keys you change. Create it with
one command instead of editing by hand:

```sh
coachhud --set app.language=it
coachhud --set provider.max_tokens=900
coachhud --dump-config          # print the complete effective configuration
```

`--set` validates before writing, writes atomically, and refuses typos: an
unknown key is an error, not a silent no-op. See
[Configuration](configuration/index.md) for the format, the profiles and the
[schema reference](configuration/reference.md) for every key.

## Point it at a model

Providers are data files in `coachhud/catalog/providers/`, grouped in four request
families. This build ships:

| Provider id | Family | Vision | Notes |
| --- | --- | --- | --- |
| `echo` | echo | no | Offline, deterministic, the factory default |
| `openai` | openai_compatible | yes | Bearer token, `/chat/completions` |
| `anthropic` | anthropic | yes | Messages API, system prompt as a field |
| `gemini` | gemini | yes | `:generateContent`, inline image parts |
| `bedrock` | bedrock | yes | InvokeModel signed with AWS SigV4 |
| `litellm-hybrid` | openai_compatible | yes | The gateway used for live checks |

```toml
[provider]
id = "litellm-hybrid"
model = "hybrid-model"
base_url = "http://<litellm-host>:4000/v1"
api_key_env = "COACH_API_KEY"
```

Keep the real host and key out of the repository: put them in `config.local.toml`
(gitignored), in the environment, or in the OS keyring. Keys are resolved in that
order — keyring first, environment second, a plaintext key in the config only if
you explicitly choose `provider.api_key_storage = "plaintext"`.

Then ask the machine to prove it:

```sh
coachhud --doctor --live            # /v1/models, the model, a minimal completion
coachhud --doctor --live --vision   # plus a synthetic frame, to prove images work
```

Without a key both commands report `SKIP` and exit 0, so CI and a fresh checkout
stay green while still telling the truth.

## What works today, and what does not

| Area | Today | Next |
| --- | --- | --- |
| CLI, config, profiles | usable | — |
| Providers | 4 families, keyring/env/plaintext keys, live doctor | full catalog and picker UI (M3) |
| `--doctor`, `--self-test` | usable | live probes grow per milestone |
| Provider | `echo` + 4 families, 5 catalog entries | full catalog of 30+ providers (M3) |
| Capture | `fake` synthetic frames | real backends and picker (M4) |
| Overlay, toast, voice | configured, not drawn | delivery milestone (M5) |
| Search, memory, MCP | config keys only | M8, M9, M10 |

Nothing here is claimed as working before it works: every page states the same
truth as `--doctor`.
