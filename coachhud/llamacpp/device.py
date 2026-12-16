"""Read-only GPU enumeration and the device policy.

Two GPUs are the recommended setup — the game renders on one, the model runs on the
other — one is supported with a stated cost, and zero must still work. Nothing here
touches a game process: the enumeration reads ``/sys/class/drm`` or the text
``nvidia-smi`` prints, and when neither says anything the answer is "device unknown"
rather than a guess. Every source is injectable so the three cases are testable
offline, on a saved sample.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from coachhud.security import spawn

#: ``card0`` is a card; ``card0-DP-1`` and ``card1-HDMI-A-1`` are its connectors.
_CARD = re.compile(r"card(\d+)")

#: What a PCI vendor ID means, which is the only spelling a card cannot localise.
_PCI_VENDORS = {
    "1002": "amd",
    "10de": "nvidia",
    "8086": "intel",
    "106b": "apple",
}

#: The fallback for a device whose ``uevent`` carries no ``PCI_ID``: the DRM driver still
#: names the vendor (``amdgpu`` runs every AMD card, ``i915`` and ``xe`` every Intel one).
_DRIVER_VENDORS = {
    "amdgpu": "amd",
    "radeon": "amd",
    "nvidia": "nvidia",
    "nouveau": "nvidia",
    "i915": "intel",
    "xe": "intel",
    "apple": "apple",
}


class DeviceError(ValueError):
    """A device could not be chosen: the policy and the hardware disagree."""


@dataclass(frozen=True)
class Device:
    """One GPU as the driver advertises it."""

    index: int
    name: str
    total_mb: int
    free_mb: int
    backend: str = ""
    primary_display: bool = False

    @property
    def used_mb(self) -> int:
        return max(0, self.total_mb - self.free_mb)

    def describe(self) -> str:
        mark = ", primary display" if self.primary_display else ""
        backend = f", {self.backend}" if self.backend else ""
        return (
            f"#{self.index} {self.name}: {self.free_mb} of {self.total_mb} MB free{backend}{mark}"
        )


@dataclass(frozen=True)
class DevicesReport:
    """What the enumeration found, and why it found nothing when it did not."""

    devices: tuple[Device, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def known(self) -> bool:
        return bool(self.devices)

    def describe(self) -> str:
        if not self.devices:
            return "; ".join(self.notes) or "no GPU detected"
        return "; ".join(device.describe() for device in self.devices)


@dataclass(frozen=True)
class Coexistence:
    """The preset that makes one GPU workable, as concrete values.

    Sharing the only GPU with the game is allowed, and this is what makes it survivable:
    fewer layers offloaded, a smaller context, an unload after a few idle minutes and a
    child below normal priority so the renderer wins the scheduler. Every value is a
    ceiling, never a raise — an entry that already asks for less keeps its own number —
    so the preset can be applied to whatever the user configured.
    """

    gpu_layers: int = 20
    context: int = 4096
    idle_unload_s: int = 300
    low_priority: bool = True

    def apply(self, entry: Any) -> Any:
        """Return ``entry`` with the preset's ceilings applied.

        The entry is a dataclass of the model manager's, and this module deliberately does
        not import it: ``replace`` keeps the type and only the three values this preset
        owns are touched.
        """
        layers = int(getattr(entry, "gpu_layers", -1))
        context = int(getattr(entry, "context", 0) or 0)
        idle = int(getattr(entry, "idle_unload_s", 0) or 0)
        return replace(
            entry,
            gpu_layers=self.gpu_layers if layers < 0 else min(layers, self.gpu_layers),
            # A context of zero means "the binary's own default", which is the largest
            # thing here: the preset is exactly the moment to stop trusting it.
            context=min(context, self.context) if context > 0 else self.context,
            idle_unload_s=idle if 0 < idle < self.idle_unload_s else self.idle_unload_s,
        )

    def describe(self) -> str:
        """Return the preset as the one line the page and the log both show."""
        unload = f"unload after {self.idle_unload_s} s idle"
        return f"{self.gpu_layers} GPU layers, {self.context} context, {unload}" + (
            ", low process priority" if self.low_priority else ""
        )


#: The one preset the product ships; a value the hardware makes worth changing lives here
#: rather than in a second constant somewhere else.
COEXISTENCE = Coexistence()


@dataclass(frozen=True)
class Choice:
    """The device (or devices) the server is launched on, and the reason."""

    devices: tuple[Device, ...] = ()
    indices: tuple[int, ...] = ()
    tensor_split: tuple[float, ...] = ()
    reason: str = ""
    cpu_only: bool = False
    coexistence: bool = False

    def describe(self) -> str:
        if self.cpu_only:
            return f"CPU only: {self.reason}"
        if not self.indices:
            return f"device unknown: {self.reason}"
        names = ", ".join(device.describe() for device in self.devices)
        return f"{names} ({self.reason})"


def parse_nvidia_smi(text: str) -> tuple[Device, ...]:
    """Parse ``nvidia-smi --query-gpu=... --format=csv,noheader,nounits`` output.

    The shape is ``index, name, total MiB, free MiB`` per line; anything else is
    skipped instead of guessed, so a driver printing a warning cannot become a device.
    """
    devices: list[Device] = []
    for line in text.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 4 or not parts[0].isdigit():
            continue
        try:
            total = int(float(parts[2]))
            free = int(float(parts[3]))
        except ValueError:
            continue
        devices.append(
            Device(
                index=int(parts[0]),
                name=parts[1] or f"GPU {parts[0]}",
                total_mb=total,
                free_mb=free,
                backend="nvidia",
                primary_display=int(parts[0]) == 0,
            )
        )
    return tuple(devices)


def parse_sysfs_drm(root: Path | str = Path("/sys/class/drm")) -> tuple[Device, ...]:
    """Read the DRM cards the kernel exposes; the free VRAM is AMD's ``mem_info_*``.

    ``i915``/``nvidia`` do not publish those files, so a card without them is listed
    with a known name and an unknown size instead of being dropped.
    """
    base = Path(root)
    if not base.is_dir():
        return ()
    devices: list[Device] = []
    for card in sorted(base.glob("card*"), key=lambda path: path.name):
        match = _CARD.fullmatch(card.name)
        if match is None:  # card0-HDMI-A-1 is a connector, card0-DP-1 a port
            continue
        device = card / "device"
        if not device.is_dir():
            continue
        index = int(match.group(1))
        name, backend = _sysfs_identity(device, index)
        total = _read_int(device / "mem_info_vram_total")
        used = _read_int(device / "mem_info_vram_used")
        devices.append(
            Device(
                index=index,
                name=name,
                total_mb=total // (1024 * 1024) if total else 0,
                free_mb=max(0, (total - used) // (1024 * 1024)) if total else 0,
                backend=backend,
                primary_display=index == 0,
            )
        )
    return tuple(devices)


def _sysfs_identity(device: Path, index: int) -> tuple[str, str]:
    """Return the card's display name and the vendor token :data:`VENDOR_CHOICES` uses.

    The vendor comes from the PCI ID first, because that is what the card *is*, and from
    the DRM driver second, for the platform devices that publish no PCI ID. The driver
    name — ``amdgpu``, ``i915``, ``v3d`` — was once returned in this slot and it silently
    broke the backend table: no entry is called ``amdgpu``, so an AMD card matched nothing
    and the choice fell through to a build nobody had chosen. An empty token now means
    "this card has no vendor we can name", and the caller answers honestly for it.
    """
    driver = ""
    vendor_id = ""
    product_id = ""
    uevent = device / "uevent"
    try:
        text = uevent.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key == "DRIVER":
            driver = value.strip()
        elif key == "PCI_ID":
            vendor_id, _, product_id = value.strip().partition(":")
    name = " ".join(part for part in (driver, f"{vendor_id}:{product_id}".strip(":")) if part)
    vendor = _PCI_VENDORS.get(vendor_id.lower()) or _DRIVER_VENDORS.get(driver.lower(), "")
    return (name or f"GPU {index}", vendor)


def _read_int(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def _nvidia_smi_devices() -> DevicesReport:
    """Ask ``nvidia-smi``; it is read-only and never touches a game process."""
    executable = shutil.which("nvidia-smi")
    if not executable:
        return DevicesReport(notes=("nvidia-smi is not installed",))
    try:
        completed = spawn.run(
            [
                executable,
                "--query-gpu=index,name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            timeout=5,
        )
    except spawn.HELPER_ERRORS as exc:  # pragma: no cover - environment
        return DevicesReport(notes=(f"nvidia-smi could not run: {exc}",))
    devices = parse_nvidia_smi(completed.out())
    if not devices:
        return DevicesReport(notes=("nvidia-smi reported no GPU",))
    return DevicesReport(devices=devices)


Source = Callable[[], DevicesReport]


def enumerate_devices(
    source: Source | None = None, *, platform: str | None = None
) -> DevicesReport:
    """Return the detected GPUs; a failure is a note, never an exception."""
    if source is not None:
        return source()
    system = platform or sys.platform
    if system == "win32":
        return _nvidia_smi_devices()
    sysfs = parse_sysfs_drm()
    if sysfs:
        return DevicesReport(devices=sysfs)
    if os.environ.get("COACHHUD_FAKE_DEVICES_OFF") == "1":  # pragma: no cover - escape hatch
        return DevicesReport(notes=("device enumeration disabled by the environment",))
    report = _nvidia_smi_devices()
    if report.known:
        return report
    return DevicesReport(
        notes=(
            "no GPU detected through /sys/class/drm or nvidia-smi; the model will run on the CPU",
        )
    )


def choose_device(
    devices: Sequence[Device] | DevicesReport,
    policy: str = "auto",
    *,
    index: int = -1,
    tensor_split: Sequence[float] = (),
    primary_index: int = 0,
) -> Choice:
    """Apply ``auto``/``manual``/``split`` to what was detected.

    ``auto`` prefers the card with the most free VRAM that is not the primary display
    adapter, and says why. With a single GPU it still works and marks the choice as
    coexistence: inference competes with rendering, which is a cost to state, not a
    reason to refuse.
    """
    found = devices.devices if isinstance(devices, DevicesReport) else tuple(devices)
    mode = (policy or "auto").strip().lower()

    if mode not in {"auto", "manual", "split"}:
        raise DeviceError(f"unknown device policy {policy!r}: use auto, manual or split")

    if not found:
        if mode == "manual" and index >= 0:
            raise DeviceError(f"device {index} was requested but no GPU was detected")
        return Choice(cpu_only=True, reason="no GPU was detected, the server runs on the CPU")

    by_index = {device.index: device for device in found}

    if mode == "manual":
        if index not in by_index:
            known = ", ".join(str(device.index) for device in found)
            raise DeviceError(f"device {index} does not exist (detected: {known})")
        return _single(by_index[index], "chosen manually")

    if mode == "split":
        indices = tuple(int(weight_index) for weight_index in range(len(tensor_split))) or ()
        selected = tuple(by_index[i] for i in indices if i in by_index)
        if len(selected) < 2:
            raise DeviceError(
                "the split policy needs at least two detected devices and one weight each"
            )
        weights = tuple(float(weight) for weight in tensor_split)
        return Choice(
            devices=selected,
            indices=tuple(device.index for device in selected),
            tensor_split=weights,
            reason=f"split across {len(selected)} GPUs with weights "
            + ", ".join(f"{weight:g}" for weight in weights),
        )

    # auto
    others = [device for device in found if device.index != primary_index]
    pool = others or list(found)
    best = max(pool, key=lambda device: (device.free_mb, -device.index))
    if len(found) == 1:
        return _single(
            best,
            "the only GPU: inference shares it with the game, expect fewer frames and "
            "the coexistence preset",
            coexistence=True,
        )
    return _single(best, "the GPU with the most free VRAM that is not the primary display")


def _single(device: Device, reason: str, *, coexistence: bool = False) -> Choice:
    return Choice(
        devices=(device,), indices=(device.index,), reason=reason, coexistence=coexistence
    )


def budget_mb(device: Device | None, headroom_mb: int) -> int:
    """Return the VRAM a model may use once the game's headroom is set aside."""
    if device is None:
        return 0
    return max(0, device.free_mb - max(0, int(headroom_mb)))


