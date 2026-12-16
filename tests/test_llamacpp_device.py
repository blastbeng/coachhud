"""Device enumeration and the auto/manual/split policy, on saved samples.

The three cases the brief names — no device, one device, two devices — are fixtures
here, so the policy is proved without a GPU: the CI runner has none.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from coachhud.llamacpp.device import (
    Choice,
    Device,
    DeviceError,
    DevicesReport,
    budget_mb,
    choose_device,
    enumerate_devices,
    fits,
    parse_nvidia_smi,
    parse_sysfs_drm,
    split_weights,
)

NVIDIA_TWO = """0, NVIDIA GeForce RTX 4090, 24564, 23456
1, NVIDIA GeForce RTX 3060, 12288, 11000
"""

NVIDIA_ONE = "0, NVIDIA GeForce RTX 3060, 12288, 9000\n"

NVIDIA_WARNING = """Unable to determine the device handle for GPU0000:01:00.0: Unknown Error
0, NVIDIA GeForce RTX 3060, 12288, 9000
"""


def test_nvidia_smi_output_becomes_devices() -> None:
    devices = parse_nvidia_smi(NVIDIA_TWO)
    assert [device.index for device in devices] == [0, 1]
    assert devices[0].total_mb == 24564
    assert devices[0].free_mb == 23456
    assert devices[0].primary_display is True
    assert devices[1].primary_display is False


def test_a_warning_line_is_not_a_device() -> None:
    devices = parse_nvidia_smi(NVIDIA_WARNING)
    assert len(devices) == 1
    assert devices[0].index == 0


#: The PCI IDs the drivers really report, so a fixture cannot claim an AMD card on an
#: Intel driver — the mismatch that let the vendor table look like it worked.
PCI_IDS = {"amdgpu": "1002:73BF", "i915": "8086:56A0", "nvidia": "10DE:2504"}


def _write_card(
    root: Path,
    name: str,
    *,
    total: int | None,
    used: int = 0,
    driver: str = "amdgpu",
    pci_id: str | None = None,
):
    device = root / name / "device"
    device.mkdir(parents=True)
    if total is not None:
        (device / "mem_info_vram_total").write_text(str(total), encoding="utf-8")
        (device / "mem_info_vram_used").write_text(str(used), encoding="utf-8")
    uevent = f"DRIVER={driver}\n"
    vendor_pci = PCI_IDS.get(driver) if pci_id is None else pci_id
    if vendor_pci != "":
        uevent += f"PCI_ID={vendor_pci}\n"
    (device / "uevent").write_text(uevent, encoding="utf-8")


def test_sysfs_reads_the_free_vram_and_skips_connectors(tmp_path: Path) -> None:
    root = tmp_path / "drm"
    _write_card(root, "card0", total=16 * 1024**3, used=4 * 1024**3)
    _write_card(root, "card1", total=None, driver="i915")
    (root / "card0-DP-1" / "device").mkdir(parents=True)
    (root / "card1-HDMI-A-1" / "device").mkdir(parents=True)

    devices = parse_sysfs_drm(root)
    assert [device.index for device in devices] == [0, 1]
    assert devices[0].total_mb == 16 * 1024
    assert devices[0].free_mb == 12 * 1024
    # The vendor token, not the driver: "amdgpu" is not a key of the backend table.
    assert devices[0].backend == "amd"
    # i915 does not publish mem_info_vram_*: the card is listed, its size is unknown.
    assert devices[1].total_mb == 0 and devices[1].backend == "intel"


def test_a_missing_directory_is_an_empty_report() -> None:
    assert parse_sysfs_drm(Path("/definitely/not/here")) == ()


def test_no_device_still_works_on_the_cpu() -> None:
    choice = choose_device(DevicesReport(notes=("no GPU detected",)))
    assert choice.cpu_only is True
    assert choice.indices == ()
    assert "CPU" in choice.describe()


def test_auto_prefers_the_free_gpu_with_the_most_vram() -> None:
    devices = parse_nvidia_smi(NVIDIA_TWO)
    choice = choose_device(devices, "auto")
    # card 1 is not the primary display; it is chosen even though card 0 has more VRAM.
    assert choice.indices == (1,)
    assert choice.coexistence is False
    assert "not the primary display" in choice.reason


def test_a_single_gpu_is_allowed_and_says_what_it_costs() -> None:
    choice = choose_device(parse_nvidia_smi(NVIDIA_ONE), "auto")
    assert choice.indices == (0,)
    assert choice.coexistence is True
    assert "coexistence" in choice.reason


def test_manual_picks_the_index_it_was_given() -> None:
    choice = choose_device(parse_nvidia_smi(NVIDIA_TWO), "manual", index=0)
    assert choice.indices == (0,)
    assert "manually" in choice.reason


def test_manual_with_a_missing_index_names_what_exists() -> None:
    with pytest.raises(DeviceError) as error:
        choose_device(parse_nvidia_smi(NVIDIA_TWO), "manual", index=7)
    assert "does not exist" in str(error.value)
    assert "0, 1" in str(error.value)


def test_split_needs_two_devices_and_weights() -> None:
    devices = parse_nvidia_smi(NVIDIA_TWO)
    choice = choose_device(devices, "split", tensor_split=[0.7, 0.3])
    assert choice.indices == (0, 1)
    assert choice.tensor_split == (0.7, 0.3)
    with pytest.raises(DeviceError):
        choose_device(parse_nvidia_smi(NVIDIA_ONE), "split", tensor_split=[1.0])


def test_an_unknown_policy_is_refused() -> None:
    with pytest.raises(DeviceError):
        choose_device(parse_nvidia_smi(NVIDIA_TWO), "whatever")


def test_the_headroom_is_subtracted_from_free_vram() -> None:
    device = Device(index=0, name="gpu", total_mb=24576, free_mb=20000)
    assert budget_mb(device, 2048) == 17952
    assert fits(17000, device, 2048) is True
    assert fits(18500, device, 2048) is False
    assert budget_mb(device, 99999) == 0
    assert budget_mb(None, 2048) == 0


def test_the_split_weights_follow_the_free_vram() -> None:
    weights = split_weights(parse_nvidia_smi(NVIDIA_TWO))
    assert sum(weights) == pytest.approx(1.0, abs=0.01)
    assert weights[0] > weights[1]


def test_enumeration_takes_an_injected_source() -> None:
    report = DevicesReport(devices=parse_nvidia_smi(NVIDIA_TWO))
    assert enumerate_devices(lambda: report) is report


def test_a_choice_with_one_device_has_no_split_flag() -> None:
    choice: Choice = choose_device(parse_nvidia_smi(NVIDIA_ONE))
    assert choice.indices == (0,)
    assert choice.tensor_split == ()


# --------------------------------------------------------- the build, per vendor
def test_each_vendor_names_its_own_build_first() -> None:
    """CUDA for NVIDIA, Vulkan for AMD and Intel: one table, so they cannot drift."""
    from coachhud.llamacpp.device import VENDOR_CHOICES, recommended_backend

    assert VENDOR_CHOICES["nvidia"][0] == "cuda"
    assert VENDOR_CHOICES["amd"] == ("vulkan",)
    assert VENDOR_CHOICES["intel"] == ("vulkan",)
    nvidia = (Device(index=0, name="RTX 3060", total_mb=12288, free_mb=11000, backend="nvidia"),)
    amd = (Device(index=0, name="RX 7800 XT", total_mb=16368, free_mb=15000, backend="amd"),)
    assert recommended_backend(nvidia, system="win32") == "cuda"
    assert recommended_backend(amd, system="win32") == "vulkan"


def test_a_machine_with_no_gpu_gets_the_build_that_runs_there() -> None:
    from coachhud.llamacpp.device import recommended_backend

    assert recommended_backend((), system="win32") == "cpu"
    # macOS publishes no CPU build: its fallback is Metal, and the answer says so.
    assert recommended_backend((), system="darwin") == "metal"


def test_a_build_the_platform_does_not_publish_falls_through() -> None:
    from coachhud.llamacpp.device import recommended_backend

    nvidia = (Device(index=0, name="RTX 3060", total_mb=12288, free_mb=11000, backend="nvidia"),)
    assert recommended_backend(nvidia, system="darwin") == "metal"


def test_the_vendor_comes_from_the_pci_id_before_the_driver(tmp_path: Path) -> None:
    """A card is what its PCI ID says: the driver is the software loaded on top of it."""
    root = tmp_path / "drm"
    _write_card(root, "card0", total=12 * 1024**3, driver="nouveau", pci_id="10DE:2504")
    _write_card(root, "card1", total=None, driver="amdgpu", pci_id="8086:56A0")

    devices = parse_sysfs_drm(root)
    assert [device.backend for device in devices] == ["nvidia", "intel"]


def test_a_platform_gpu_with_no_pci_id_falls_back_to_its_driver(tmp_path: Path) -> None:
    """``v3d``/``vc4`` are platform devices: no ``PCI_ID``, but the driver still names them."""
    root = tmp_path / "drm"
    _write_card(root, "card0", total=None, driver="v3d", pci_id="")

    devices = parse_sysfs_drm(root)
    assert devices[0].backend == ""


def test_an_unnamed_accelerator_gets_the_cpu_build_not_a_guess() -> None:
    """A Raspberry Pi's v3d is a GPU with no Vulkan driver: vulkan would be a wrong answer."""
    from coachhud.llamacpp.device import recommended_backend

    unknown = (Device(index=0, name="v3d", total_mb=0, free_mb=0, backend=""),)
    assert recommended_backend(unknown, system="linux") == "cpu"
    # A card whose vendor *is* known keeps its own build, so the fallback above cannot
    # swallow a real GPU.
    nvidia = (Device(index=0, name="RTX 3060", total_mb=12288, free_mb=11000, backend="nvidia"),)
    assert recommended_backend(nvidia, system="linux") == "cuda"


