# Local model (llama.cpp)

CoachHUD can run the model itself: a managed `llama-server` on loopback, with the
advice produced on your machine and nothing sent anywhere. This page describes what
the manager does today and how to drive it from the command line.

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
coachhud --llamacpp install              # the pinned release built for this machine
coachhud --llamacpp update               # check first, then replace it while no server runs
coachhud --llamacpp install --llamacpp-from ./llama-server.zip --llamacpp-sha256 <hex>
```

With no archive given, `install` reads the release metadata, picks the asset that matches
this platform, backend and architecture, and takes the SHA256 from that same metadata: the
digest is never a hash somebody typed. It refuses an archive without a digest, an archive
whose digest does not match, and an archive that contains no `llama-server` binary — the
three ways a bad download used to become a "successful" build that could not run.

**The update.** `--llamacpp update` opens with a check, not a download: it reads the
release metadata, compares the build the release publishes for this machine with the one on
disk and prints the answer. `llamacpp.binary_update = off` makes no check at all and says
so, `notify` (the default) stops at the sentence and at an **Update** button in the Local
model page, and `auto` installs by itself — but only while no server is running, because an
update never replaces the executable a live `llama-server` has open. A build that is already
current exits with code `3` instead of re-downloading the archive it already has. The build
that was current stays on disk as the previous one, so **Roll back** in the same page (or
`--llamacpp rollback`) puts it back, and the note names the build that is current again.

**The weights update.** Every installed entry records the HuggingFace file digests and a
revision of the build it came from, so an update is a comparison against facts instead of
file names. `--llamacpp models check [<id>]` is read-only: it asks each installed model's
repository once, prints whether the build is current or a newer one is available with the
changed files and download size, exits `0` when an update is due and `3` when there is
nothing to install. `--llamacpp models update [<id>] --llamacpp-accept-license` downloads
the newer files into a staging folder beside the installed ones, verifies every size and
SHA256, and only then moves the working weights to `<id>.previous` and switches the new
build into place; a cancelled or corrupt download leaves the working model untouched and
refuses to run while `llama-server` is live. The previous weights are never deleted as a
side effect: `--llamacpp models cleanup [<id>]` removes them after an explicit action, and
`--llamacpp rm <id>` also removes them when the whole entry goes. An entry added from a
local file path has no repository to compare, and the check says so instead of failing.
The Local model page exposes the same flow: **Check for updates** marks a due row with
`update available`, **Update the selected model** asks for confirmation before the
download, and **Remove previous files** asks again before freeing the old weights.

**The build.** Which llama.cpp backend is downloaded is decided by the cards, never by
guesswork: an NVIDIA GPU gets the **CUDA** build — its own runtime, the fastest path there —
and an AMD or an Intel one gets **Vulkan**, the only build those cards can run. On an NVIDIA
machine Vulkan stays a choice, because a driver release can disagree with CUDA: it is the
row `llamacpp.backend` in the Local model page, or the same key on the command line. A value
the cards cannot execute is replaced by that default and the reason is printed, instead of a
391 MB download that ends with no device. A CUDA build is linked against a runtime it does
not ship, so the matching `cudart-…` archive is downloaded with it, verified like the server
and placed beside `llama-server` — without it the server starts, lists no device and answers
from the CPU while every status line says "GPU". The installed build is labelled from the
archive that was really downloaded, so a Vulkan download can never land in a directory called
`…-cpu`.

**The device.** Enumeration is read-only and never touches a game process, and the
choice is explicit: `llamacpp.device_policy = auto` picks the card with the most free
VRAM that is not the primary display adapter and prints why, `manual` uses
`llamacpp.device_index`, `split` spreads the layers with `llamacpp.tensor_split`. A
machine with no GPU is not an error: the choice is "CPU only" and the server starts
anyway. What each source reports, and how a model is measured against the card, is on
[the hardware page](hardware.md).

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
backend: cuda (auto: cuda is the build these cards want)
binary: not installed; the pinned build is b13269-linux-cuda (llama-b13269-bin-ubuntu-cuda-13.5-x64.tar.gz)
server: stopped
idle: unloads after 300s idle
```

Every start and stop is visible in `--doctor --llamacpp`, which also prints the VRAM
headroom left to the game (`llamacpp.vram_headroom_mb`, 2 GiB by default) and says
`needs setup` — never a failure — until a binary exists. `--doctor --live --llamacpp`
resolves the active entry against HuggingFace without downloading anything and prints the
files, the size and the vision state it would get; when the network is the problem it is a
`SKIP` and the exit code stays 0.

