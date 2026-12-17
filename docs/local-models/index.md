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

**The device.** Enumeration is read-only and never touches a game process: `/sys/class/drm`
on Linux (name, total and free VRAM from `mem_info_vram_*`) and, on Windows, DXGI through
`ctypes` for the adapter list (name, PCI vendor, dedicated VRAM) merged with `nvidia-smi`
for the free figure. DXGI is what makes an AMD card and an Intel iGPU exist at all — it is
why an AMD-only machine is offered the Vulkan build instead of the CPU one — and the vendor
comes from the PCI ID (`VEN_10DE`, `VEN_1002`, `VEN_8086`), never from the adapter name,
which an OEM or a localisation can rewrite. `nvidia-smi` answers the question DXGI cannot
("how much is free right now") and it answers it for NVIDIA alone, so a card whose free VRAM
nobody reports is listed with its capacity and an explicit "free VRAM unknown" — never with
a zero, which would read as "this card is full". `llamacpp.device_policy = auto` picks the
card with the most VRAM it can use that is **not** the primary display adapter and prints
why; `manual` uses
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

## Hardware: two GPUs, one GPU, no GPU

Two GPUs are the recommended setup: the game renders on one, the model runs on the
other, and neither waits for the other. `auto` proposes exactly that.

One GPU is supported and the manager says what it costs: inference competes with
rendering for VRAM and compute, so expect fewer frames and some stutter while the model
answers. `--llamacpp status` names the choice `coexistence` and prints the numbers it will
use on a `preset:` line, because the **coexistence preset** (`llamacpp.coexistence`, on by
default) applies to every start on that machine:

- at most **20 GPU layers** offloaded, instead of every layer;
- a context of at most **4096 tokens**, instead of 8192;
- an unload after **300 s** of idleness;
- `llama-server` started **below normal priority** (`nice -n 10` on Linux, the
  below-normal priority class on Windows) so the game keeps the scheduler's attention.

Each value is a ceiling: a model entry that already asks for fewer layers, a smaller
context or a shorter idle time keeps its own number. The preset is shown with those
values on the Local model page, a checkbox switches it off, and nothing is applied when
two GPUs are detected — there is no contention to mitigate there.

No GPU works end to end on the CPU build. It is slower, it is documented, and it is
never silently throttled.

The pinned builds are x64. On another architecture `--llamacpp status` says so and
points at `binary_mode = external`, which is the honest answer rather than a download
that 404s.

## The weights

Weights are never in the repository, in the virtual environment or in a release archive:
they live under `<data>/models/<entry-id>/` (`llamacpp.models_dir` moves them) and a
manifest beside them records what was installed, from where and when.

The header of a GGUF file is read **before** anything is offered. It names the
architecture, the layer count, the context, the quantization and, for a
mixture-of-experts file, how many experts are used; the size of the weights comes from
where the tensor data actually starts, so the estimate does not depend on the file name.

Vision is a property of the file, never of the entry: an entry is vision-capable only
when an `mmproj` projector is bound to it. The shipped default is the GGUF release of
`Ornith-1.5-9B` (9B dense), `ornith-ai/Ornith-1.5-9B-GGUF`: llama.cpp loads GGUF only, so
the safetensors repository of the same model is never offered as a download. That release
ships an `mmproj`, and the app binds it — the model card of the upstream repository
advertises vision through LoRA adapters, which llama.cpp cannot load as a projector, but
the GGUF repack carries a real one, so `--doctor` reports "vision" only when the projector
is on disk. A repository that publishes no GGUF anywhere is refused with the search
command to run, and one that publishes safetensors only is resolved to its `-GGUF` repack,
with the substitution printed: nothing is silently replaced.

The memory estimate is weights + projector + KV cache at the chosen context + 512 MB of
compute buffers, compared with the free VRAM **minus** `llamacpp.vram_headroom_mb`
(2 GiB by default) that is left to the game. A model that does not fit is reported as
"will not fit alongside the game", together with the smaller quant to try, and is not
installed silently.

The **search screen applies the selection policy**, and so does `--llamacpp search`: a
repository is offered only when it ships a GGUF, an `mmproj` projector and an estimate that
fits the free VRAM minus the headroom — on a CPU-only machine the installed RAM minus a
4 GiB reserve, with the warning that inference will be slow. Everything else is listed with
the verdict that excluded it (`text-only`, `oversized`, `no-gguf`) and the numbers behind
it, and the number of hidden entries is printed under the table. Text-only entries are always
listed, read-only, with the reason: there is no switch for them, because a model that cannot see
the screen is a configuration mistake in this product, not a preference. One switch, off by
default, brings back the models that do not fit a machine that could still run something smaller.