def test_the_coexistence_preset_is_a_set_of_numbers_not_a_sentence() -> None:
    """The brief asks for a preset; a warning line is not one."""
    from coachhud.llamacpp.device import COEXISTENCE

    assert COEXISTENCE.gpu_layers > 0
    assert 0 < COEXISTENCE.context <= 4096
    assert COEXISTENCE.idle_unload_s > 0
    assert COEXISTENCE.low_priority is True
    wording = COEXISTENCE.describe()
    assert f"{COEXISTENCE.gpu_layers} GPU layers" in wording
    assert "low process priority" in wording


def test_the_preset_caps_an_entry_and_keeps_a_value_the_user_lowered() -> None:
    from coachhud.llamacpp.device import COEXISTENCE
    from coachhud.llamacpp.models import ModelEntry

    greedy = COEXISTENCE.apply(ModelEntry(id="m", context=8192, gpu_layers=-1, idle_unload_s=0))
    assert greedy.context == COEXISTENCE.context
    assert greedy.gpu_layers == COEXISTENCE.gpu_layers
    assert greedy.idle_unload_s == COEXISTENCE.idle_unload_s

    modest = COEXISTENCE.apply(ModelEntry(id="m", context=2048, gpu_layers=8, idle_unload_s=60))
    assert (modest.context, modest.gpu_layers, modest.idle_unload_s) == (2048, 8, 60)