**Thinking.** `llamacpp.reasoning` is `off` by default and is passed to the server as
`--reasoning off`. A vision-language model left alone spends the whole token budget
thinking out loud and the request comes back with an empty `content` and a truncated chain
of thought on the panel; the coach wants the answer, so thinking is opt-in. `auto` lets the
chat template decide, `on` thinks first and answers second. `--llamacpp status` prints the
mode in use.

**Idle unload.** `llamacpp.idle_unload_s` (0 keeps the weights resident) is counted from
the last ask: every request through the managed provider records the use, and the window's
two-second state tick stops the server once the limit has passed, so the card goes back to
the game instead of holding the model until the app exits. A model entry with its own
`idle_unload_s` overrides the global value for that model. Both numbers are printed — the
effective one by `--llamacpp status`, the configured one by `--doctor --llamacpp` — and a
`--llamacpp start` says in its own output that it stops the server when the command exits,
because a shell command cannot outlive itself.

**Server and binary settings.** The Local model screen draws the keys that used to live only
in the file: `llamacpp.binary_mode` (`managed` or `external`) and `llamacpp.binary_path` under
the binary card, then `llamacpp.port`, `startup_timeout_s`, `idle_unload_s`, `reasoning`,
`models_dir` and `extra_args` under the start/stop controls that read them. A row written
there goes into the configuration at once, because the binary manager resolves the executable
when it is asked and the server reads the rest at spawn time — nothing waits for Save, and a
typed port is the port the next start listens on. Every key the schema declares is now either
drawn by a screen or declared as deliberately not a control — an environment variable name, or a
value the app writes itself — and `tests/qa/test_qa_bindings.py` fails on the one that is
neither. The Search screen draws `search.fetch_max_bytes` and `search.google_cse_cx`, and the
Memory screen shows `memory.db_path` read-only, because the file is opened on start and switching
it from a running window would leave the open store writing the previous one.

## Hardware

Two GPUs are the recommendation — the game on one, the model on the other — one is
supported with a stated cost, and no GPU must still work. The enumeration, the device
policy and the VRAM accounting that decides whether a model fits next to the game are
on their own page: [Hardware: two GPUs, one GPU, no GPU](hardware.md).

## The weights

What the manager checks before offering a model — the GGUF header, the projector,
the fit estimate, the search filter and the verified download — is on its own page:
[Models: search, projector and download](models.md).

## The Local model screen

Settings → Model → **Local model** is the whole chain on one page, in the order it
becomes true. Nothing here needs the command line.

1. **llama-server.** Says whether the engine is installed, which build and which
   backends this platform publishes, and offers one button. The download asks the
   release metadata which archive belongs to this machine and which SHA256 it must
   have — the digest is checked before anything is extracted, so a tampered or truncated
   archive is refused, not installed. In `external` mode the button is hidden and the
   path you configured is shown instead.
2. **Models.** The weights on disk with quant, size, vision and state, plus *Check for
   updates*, *Update the selected model* and *Remove previous files*: an update keeps the
   old weights until you explicitly delete them, and walks through a confirmation before
   it downloads. *Use this model* points the app at the row, *Delete the files* asks
   first and then frees the space. When the active model has no projector the page says
   "text only" once and lists real vision models that ship one.
3. **Add a model.** Search Hugging Face, then *What would this download?* resolves the
   repository and shows the files, the total size and whether a projector exists.
   *Download* stays disabled until the licence tick is on: consent is the button.
   A large file shows a progress bar, because a frozen window reads as a crash.
4. **Hardware.** The detected GPUs with their free VRAM, then automatic / this device /
   split, the headroom left to the game and, on a single-GPU machine, the sentence about
   frame drops — stated once, dismissible, never blocking, and a button on the same card
   brings it back. The **Build** row is the one that decides
   which llama.cpp binary is downloaded: NVIDIA offers CUDA (the default) and Vulkan, an
   AMD or Intel card offers Vulkan only, and the line under it says what the app resolved
   and why.
5. **The server.** Start, stop, and the last lines of `llama-server` output. In daily use
   you never press it: an ask starts the server, loads the model and resolves the
   loopback URL and the ephemeral key for that request.

The provider card follows: selecting **Local model (managed llama.cpp)** shows no
endpoint and no API key, because there is nothing to type — it shows what is installed
and a button that opens this screen.

## What is not in the archive

No weights and no `llama-server` binary are ever shipped in a release archive: first
use downloads them, with explicit consent.
