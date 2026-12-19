# Models: search, projector and download

A model is usable here only when it can see the screen and fits the machine next to
the game. This page describes how the manager decides both, what it verifies before a
download and what the command line prints.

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
  ornith-1.5-9b: installed, vision, Q4_K_M, 5926 MB at 8192 ctx (weights 5100, projector 218, KV 96, buffers 512)
  on disk: ornith-1.5-9b from ornith-ai/Ornith-1.5-9B-GGUF, Q4_K_M, 2 file(s), 5318 MB, vision
```

`text-only` is printed only for an entry whose projector is really missing from disk: an
entry that is not installed yet has no verdict, so its line stops at `not installed`
instead of claiming a capability the manager cannot see. When the only installed entry
has no projector, the command names the vision models that ship one:

```text
models: the active entry has no mmproj, so it is text-only. Vision models that ship a projector:
  ggml-org/Qwen2.5-VL-7B-Instruct-GGUF
  ggml-org/gemma-3-4b-it-GGUF
  ggml-org/SmolVLM2-2.2B-Instruct-GGUF
```

`add` refuses to download without `--llamacpp-accept-license`: the licence of the model
you are about to fetch is part of the decision, not a checkbox nobody reads.

Two flags exist for the cases where the words are the awkward part. `--llamacpp add
--llamacpp-repo <source>` names the source instead of trailing it — the same command as
`models add <source>`, which is what a script or a message from the search screen can paste.
`--llamacpp start --llamacpp-model <path.gguf>` loads a file you already own, bound to no entry: the
server runs it as it is, said plainly in its output, and the per-entry settings of the Models list do
not apply.

**Three sources, one field.** The search field on the Local model page and the `models add`
argument accept the same three things: an `owner/name` repository id typed by hand, a Hugging Face
link (`huggingface.co/...` or `hf.co/...`), or the direct address of a `.gguf` file
(`https://.../model.gguf`, `file://...`). The fourth is a local `.gguf` path on this machine: the
file is not copied over the network, it is bound as the weights of the entry, and an `mmproj*.gguf`
sitting beside it is bound as the projector. A direct URL or a local file with no projector stays
**text-only** and read-only, with the reason on the verdict card: there is no switch for it, exactly
as for a repository without an `mmproj`.

**Per-model settings.** Selecting a row in the Models list fills the editor under it —
quantisation preference, projector binding, chat template, Jinja template engine, context size,
GPU layers, CPU threads, batch, flash attention, process priority, temperature, top-p, top-k,
min-p, idle unload and extra server arguments —
and *Save this model's settings* writes the entry into `llamacpp.models` immediately, with the
same validation the configuration gate applies. The chat template reaches
`llama-server` as `--chat-template` after `--jinja` when the Jinja engine is enabled, because
the pinned build only accepts a custom Jinja template once Jinja is on. The process priority
maps to `--prio` (`low` -1, `normal` 0, `medium` 1, `high` 2, `realtime` 3), and the `normal`
default emits no flag at all. A zero stays a zero: temperature `0` is greedy
sampling and `top-k 0` disables it, so neither is replaced by a default when the file is read
back and passed to `llama-server`. The quantisation preference is honoured when the entry is
installed, updated or checked: `Q5_K_M` plans the `Q5_K_M` file and stays on it across updates, and
the quant picker on the verdict card sends the same preference with the download.

**The download** is resumable and verified. The file lands as `<name>.part`, resumes
with a `Range` request, is hashed while it streams, and is renamed only when the size
and — when HuggingFace publishes one — the SHA256 match; a mismatch deletes the partial
file and says so. A disk-space check happens before the first byte. A direct URL announces
its size with a HEAD request (a `stat` for a `file://` source), and that announced size is
what the disk check and the size verification use; the hash computed while streaming is
recorded in the manifest. Browsing uses the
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