def test_a_context_of_zero_means_the_binary_default_and_is_capped() -> None:
    # ``0`` is "whatever llama-server decides", which is the most expensive answer there
    # is: the preset replaces it instead of trusting it.
    from coachhud.llamacpp.device import COEXISTENCE
    from coachhud.llamacpp.models import ModelEntry

    assert COEXISTENCE.apply(ModelEntry(id="m", context=0)).context == COEXISTENCE.context


def test_the_preset_never_shortens_a_name_the_entry_asked_for_itself() -> None:
    from coachhud.llamacpp.device import COEXISTENCE
    from coachhud.llamacpp.models import ModelEntry

    entry = ModelEntry(id="mine")
    assert COEXISTENCE.apply(entry).id == "mine"


# ------------------------------------------- Windows: DXGI next to nvidia-smi
DXGI_NVIDIA_AND_AMD = (
    {
        "name": "NVIDIA GeForce RTX 4070",
        "vendor_id": 0x10DE,
        "device_id": 0x2786,
        "total_mb": 12282,
        "luid": "00000000:0000abcd",
    },
    {
        "name": "AMD Radeon(TM) Graphics",
        "vendor_id": 0x1002,
        "device_id": 0x164E,
        "total_mb": 512,
        "luid": "00000000:0000ef01",
    },
)


