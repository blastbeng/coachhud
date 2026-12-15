"""The model selection policy: vision models that fit this machine, and why the rest are not.

These are pure arithmetic over plans a repository listing can produce, so the whole gate
runs offline: no HuggingFace, no GPU, no file downloaded.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from coachhud.llamacpp import HfFile, RepoPlan
from coachhud.llamacpp.device import Device, DevicesReport, _meminfo_ram_mb, total_ram_mb
from coachhud.llamacpp.policy import (
    CPU_HEADROOM_MB,
    KV_SHARE,
    NO_GGUF,
    OFFERED,
    OVERSIZED,
    TEXT_ONLY,
    Candidate,
    SelectionPolicy,
    budget_for,
    judge,
    rough_estimate,
)

MiB = 1024 * 1024


def plan(
    *, weights_mb: int = 4096, projector_mb: int = 600, repo: str = "vendor/model-GGUF"
) -> RepoPlan:
    """Return a planned repository of the size a Q4_K_M quant of that model really has."""
    projector = HfFile(path="mmproj-f16.gguf", size=projector_mb * MiB) if projector_mb else None
    return RepoPlan(
        repo=repo,
        shards=(HfFile(path="model-Q4_K_M.gguf", size=weights_mb * MiB),),
        projector=projector,
    )


def gpu(free_mb: int = 12000, total_mb: int = 12288) -> Device:
    return Device(index=1, name="GPU 1", total_mb=total_mb, free_mb=free_mb, backend="nvidia")


def test_the_rough_estimate_adds_weights_projector_a_kv_share_and_buffers() -> None:
    cost = rough_estimate(plan(), context=8192)
    assert cost.weights_mb == 4096
    assert cost.projector_mb == 600
    assert cost.kv_mb == pytest.approx(4096 * KV_SHARE)
    assert cost.total_mb == pytest.approx(4096 + 600 + 4096 * KV_SHARE + cost.buffers_mb)


def test_a_shorter_context_costs_less_and_a_longer_one_costs_more() -> None:
    short = rough_estimate(plan(), context=4096)
    usual = rough_estimate(plan(), context=8192)
    long = rough_estimate(plan(), context=32768)
    assert short.total_mb < usual.total_mb < long.total_mb


def test_a_vision_model_that_fits_the_free_vram_is_offered() -> None:
    candidate = judge(plan(), devices=(gpu(),), headroom_mb=2048)
    assert candidate.verdict == OFFERED
    assert candidate.offered is True
    assert candidate.vision is True
    assert candidate.cpu_only is False
    assert candidate.budget_mb == pytest.approx(12000 - 2048)
    assert candidate.detail == ""  # an offered model needs no excuse


def test_a_model_with_no_projector_is_text_only_and_says_why() -> None:
    candidate = judge(plan(projector_mb=0), devices=(gpu(),), headroom_mb=2048)
    assert candidate.verdict == TEXT_ONLY
    assert candidate.vision is False
    assert "mmproj" in candidate.detail


def test_a_model_larger_than_the_budget_is_marked_with_both_numbers() -> None:
    candidate = judge(plan(weights_mb=12000), devices=(gpu(free_mb=8188),), headroom_mb=2048)
    assert candidate.verdict == OVERSIZED
    assert "needed" in candidate.detail
    assert "VRAM" in candidate.detail


def test_the_headroom_is_what_makes_a_borderline_model_not_fit() -> None:
    """The same repository goes either way on the same GPU, decided by the headroom alone."""
    generous = judge(plan(weights_mb=4000), devices=(gpu(free_mb=8000),), headroom_mb=512)
    strict = judge(plan(weights_mb=4000), devices=(gpu(free_mb=8000),), headroom_mb=4096)
    assert generous.verdict == OFFERED
    assert strict.verdict == OVERSIZED


def test_two_gpus_pool_their_free_vram() -> None:
    budget, cpu_only = budget_for((gpu(free_mb=6000), gpu(free_mb=6000)), headroom_mb=2048)
    assert budget == pytest.approx(9952)
    assert cpu_only is False


def test_a_cpu_only_machine_judges_against_the_ram_not_against_nothing() -> None:
    candidate = judge(plan(), devices=(), headroom_mb=2048, ram_mb=32768)
    assert candidate.cpu_only is True
    assert candidate.budget_mb == pytest.approx(32768 - CPU_HEADROOM_MB)
    assert candidate.verdict == OFFERED


def test_a_model_too_big_for_the_ram_is_excluded_on_a_cpu_only_machine() -> None:
    candidate = judge(plan(weights_mb=30000), devices=(), ram_mb=16384)
    assert candidate.verdict == OVERSIZED
    assert "RAM" in candidate.detail


def test_an_unknown_ram_budget_does_not_exclude_everything() -> None:
    candidate = judge(plan(), devices=(), ram_mb=0)
    assert candidate.budget_known is False
    assert candidate.verdict == OFFERED


def test_a_repository_without_gguf_is_never_offered() -> None:
    candidate = judge(RepoPlan(repo="vendor/safetensors-only"), devices=(gpu(),))
    assert candidate.verdict == NO_GGUF
    assert SelectionPolicy(show_oversized=True, show_text_only=True).keeps(candidate) is False


def test_the_two_escape_hatches_are_off_by_default() -> None:
    policy = SelectionPolicy()
    assert policy.show_oversized is False
    assert policy.show_text_only is False


def test_the_policy_hides_and_reveals_each_kind_of_candidate() -> None:
    offered = judge(plan(), devices=(gpu(),), headroom_mb=2048)
    text = judge(plan(projector_mb=0), devices=(gpu(),), headroom_mb=2048)
    oversized = judge(plan(weights_mb=20000), devices=(gpu(),), headroom_mb=2048)
    rows = (offered, text, oversized)
    assert SelectionPolicy().apply(rows)[0] == (offered,)
    assert SelectionPolicy(show_text_only=True).apply(rows)[0] == (offered, text)
    assert SelectionPolicy(show_oversized=True).apply(rows)[0] == (offered, oversized)
    everything = SelectionPolicy(show_oversized=True, show_text_only=True)
    kept, hidden = everything.apply(rows)
    assert kept == rows and hidden == ()


def test_a_candidate_describes_itself_without_a_translation() -> None:
    candidate = judge(plan(), devices=(gpu(),), headroom_mb=2048)
    assert candidate.repo in candidate.describe()
    assert "offered" in candidate.describe()


def test_the_ram_parser_reads_memtotal_and_answers_zero_when_it_is_missing(
    tmp_path: Path,
) -> None:
    page = tmp_path / "meminfo"
    page.write_text("MemTotal:       32505856 kB\nMemFree:  1000 kB\n", encoding="utf-8")
    assert _meminfo_ram_mb(page) == 31744
    assert _meminfo_ram_mb(tmp_path / "absent") == 0


def test_the_installed_ram_is_a_number_or_an_honest_zero() -> None:
    ram = total_ram_mb()
    assert ram >= 0


def test_a_candidate_keeps_the_plan_it_was_judged_from() -> None:
    planned = plan(repo="ornith-ai/Ornith-1.5-9B-GGUF")
    candidate: Candidate = judge(planned, devices=(gpu(),), headroom_mb=2048)
    assert candidate.plan is planned
    assert candidate.repo == "ornith-ai/Ornith-1.5-9B-GGUF"


def test_a_repository_the_manager_refuses_gets_an_honest_no_gguf_verdict() -> None:
    from coachhud.llamacpp.policy import unavailable

    candidate = unavailable("vendor/safetensors-only", "the repository has no GGUF")

    assert candidate.verdict == NO_GGUF
    assert candidate.repo == "vendor/safetensors-only"
    assert candidate.detail == "the repository has no GGUF"
    assert not candidate.vision
    assert not SelectionPolicy().keeps(candidate)


def test_the_target_resolves_the_device_the_server_would_launch_on() -> None:
    from coachhud.config.model import Config
    from coachhud.llamacpp.device import DevicesReport
    from coachhud.llamacpp.policy import target

    report = DevicesReport(devices=(gpu(),))
    config = Config(data={"llamacpp": {"device_policy": "auto", "vram_headroom_mb": 2048}})

    devices, headroom, ram = target(config, devices=report, ram_mb=32768)

    assert devices == (gpu(),)
    assert headroom == 2048
    assert ram == 32768


def test_the_target_falls_back_to_the_ram_when_no_device_is_visible() -> None:
    from coachhud.config.model import Config
    from coachhud.llamacpp.device import DevicesReport
    from coachhud.llamacpp.policy import target

    config = Config(data={"llamacpp": {"device_policy": "auto"}})

    devices, headroom, ram = target(config, devices=DevicesReport(devices=()), ram_mb=8192)

    assert devices == ()
    assert headroom == 2048  # the default, because the config says nothing
    assert ram == 8192


# ------------------------------------------------- the build, chosen from the cards
def card(vendor: str, index: int = 0, name: str = "Test Card") -> Device:
    """Return a device as the enumeration reports one, tagged with its vendor."""
    return Device(index=index, name=name, total_mb=12288, free_mb=11000, backend=vendor)


def test_an_nvidia_machine_offers_cuda_as_the_default_and_vulkan_as_the_alternative() -> None:
    """The user asked for exactly this: CUDA by default on NVIDIA, Vulkan still pickable."""
    from coachhud.llamacpp.policy import backend_choices

    assert backend_choices(DevicesReport(devices=(card("nvidia"),)), system="win32") == (
        "cuda",
        "vulkan",
    )


def test_an_amd_machine_offers_vulkan_and_nothing_else() -> None:
    """CUDA cannot run an AMD card, so offering it would be a download that fails."""
    from coachhud.llamacpp.policy import backend_choices

    choices = backend_choices(
        DevicesReport(devices=(card("amd", name="RX 7800 XT"),)), system="win32"
    )
    assert choices == ("vulkan",)
    assert "cuda" not in choices


def test_a_mixed_machine_puts_the_nvidia_build_first() -> None:
    from coachhud.llamacpp.policy import backend_choices

    report = DevicesReport(devices=(card("amd", index=1), card("nvidia", index=0)))
    assert backend_choices(report, system="win32") == ("cuda", "vulkan")


def test_a_machine_with_no_gpu_offers_the_cpu_build() -> None:
    from coachhud.llamacpp.policy import backend_choices

    assert backend_choices(DevicesReport(), system="win32") == ("cpu",)
    assert backend_choices(DevicesReport(), system="darwin") == ("metal",)


def test_a_build_the_platform_does_not_publish_is_not_offered() -> None:
    """macOS has no Vulkan asset: the picker must not name a build nobody can download."""
    from coachhud.llamacpp.policy import backend_choices

    report = DevicesReport(devices=(card("nvidia"),))
    assert backend_choices(report, system="darwin") == ("metal",)


def test_auto_resolves_to_the_vendor_default_and_says_so() -> None:
    from coachhud.config.model import Config
    from coachhud.llamacpp.policy import resolve_backend

    config = Config(data={"llamacpp": {"backend": "auto"}})
    backend, reason = resolve_backend(
        config, devices=DevicesReport(devices=(card("nvidia"),)), system="win32"
    )

    assert backend == "cuda"
    assert "cuda" in reason and "auto" in reason


def test_vulkan_chosen_by_hand_on_an_nvidia_card_is_used() -> None:
    from coachhud.config.model import Config
    from coachhud.llamacpp.policy import resolve_backend

    config = Config(data={"llamacpp": {"backend": "vulkan"}})
    backend, reason = resolve_backend(
        config, devices=DevicesReport(devices=(card("nvidia"),)), system="win32"
    )

    assert backend == "vulkan"
    assert "chosen" in reason


def test_cuda_set_by_hand_on_an_amd_card_falls_back_with_a_reason() -> None:
    """A configuration that cannot run must not fail a 391 MB download halfway."""
    from coachhud.config.model import Config
    from coachhud.llamacpp.policy import resolve_backend

    config = Config(data={"llamacpp": {"backend": "cuda"}})
    backend, reason = resolve_backend(
        config, devices=DevicesReport(devices=(card("amd"),)), system="win32"
    )

    assert backend == "vulkan"
    assert "cannot run" in reason and "vulkan" in reason


def test_a_backend_the_platform_never_publishes_says_that_instead() -> None:
    """On a platform with no CUDA asset the reason is the platform, not the cards."""
    from coachhud.config.model import Config
    from coachhud.llamacpp.policy import resolve_backend

    config = Config(data={"llamacpp": {"backend": "rocm"}})
    backend, reason = resolve_backend(
        config, devices=DevicesReport(devices=(card("amd"),)), system="win32"
    )

    assert backend == "vulkan"
    assert "not published" in reason


def test_the_package_facade_is_the_one_import_surface() -> None:
    """A caller must not have to know that the rule lives in two modules."""
    import coachhud.llamacpp as local

    for name in (
        "VENDOR_BACKENDS",
        "VENDOR_CHOICES",
        "backend_choices",
        "backend_reason",
        "recommended_backend",
        "resolve_backend",
    ):
        assert name in local.__all__, name
        assert hasattr(local, name), name
