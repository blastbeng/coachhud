# Local model (llama.cpp)

CoachHUD can run the model itself: a managed `llama-server` on loopback, with the
advice produced on your machine and nothing sent anywhere. This page describes what
the manager does today, how to drive it from the command line, and — plainly — the
parts that are not written yet.

## What is implemented

**The binary.** `llamacpp.binary_mode = managed` downloads a pinned `llama-server`
release for your platform and backend into
`~/.local/share/coachhud/llamacpp/bin/<build-id>/`. The archive is checked against
its published SHA256 **before** anything is unpacked, extracted into a temporary
directory next to its final home, and switched with a pointer file written through a
temporary file and a rename. A build is never overwritten in place: `previous.json`
keeps the one that was current, so `--llamacpp rollback` is one command.

`llamacpp.binary_mode = external` points at a `llama-server` you built or installed
yourself (`llamacpp.binary_path`); the manager then resolves, spawns and stops it like
any other build and never downloads anything.

```sh
coachhud --llamacpp install --llamacpp-from ./llama-b6000-bin-ubuntu-x64.zip \
                            --llamacpp-sha256 <hex>
```

`install` refuses an archive without a digest, an archive whose digest does not match,
and an archive that contains no `llama-server` binary — the three ways a bad download
used to become a "successful" build that could not run.

**The device.** Enumeration is read-only and never touches a game process: `/sys/class/drm`
on Linux (name, total and free VRAM from `mem_info_vram_*`) and `nvidia-smi` on
Windows. `llamacpp.device_policy = auto` picks the card with the most free VRAM that is
**not** the primary display adapter and prints why; `manual` uses
`llamacpp.device_index`; `split` spreads the layers with `llamacpp.tensor_split`. A
machine with no GPU is not an error: the choice is "CPU only" and the server starts
anyway.

**The process.** It listens on `127.0.0.1` with a port the kernel hands out and an
ephemeral API key generated at every start, waits for `/health` with a timeout instead
of assuming, keeps a ring buffer of the child's output, restarts a crashed server with
backoff up to a cap, unloads after `llamacpp.idle_unload_s` of inactivity, holds a
single-instance lock that names the pid holding it, and reaps the child on exit —
including an unhandled exception, because the stop is registered with `atexit`.

```sh
coachhud --llamacpp status
```

```text
devices: #0 NVIDIA GeForce RTX 4090: 23456 of 24564 MB free, nvidia, primary display; #1 NVIDIA GeForce RTX 3060: 11000 of 12288 MB free, nvidia
selected: #1 NVIDIA GeForce RTX 3060: 11000 of 12288 MB free, nvidia (the GPU with the most free VRAM that is not the primary display)
binary: mode managed, update notify, platform linux, machine x86_64
binary: not installed; the pinned build is b6000-linux-cpu (llama-b6000-bin-ubuntu-x64.zip)
server: stopped
```

Every start and stop is visible in `--doctor --llamacpp`, which also prints the VRAM
headroom left to the game (`llamacpp.vram_headroom_mb`, 2 GiB by default) and says
`needs setup` — never a failure — until a binary exists.

## Hardware: two GPUs, one GPU, no GPU

Two GPUs are the recommended setup: the game renders on one, the model runs on the
other, and neither waits for the other. `auto` proposes exactly that.

One GPU is supported and the manager says what it costs: inference competes with
rendering for VRAM and compute, so expect fewer frames and some stutter while the model
answers. The choice is marked `coexistence` in `--llamacpp status`, and
`llamacpp.idle_unload_s` is the lever that keeps the card free while you play.

No GPU works end to end on the CPU build. It is slower, it is documented, and it is
never silently throttled.

The pinned builds are x64. On another architecture `--llamacpp status` says so and
points at `binary_mode = external`, which is the honest answer rather than a download
that 404s.

## Not implemented yet

This is the half of the local model that issue #2 still tracks, and the app does not
pretend otherwise: there is no model manager (HuggingFace browsing, GGUF header
parsing, `mmproj` detection, memory estimate, resumable download), no Local model page
in the interface, and no `llamacpp-managed` provider row in `--providers`. Until those
land, start the server with `--llamacpp start --llamacpp-model <file.gguf>` and point a
custom OpenAI-compatible provider at the loopback URL it prints.

No weights and no `llama-server` binary are ever shipped in a release archive: first
use downloads them, with explicit consent.