def test_a_dxgi_row_becomes_an_adapter_whose_vendor_is_its_pci_id() -> None:
    from coachhud.llamacpp.device import parse_dxgi

    adapters = parse_dxgi(DXGI_NVIDIA_AND_AMD)
    assert [adapter.vendor for adapter in adapters] == ["nvidia", "amd"]
    assert adapters[0].name == "NVIDIA GeForce RTX 4070"
    assert (adapters[0].total_mb, adapters[0].luid) == (12282, "00000000:0000abcd")


def test_a_dxgi_row_with_no_name_and_no_vendor_is_dropped_not_named_gpu() -> None:
    from coachhud.llamacpp.device import parse_dxgi

    adapters = parse_dxgi(
        [
            {"name": "   ", "vendor_id": 0},
            {"name": "", "vendor_id": 0x8086, "total_mb": 128},
        ]
    )
    assert [adapter.vendor for adapter in adapters] == ["intel"]
    assert adapters[0].name == "GPU 8086:0000"


def test_the_nvidia_card_takes_its_free_vram_from_nvidia_smi() -> None:
    from coachhud.llamacpp.device import merge_windows_devices, parse_dxgi

    report = merge_windows_devices(
        parse_dxgi(DXGI_NVIDIA_AND_AMD), "0, NVIDIA GeForce RTX 4070, 12282, 11900\n"
    )
    nvidia = report.devices[0]
    assert (nvidia.free_mb, nvidia.free_known, nvidia.usable_mb) == (11900, True, 11900)


def test_a_card_whose_free_vram_nobody_knows_is_shown_with_its_capacity_and_says_so() -> None:
    from coachhud.llamacpp.device import merge_windows_devices, parse_dxgi

    report = merge_windows_devices(
        parse_dxgi(DXGI_NVIDIA_AND_AMD), "0, NVIDIA GeForce RTX 4070, 12282, 11900\n"
    )
    amd = report.devices[1]
    assert amd.free_known is False
    assert amd.usable_mb == amd.total_mb
    assert "free VRAM unknown" in amd.describe()
    assert "free VRAM unknown for AMD Radeon(TM) Graphics" in report.describe()


def test_an_unknown_free_figure_is_not_read_as_a_full_card() -> None:
    """The bug this guards: a missing free figure became ``0`` and excluded every model."""
    radeon = Device(
        index=0,
        name="Radeon RX 7800 XT",
        total_mb=16384,
        free_mb=0,
        backend="amd",
        free_known=False,
    )
    assert radeon.used_mb == 0
    assert budget_mb(radeon, 2048) == 16384 - 2048
    assert fits(12000, radeon, 2048) is True


def test_auto_ranks_by_the_number_it_can_use_not_by_a_missing_zero() -> None:
    devices = (
        Device(
            index=0, name="iGPU", total_mb=512, free_mb=256, backend="intel", primary_display=True
        ),
        Device(index=1, name="RTX 3060", total_mb=12288, free_mb=9000, backend="nvidia"),
        Device(
            index=2, name="RX 7800 XT", total_mb=16384, free_mb=0, backend="amd", free_known=False
        ),
    )
    assert choose_device(devices, "auto").indices == (2,)
    weights = split_weights(devices)
    assert weights[2] > weights[1]