def fits(estimate_mb: int, device: Device | None, headroom_mb: int) -> bool:
    """Return True when ``estimate_mb`` fits the free VRAM left for the model."""
    return estimate_mb > 0 and estimate_mb <= budget_mb(device, headroom_mb)


def split_weights(devices: Iterable[Device]) -> tuple[float, ...]:
    """Return a tensor split proportional to the free VRAM of each device."""
    found = list(devices)
    total = sum(max(1, device.free_mb) for device in found) or 1
    return tuple(round(max(1, device.free_mb) / total, 3) for device in found)


def _meminfo_ram_mb(path: Path = Path("/proc/meminfo")) -> int:
    """Read ``MemTotal`` from procfs; a kernel that does not publish it answers ``0``."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        if name.strip() != "MemTotal":
            continue
        value = rest.split()
        if value and value[0].isdigit():
            return int(value[0]) // 1024
    return 0


def _win32_ram_mb() -> int:  # pragma: no cover - only reachable on Windows
    """Ask Win32 how much physical memory the machine has; read-only and unelevated."""
    import ctypes

    class Memory(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("load", ctypes.c_ulong),
            ("total", ctypes.c_ulonglong),
            ("available", ctypes.c_ulonglong),
            ("page_total", ctypes.c_ulonglong),
            ("page_available", ctypes.c_ulonglong),
            ("virtual_total", ctypes.c_ulonglong),
            ("virtual_available", ctypes.c_ulonglong),
            ("extended", ctypes.c_ulonglong),
        ]

    try:
        kernel32 = ctypes.windll.kernel32
    except AttributeError:
        return 0
    status = Memory()
    status.length = ctypes.sizeof(Memory)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0
    return int(status.total // (1024 * 1024))


def total_ram_mb() -> int:
    """Return the installed RAM in MB, or ``0`` when this platform will not say.

    The CPU-only model policy needs one number — how much memory the machine has — and
    "unknown" is an answer: the filter then stops excluding on size instead of inventing a
    figure. Nothing here is elevated and nothing reads another process.
    """
    return _meminfo_ram_mb() or _win32_ram_mb()


#: Which builds each vendor's cards can run, default first. CUDA is NVIDIA's own runtime and
#: the fastest path there; Vulkan is the portable build, and on an NVIDIA card it stays a
#: real choice because a driver release can disagree with CUDA. AMD and Intel have no CUDA
#: at all, so Vulkan is the only build offered on those cards. One table, so the default of
#: a vendor and the choices it offers can never drift apart.
VENDOR_CHOICES = {
    "nvidia": ("cuda", "vulkan"),
    "amd": ("vulkan",),
    "intel": ("vulkan",),
    "apple": ("metal",),
}

#: The build a vendor's cards want when nobody chose one: the first entry above.
VENDOR_BACKENDS = {vendor: builds[0] for vendor, builds in VENDOR_CHOICES.items()}


def recommended_backend(
    devices: Sequence[Device] | DevicesReport, *, system: str | None = None
) -> str:
    """Return the build this machine should download: CUDA for NVIDIA, Vulkan for the rest.

    ``auto`` is not a build: it is this function. The vendor decides, because CUDA cannot
    run an AMD card and a Vulkan build leaves NVIDIA performance on the table; the platform
    decides next, because a build that is not published cannot be downloaded whatever the
    vendor says; and a machine with no GPU at all gets the CPU build, which always works.
    """
    from coachhud.llamacpp.binary import available_backends

    found = devices.devices if isinstance(devices, DevicesReport) else tuple(devices)
    published = available_backends(system)
    for device in found:
        wanted = VENDOR_BACKENDS.get((device.backend or "").casefold(), "")
        if wanted and wanted in published:
            return wanted
    if not found:
        # macOS publishes no CPU build at all: its "no GPU" fallback is Metal, so the
        # answer has to come from the platform, not from the word "cpu".
        return "cpu" if "cpu" in published else (published[-1] if published else "cpu")
    named = any((device.backend or "").casefold() in VENDOR_BACKENDS for device in found)
    if named and "vulkan" in published:
        # The card is one we know, but the build its vendor wants is not published for
        # this platform (an NVIDIA card on aarch64 Linux, an Apple machine before Metal):
        # Vulkan is then the only GPU build that could run.
        return "vulkan"
    # A card nobody could name — a platform GPU with no vendor driver, a DRM node the
    # kernel reports without its PCI ID — is not a licence to guess a GPU build. The CPU
    # build runs everywhere, so that is the honest answer.
    return "cpu" if "cpu" in published else (published[-1] if published else "cpu")


def backend_reason(devices: Sequence[Device] | DevicesReport, backend: str) -> str:
    """Return the sentence that explains a backend choice, for ``--llamacpp`` and the UI."""
    found = devices.devices if isinstance(devices, DevicesReport) else tuple(devices)
    if not found:
        return "no GPU was detected, so the CPU build is the one that runs"
    vendors = sorted({(device.backend or "").casefold() for device in found} - {""})
    if not vendors:
        return (
            f"no card here names a vendor with a build for this platform, so {backend} is "
            "the build that runs"
        )
    return f"{backend} is the build these cards want ({', '.join(vendors)})"


__all__ = [
    "VENDOR_BACKENDS",
    "VENDOR_CHOICES",
    "Choice",
    "Device",
    "DeviceError",
    "DevicesReport",
    "backend_reason",
    "budget_mb",
    "choose_device",
    "enumerate_devices",
    "fits",
    "parse_nvidia_smi",
    "parse_sysfs_drm",
    "recommended_backend",
    "split_weights",
    "total_ram_mb",
]
