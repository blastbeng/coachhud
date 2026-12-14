"""What llama.cpp publishes: which asset a machine takes, and the digest that proves it.

The saved answer in ``fixtures/llamacpp_release.json`` is the shape the release API
returns, trimmed. Everything here runs offline: the chooser is the decision, and the
download is a separate, tested seam.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from coachhud.llamacpp.releases import (
    ReleaseError,
    choice_for,
    list_assets,
    parse_release,
)

FIXTURE = Path(__file__).parent / "fixtures" / "llamacpp_release.json"


def payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def assets():
    return parse_release(payload())


def test_only_server_archives_with_a_published_digest_are_listed() -> None:
    names = [asset.name for asset in assets()]
    assert "llama-b13269-bin-win-cpu-x64.zip" in names
    # The UI archive, the xcframework, the CUDA runtime bundle and the nightly marker
    # are not the server, and a file without a digest is never installed silently.
    assert not any("ui.tar.gz" in name for name in names)
    assert not any("xcframework" in name for name in names)
    assert not any("cudart" in name for name in names)
    assert not any(name.startswith("nightly") for name in names)
    assert all(len(asset.sha256) == 64 for asset in assets())


def test_windows_auto_takes_vulkan_and_its_digest() -> None:
    asset = choice_for(assets(), platform="windows", backend="auto", machine="AMD64")
    assert asset.name == "llama-b13269-bin-win-vulkan-x64.zip"
    assert asset.sha256.startswith("b")
    assert asset.megabytes > 20


def test_linux_auto_prefers_vulkan_then_falls_back_to_cpu() -> None:
    chosen = choice_for(assets(), platform="linux", backend="auto", machine="x86_64")
    assert chosen.name == "llama-b13269-bin-ubuntu-vulkan-x64.tar.gz"
    cpu = choice_for(assets(), platform="linux", backend="cpu", machine="x86_64")
    assert cpu.name == "llama-b13269-bin-ubuntu-x64.tar.gz"


def test_an_unknown_backend_is_the_cpu_build_never_an_error() -> None:
    asset = choice_for(assets(), platform="windows", backend="tpu", machine="x64")
    assert asset.name.endswith("bin-win-cpu-x64.zip")


def test_a_machine_without_x64_asks_for_the_external_mode() -> None:
    with pytest.raises(ReleaseError, match="external"):
        choice_for(assets(), platform="linux", backend="auto", machine="riscv64")


def test_a_release_without_that_platform_says_so() -> None:
    only_linux = tuple(asset for asset in assets() if "ubuntu" in asset.name)
    with pytest.raises(ReleaseError, match="windows"):
        choice_for(only_linux, platform="windows", backend="auto", machine="x64")


def test_list_assets_reads_the_answer_and_the_tag_is_the_only_variable() -> None:
    seen: list[str] = []

    def fetch(url: str) -> dict:
        seen.append(url)
        return payload()

    found = list_assets("b13269", fetch=fetch)
    assert found and seen == [
        "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/b13269"
    ]


def test_the_cuda_build_is_picked_when_it_is_asked_for() -> None:
    asset = choice_for(assets(), platform="windows", backend="cuda", machine="x64")
    assert "cuda-13.5" in asset.name