def test_a_mixed_windows_machine_recommends_cuda_and_lists_both_cards() -> None:
    from coachhud.llamacpp.device import merge_windows_devices, parse_dxgi, recommended_backend

    report = merge_windows_devices(
        parse_dxgi(DXGI_NVIDIA_AND_AMD), "0, NVIDIA GeForce RTX 4070, 12282, 11900\n"
    )
    assert len(report.devices) == 2
    assert recommended_backend(report, system="win32") == "cuda"


def test_an_amd_only_windows_machine_recommends_vulkan() -> None:
    from coachhud.llamacpp.device import merge_windows_devices, parse_dxgi, recommended_backend

    adapters = parse_dxgi([{"name": "Radeon RX 7800 XT", "vendor_id": 0x1002, "total_mb": 16384}])
    assert recommended_backend(merge_windows_devices(adapters), system="win32") == "vulkan"


def test_windows_without_dxgi_still_reads_nvidia_smi_and_says_which_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from coachhud.llamacpp import device as device_module

    monkeypatch.setattr(device_module, "read_dxgi_adapters", lambda: ())
    monkeypatch.setattr(
        device_module,
        "_nvidia_smi_devices",
        lambda: DevicesReport(devices=parse_nvidia_smi(NVIDIA_ONE)),
    )
    report = device_module.enumerate_devices(platform="win32")
    assert [device.name for device in report.devices] == ["NVIDIA GeForce RTX 3060"]
    assert any("nvidia-smi" in note for note in report.notes)


def test_a_windows_machine_with_no_source_at_all_still_works_on_the_cpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from coachhud.llamacpp import device as device_module

    monkeypatch.setattr(device_module, "read_dxgi_adapters", lambda: ())
    monkeypatch.setattr(
        device_module,
        "_nvidia_smi_devices",
        lambda: DevicesReport(notes=("nvidia-smi is not installed",)),
    )
    report = device_module.enumerate_devices(platform="win32")
    assert report.devices == ()
    assert "CPU" in report.describe()


def test_dxgi_saying_nothing_is_a_note_not_a_crash() -> None:
    from coachhud.llamacpp.device import merge_windows_devices

    report = merge_windows_devices(())
    assert report.devices == ()
    assert "DXGI reported no display adapter" in report.describe()


def test_a_vtable_is_read_by_index_and_never_scanned() -> None:
    """A COM vtable has no terminator, so it is read by index and never materialised.

    The previous reader iterated a ``POINTER``: ctypes stops that iteration only at a NULL
    slot, a real vtable has none, and the walk ran past the table into unmapped memory and
    killed the process with an access violation no ``except`` can catch. Four non-NULL slots
    and no sentinel is exactly that shape, read here one index at a time.
    """
    import ctypes

    from coachhud.llamacpp.device import vtable_slot

    table = (ctypes.c_void_p * 4)(0x1000, 0x2000, 0x3000, 0x4000)
    base = ctypes.cast(table, ctypes.c_void_p)
    assert [vtable_slot(base, index) for index in range(4)] == [0x1000, 0x2000, 0x3000, 0x4000]


def test_a_vtable_slot_that_is_null_is_reported_as_absent() -> None:
    import ctypes

    from coachhud.llamacpp.device import vtable_slot

    table = (ctypes.c_void_p * 2)(0x1000, None)
    base = ctypes.cast(table, ctypes.c_void_p)
    assert vtable_slot(base, 1) == 0


def test_a_negative_slot_index_is_refused() -> None:
    from coachhud.llamacpp.device import vtable_slot

    with pytest.raises(ValueError):
        vtable_slot(0, -1)


def test_the_windows_reader_holds_no_scanning_vtable_read() -> None:
    """The regression guard: no unbounded read may come back into the DXGI reader."""
    import inspect

    from coachhud.llamacpp import device as device_module

    source = inspect.getsource(device_module.read_dxgi_adapters)
    assert "POINTER(ctypes.POINTER(" not in source
    assert "vtable_slot(" in source
