# Hardware: two GPUs, one GPU, no GPU

The model runs on the same machine as the game. That is the whole point of the managed
engine — nothing leaves the machine — and it is also the only resource question CoachHUD
has to answer before it starts anything: which card runs the model, and whether the model
fits next to the game.

Two GPUs are the recommendation, one is supported with a stated cost, and none must still
work. This page describes what the app measures, how it chooses, and the numbers it shows
before a download.

## What is measured, and how

Enumeration is read-only and never touches a game process: it reads files the kernel
publishes and the text one command prints.

- **Linux** — `/sys/class/drm/card*/device`. The card's name comes from the PCI ID and
  the driver, the total VRAM from `mem_info_vram_total` and the free figure from
  `mem_info_vram_total - mem_info_vram_used`. `i915` and the proprietary `nvidia` module
  publish neither file, so such a card is listed with its name and an unknown size instead
  of being dropped from the list.
- **Windows** — DXGI through `ctypes` for the adapter list (name, PCI vendor, dedicated
  VRAM), merged with `nvidia-smi` for the free figure. DXGI is what makes an AMD card and
  an Intel iGPU exist at all, and it is why an AMD-only machine is offered the Vulkan build
  instead of the CPU one. The vendor comes from the PCI ID (`VEN_10DE`, `VEN_1002`,
  `VEN_8086`), never from the adapter name, which an OEM or a localisation can rewrite.
  `nvidia-smi` answers the question DXGI cannot — how much is free right now — and it
  answers for NVIDIA alone, so a card whose free VRAM nobody reports is listed as "free
  VRAM unknown", never as zero, which would read as "this card is full".
- **Nothing readable** — if neither source answers, the state is "device unknown"
  (`local.devices_unknown`): the list is empty, the user picks a device by index, and no
  exception reaches the status line. A failed enumeration is never an error in the app.

## How the device is chosen

`llamacpp.device_policy` has three values, all reachable from the Local model page:

| Policy | What it does |
| --- | --- |
| `auto` (default) | the card with the most free VRAM that is **not** the primary display adapter, with the reason printed |
| `manual` | the card at `llamacpp.device_index` |
| `split` | spreads the layers over several cards using the weights in `llamacpp.tensor_split` |

The index a DXGI or `nvidia-smi` probe returns is not the name `llama-server` accepts:
`--device` wants `Vulkan0`, `CUDA0` and so on, in the order the binary itself prints. The
app therefore asks the binary once (`llama-server --list-devices`), caches that list, and
matches our description against it. When nothing matches — a driver that renames a card
between the two enumerations — the flag is left out and the log says which names it saw,
because a server that refuses to start over a device name is worse than one that runs on
the backend's default card.

Naming the device is not enough to make it do the work: the weights move with `-ngl`, and
without it `llama-server` stays on the CPU while the status line talks about a GPU. Every
layer is offloaded by default — llama.cpp degrades from there on its own when the card
cannot hold them — and an entry that set its own layer count keeps its own number.

## Two GPUs: the recommendation

The game renders on one card and the model runs on the other, so neither waits for the
other. `auto` proposes exactly that: the card with the most free VRAM that is not the
primary display adapter. The coexistence preset below is never applied when two GPUs are
detected — there is no contention to mitigate.

## One GPU: supported, with a cost stated first

One card works, and the Local model page says what it costs before the first start: the
inference competes with the rendering for VRAM and compute, so expect fewer frames and
some stutter while an answer is produced. That sentence appears once, next to the
**coexistence preset** (`llamacpp.coexistence`, on by default), which then applies to
every start on that machine. *Do not show this again* hides it
(`llamacpp.coexistence_notice = false`) and leaves a button on the same card to show it
again, so the cost is never repeated on every visit and is never unreachable:

- at most **20 GPU layers** offloaded, instead of all of them;
- a context of at most **4096 tokens**, instead of 8192;
- an unload after **300 s** of idleness;
- `llama-server` started **below normal priority** (`nice -n 10` on Linux, the
  below-normal priority class on Windows), so the game keeps the scheduler's attention;
  the per-model process priority (`--prio`, `low` is the floor) is capped to `low` too.

Each value is a ceiling, not a raise: an entry that already asks for fewer layers, a
smaller context or a shorter idle time keeps its own number. The page shows the preset with
those values, a checkbox switches it off, and `--llamacpp status` prints the numbers it
will use on a `preset:` line. Nothing about it blocks a start: the app never refuses to run
on one card.

## No GPU: the CPU build, documented as slow

With no GPU the choice is "CPU only" and the server starts anyway. It is slower, it is
documented, and it is never silently throttled: the search screen states plainly that
inference will be slow (`local.search_cpu`) and the fit test switches from VRAM to the
installed RAM minus a 4 GiB system reserve.

The pinned builds are x64. On another architecture `--llamacpp status` says so and points
at `binary_mode = external`, which is the honest answer instead of a download that 404s.

## Does the model fit next to the game?

A model is measured before it is offered, and the measurement includes the game:

- weights and projector are exact — the repository listing publishes their bytes;
- the KV cache is an estimate: 18% of the weights at the default context, scaled by the
  context the server will really be started with;
- buffers are added on top;
- the total is compared against the free VRAM the detected cards report, **minus**
  `llamacpp.vram_headroom_mb` (2048 MiB by default, drawn on the Local model page).

A plan that does not fit that budget is marked "it will not fit alongside the game"
(`local.fit_over`) and the smaller quant is the answer, never a silent offer. With no GPU
the same test uses the RAM budget. When the platform will not say how much memory it has,
the budget is unknown and the size test stops excluding models instead of excluding all of
them.

The search screen applies this filter by default and explains each excluded entry. One
escape hatch exists, off by default and never saved: **show models that do not fit**, a
checkbox on the search card. There is no hatch for text-only models — a model that cannot
see the screen has nothing to coach from — so those are listed read-only with their reason.

## Reading the numbers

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
preset: 20 GPU layers, 4096 context, unload after 300 s idle, low process priority
```

`devices:` names every detected card, its total and free VRAM, its vendor and whether it
drives the display; `selected:` repeats the choice and the reason for it. On a machine with
one card the last line carries the coexistence preset; with two it is absent.
`--doctor --llamacpp` prints the same devices with the headroom left to the game, and says
`needs setup` — never a failure — until a binary exists.
