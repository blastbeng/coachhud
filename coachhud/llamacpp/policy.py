"""Which model the search screen is allowed to offer, and why the others are not.

The rule is one sentence and it is not negotiable: we offer vision models that fit this
machine. A model that cannot see the screen is a configuration mistake, because seeing
the screen is the whole product, and a model that does not fit is a download that ends in
an out-of-memory crash. Both are therefore excluded by default, and both keep an explicit
escape hatch for the user who knows what they are doing.

Two numbers have to stay honest here:

* a repository listing carries file sizes and nothing else, so the estimate at this
  stage is weights + projector + a KV share at the chosen context + buffers. The real
  header parse (:func:`coachhud.llamacpp.models.estimate`) wins the moment the file is on
  disk, and the UI says which of the two it is showing;
* on a CPU-only machine there is no VRAM to check, so the same filter runs against the
  installed RAM minus a reserve for the operating system and the game, and the screen says
  plainly that inference will be slow.

Nothing here touches the network: :class:`RepoPlan` is what
:meth:`coachhud.llamacpp.models.ModelManager.plan` already returns, so this module is pure
arithmetic over saved data and is fully testable offline.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from coachhud.config import Config
from coachhud.llamacpp.device import (
    Device,
    DeviceError,
    DevicesReport,
    choose_device,
    enumerate_devices,
    total_ram_mb,
)
from coachhud.llamacpp.models import BUFFERS_MB, DEFAULT_CONTEXT, MIB, Estimate, RepoPlan

#: Verdicts, as machine codes the UI turns into one translated sentence.
OFFERED = "offered"
TEXT_ONLY = "text-only"
OVERSIZED = "oversized"
NO_GGUF = "no-gguf"

#: The KV cache at the default context is roughly this share of a quantized model's
#: weights for the families llama.cpp users actually download (Q4_K_M, grouped-query
#: attention, 8k context). It exists only because the listing has no header to read; a
#: model whose GGUF is on disk is judged on the parsed numbers instead.
KV_SHARE = 0.18

#: What a CPU-only machine keeps for the operating system and the game: the RAM
#: equivalent of ``llamacpp.vram_headroom_mb``, and deliberately the larger of the two.
CPU_HEADROOM_MB = 4096


@dataclass(frozen=True)
class Candidate:
    """One repository as the policy sees it: what it costs, and whether it is allowed."""

    repo: str
    plan: RepoPlan
    estimate: Estimate
    #: The memory the model may use: free VRAM minus the game's headroom, or the RAM
    #: minus the reserve on a CPU-only machine. Zero means "not known", never "no room".
    budget_mb: float = 0.0
    verdict: str = OFFERED
    #: Why, in one clause, when the verdict is not :data:`OFFERED`.
    detail: str = ""
    #: ``True`` when the budget is the RAM one, so the caller can say which memory it means.
    cpu_only: bool = False

    @property
    def vision(self) -> bool:
        return self.plan.vision

    @property
    def offered(self) -> bool:
        """Return True when the model may be downloaded without an escape hatch."""
        return self.verdict == OFFERED

    @property
    def budget_known(self) -> bool:
        return self.budget_mb > 0

    def describe(self) -> str:
        text = f"{self.repo}: {self.estimate.total_mb:.0f} MB, {self.verdict}"
        return f"{text} ({self.detail})" if self.detail else text


def rough_estimate(
    plan: RepoPlan, *, context: int = DEFAULT_CONTEXT, buffers_mb: int = BUFFERS_MB
) -> Estimate:
    """Return the cost of ``plan`` from its file sizes alone, before anything is downloaded.

    The weights and the projector are exact — the listing publishes their bytes — while
    the KV cache is the documented :data:`KV_SHARE` of the weights, scaled by the context
    the server will be started with. It is marked as an estimate by the caller; a model
    that would only fit by pretending the cache is free does not fit.
    """
    weights = sum(item.size for item in plan.shards) / MIB
    projector = plan.projector.size / MIB if plan.projector else 0.0
    span = max(1, int(context)) / DEFAULT_CONTEXT
    return Estimate(
        weights_mb=weights,
        projector_mb=projector,
        kv_mb=weights * KV_SHARE * span,
        buffers_mb=float(buffers_mb),
        context=int(context),
        layers=0,
    )


def budget_for(devices: Sequence[Device], headroom_mb: int, ram_mb: int = 0) -> tuple[float, bool]:
    """Return the memory budget and whether it is the CPU-only RAM one.

    With one or more GPUs the budget is their combined free VRAM minus the headroom the
    game needs. Without one it is the installed RAM minus :data:`CPU_HEADROOM_MB`; when the
    platform will not say how much RAM there is, the budget is ``0`` — unknown — and the
    policy stops excluding on size instead of excluding everything.
    """
    found = list(devices)
    if found:
        free = sum(max(0, device.free_mb) for device in found)
        return float(max(0, free - max(0, int(headroom_mb)))), False
    if ram_mb <= 0:
        return 0.0, True
    return float(max(0, int(ram_mb) - CPU_HEADROOM_MB)), True


def target(
    config: Config,
    *,
    devices: DevicesReport | None = None,
    ram_mb: int | None = None,
) -> tuple[tuple[Device, ...], int, int]:
    """Return the devices, the VRAM headroom and the RAM the policy judges against.

    The device is the one the server will really launch on, resolved through the same
    :func:`choose_device` the process card uses, so a verdict and a command line cannot
    disagree. ``devices`` and ``ram_mb`` are injectable, which is how the tests stay off
    the hardware.
    """
    report = devices if devices is not None else enumerate_devices()
    found: tuple[Device, ...] = ()
    if report.devices:
        try:
            choice = choose_device(
                report,
                policy=str(config.get("llamacpp.device_policy", "auto") or "auto"),
                index=int(config.get("llamacpp.device_index", -1) or -1),
                tensor_split=[
                    float(weight) for weight in (config.get("llamacpp.tensor_split") or [])
                ],
            )
        except DeviceError:  # a policy the hardware cannot satisfy judges as "unknown"
            choice = None
        if choice is not None:
            found = choice.devices
    headroom = int(config.get("llamacpp.vram_headroom_mb", 2048) or 0)
    return found, headroom, int(ram_mb) if ram_mb is not None else int(total_ram_mb())


def judge(
    plan: RepoPlan,
    *,
    devices: Sequence[Device] = (),
    headroom_mb: int = 0,
    ram_mb: int = 0,
    context: int = DEFAULT_CONTEXT,
) -> Candidate:
    """Return the verdict for one repository: offered, text-only, oversized or no GGUF."""
    cost = rough_estimate(plan, context=context)
    budget, cpu_only = budget_for(devices, headroom_mb, ram_mb)
    detail = ""
    if not plan.shards:
        return Candidate(
            plan.repo, plan, cost, budget, NO_GGUF, "the repository has no GGUF", cpu_only
        )
    if not plan.vision:
        verdict = TEXT_ONLY
        if plan.url:
            detail = "no mmproj bound, so it cannot see the screen"
        elif plan.local_path:
            detail = "no mmproj next to the file, so it cannot see the screen"
        else:
            detail = "no mmproj in the repository, so it cannot see the screen"
    elif budget > 0 and cost.total_mb > budget:
        verdict = OVERSIZED
        where = "RAM" if cpu_only else "VRAM"
        detail = f"{cost.total_mb:.0f} MB needed, {budget:.0f} MB of {where} left" + (
            " after the reserve" if cpu_only else " after the headroom"
        )
    else:
        verdict = OFFERED
    return Candidate(plan.repo, plan, cost, budget, verdict, detail, cpu_only)


def unavailable(repo: str, reason: str) -> Candidate:
    """Return the verdict for a repository the model manager refuses to plan."""
    return Candidate(repo, RepoPlan(repo=repo), Estimate(), 0.0, NO_GGUF, reason)


@dataclass(frozen=True)
class SelectionPolicy:
    """The one escape hatch of the search screen: models that do not fit.

    There is no switch for text-only entries. A model that cannot see the screen is not a
    preference in this product, so those rows are always listed read-only with the reason
    and they are never offerable: hiding them would leave the user wondering, and showing
    them behind a toggle would read as "you can have this".
    """

    show_oversized: bool = False

    def keeps(self, candidate: Candidate) -> bool:
        """Return True when this candidate may appear with the current policy."""
        if candidate.verdict in (OFFERED, TEXT_ONLY):
            return True
        if candidate.verdict == OVERSIZED:
            return self.show_oversized
        return False  # a repository without GGUF cannot be launched at all

    def apply(
        self, candidates: Iterable[Candidate]
    ) -> tuple[tuple[Candidate, ...], tuple[Candidate, ...]]:
        """Return ``(kept, hidden)``; the caller prints the count of the second one."""
        kept: list[Candidate] = []
        hidden: list[Candidate] = []
        for candidate in candidates:
            (kept if self.keeps(candidate) else hidden).append(candidate)
        return tuple(kept), tuple(hidden)


def backend_choices(
    devices: Sequence[Device] | DevicesReport, *, system: str | None = None
) -> tuple[str, ...]:
    """Return the backends a user may pick with these cards, best first.

    The rule the product ships with: an NVIDIA card runs CUDA, which is its own runtime and
    the fastest path, with Vulkan still allowed because a driver can disagree with us; an
    AMD card has no CUDA at all, so Vulkan is the only thing offered; a machine with no GPU
    offers the CPU build and nothing else. ``auto`` is not in this tuple — it is the option
    that picks the default below, and it is what the factory configuration holds.
    """
    from coachhud.llamacpp.binary import available_backends
    from coachhud.llamacpp.device import VENDOR_CHOICES, recommended_backend

    found = devices.devices if isinstance(devices, DevicesReport) else tuple(devices)
    published = available_backends(system)
    if not found:
        return ("cpu",) if "cpu" in published else tuple(published[:1])
    vendors = {(device.backend or "").casefold() for device in found}
    wanted: list[str] = []
    for vendor, builds in VENDOR_CHOICES.items():
        if vendor not in vendors:
            continue
        for backend in builds:
            if backend not in wanted:
                wanted.append(backend)
    usable = [backend for backend in wanted if backend in published]
    # A recognised vendor whose build this platform does not publish (a Linux NVIDIA box
    # has no CUDA asset in the pinned release) is not an error: the recommended build is.
    return tuple(usable) or (recommended_backend(found, system=system),)


def resolve_backend(
    config: Config,
    *,
    devices: DevicesReport | None = None,
    system: str | None = None,
) -> tuple[str, str]:
    """Return the backend to install or run, and the sentence that explains it.

    This is the one place that answers the question, so ``--llamacpp``, the local model
    page, ``--doctor`` and the server manager cannot drift: ``auto`` means the vendor's own
    build, an explicit value that the selected cards cannot run is replaced by that default
    instead of failing a download halfway, and the reason travels with the answer so the
    user is never left guessing why the app chose something else.
    """
    from coachhud.llamacpp.binary import available_backends
    from coachhud.llamacpp.device import backend_reason, recommended_backend

    report = devices if devices is not None else enumerate_devices()
    allowed = backend_choices(report, system=system)
    default = recommended_backend(report, system=system)
    wanted = str(config.get("llamacpp.backend", "auto") or "auto").strip().lower()
    if wanted in {"", "auto"}:
        return default, f"auto: {backend_reason(report, default)}"
    if wanted in allowed:
        return wanted, f"{wanted} was chosen for these cards"
    if wanted not in available_backends(system):
        return default, (
            f"{wanted} is not published for this platform, so {default} is the build that runs here"
        )
    return default, (
        f"{wanted} cannot run these cards: {' or '.join(allowed)} is what they support, "
        f"so {default} is used"
    )


__all__ = [
    "CPU_HEADROOM_MB",
    "KV_SHARE",
    "NO_GGUF",
    "OFFERED",
    "OVERSIZED",
    "TEXT_ONLY",
    "Candidate",
    "SelectionPolicy",
    "backend_choices",
    "budget_for",
    "judge",
    "resolve_backend",
    "rough_estimate",
    "target",
    "unavailable",
]