```sh
coachhud --llamacpp models                      # entries, what is installed, the estimate
coachhud --llamacpp models search "qwen2.5-vl"  # or: --llamacpp search --llamacpp-query "..."
coachhud --llamacpp models add ggml-org/Qwen2.5-VL-7B-Instruct-GGUF --llamacpp-accept-license
coachhud --llamacpp start --llamacpp-id qwen2.5-vl-7b-instruct
coachhud --llamacpp models rm qwen2.5-vl-7b-instruct --llamacpp-purge
```

```text
models: /home/<user>/.local/share/coachhud/models
  ornith-1.5-9b: installed, text-only, Q4_K_M, 5712 MB at 8192 ctx (weights 5100, projector 0, KV 96, buffers 512)
models: the active entry has no mmproj, so it is text-only. Vision models that ship a projector:
  ggml-org/Qwen2.5-VL-7B-Instruct-GGUF
  ggml-org/gemma-3-4b-it-GGUF
  ggml-org/SmolVLM2-2.2B-Instruct-GGUF
```

`add` refuses to download without `--llamacpp-accept-license`: the licence of the model
you are about to fetch is part of the decision, not a checkbox nobody reads.

Two flags exist for the cases where the words are the awkward part. `--llamacpp add
--llamacpp-repo <owner/name>` names the repository instead of trailing it — the same command as
`models add <owner/name>`, which is what a script or a message from the search screen can paste.
`--llamacpp start --llamacpp-model <path.gguf>` loads a file you already own, bound to no entry: the
server runs it as it is, said plainly in its output, and the per-entry settings of the Models list do
not apply.

**The download** is resumable and verified. The file lands as `<name>.part`, resumes
with a `Range` request, is hashed while it streams, and is renamed only when the size
and — when HuggingFace publishes one — the SHA256 match; a mismatch deletes the partial
file and says so. A disk-space check happens before the first byte. Browsing uses the
public HuggingFace API (`filter=gguf`, sorted by downloads) and an `HF_TOKEN` from the
environment is used when present: it is read, sent as a header, and never written or
logged.

The first-run card states the size the repository publishes **before** the button is
pressed, and names the bytes already on disk when a previous attempt was interrupted, so a
second try reads as a continuation and not as a restart. While the transfer runs the line
under the bar shows bytes, percentage, rate and the time left, and *Cancel download* stops
it between chunks, deleting the `.part` file: closing the walkthrough cancels the transfer
the same way instead of leaving it running in the background.

**The provider row** is `llamacpp-managed` in the catalog: a static entry with a
placeholder endpoint whose base URL, port and ephemeral key are resolved at runtime
from the running server, and whose vision capability comes from the bound projector. It
is the single definition of "the local model", so nothing can drift from a second copy.

## The Local model screen

Settings → Model → **Local model** is the whole chain on one page, in the order it
becomes true. Nothing here needs the command line.

1. **llama-server.** Says whether the engine is installed, which build and which
   backends this platform publishes, and offers one button. The download asks the
   release metadata which archive belongs to this machine and which SHA256 it must
   have — the digest is checked before anything is extracted, so a tampered or truncated
   archive is refused, not installed. In `external` mode the button is hidden and the
   path you configured is shown instead.
2. **Models.** The weights on disk with quant, size, vision and state. *Use this model*
   points the app at the row, *Delete the files* asks first and then frees the space.
   When the active model has no projector the page says "text only" once and lists
   real vision models that ship one.
3. **Add a model.** Search Hugging Face, then *What would this download?* resolves the
   repository and shows the files, the total size and whether a projector exists.
   *Download* stays disabled until the licence tick is on: consent is the button.
   A large file shows a progress bar, because a frozen window reads as a crash.
4. **Hardware.** The detected GPUs with their free VRAM, then automatic / this device /
   split, the headroom left to the game and, on a single-GPU machine, the sentence about
   frame drops — stated once, never blocking. The **Build** row is the one that decides
   which llama.cpp binary is downloaded: NVIDIA offers CUDA (the default) and Vulkan, an
   AMD or Intel card offers Vulkan only, and the line under it says what the app resolved
   and why.
5. **The server.** Start, stop, and the last lines of `llama-server` output. In daily use
   you never press it: an ask starts the server, loads the model and resolves the
   loopback URL and the ephemeral key for that request.

The provider card follows: selecting **Local model (managed llama.cpp)** shows no
endpoint and no API key, because there is nothing to type — it shows what is installed
and a button that opens this screen.

## Not implemented yet

Automatic update checks for models (replacing a quant with a newer build of the same
repository) are still to come: for now you add a new entry, start it, and remove the old
one with `--llamacpp-purge`.

No weights and no `llama-server` binary are ever shipped in a release archive: first
use downloads them, with explicit consent.
