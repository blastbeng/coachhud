"""The binary manager: pinned builds, verified installs, the atomic switch, rollback.

Nothing here downloads anything: archives are built in a temporary directory and the
``file://`` path is exercised for the copy branch of the fetcher.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from coachhud.config import Config
from coachhud.llamacpp import binary as binary_module
from coachhud.llamacpp.binary import (
    BinaryError,
    BinaryManager,
    available_backends,
    find_server,
    platform_key,
    resolve_build,
    sha256_of,
    verify_sha256,
)


def make_archive(path: Path, *, server: bool = True, folder: str = "") -> Path:
    """Write a zip that looks like a published llama.cpp asset."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        if server:
            name = f"{folder}/llama-server.exe" if folder else "llama-server.exe"
            archive.writestr(name, "#!/bin/sh\necho fake llama-server\n")
        archive.writestr(f"{folder}/README.md" if folder else "README.md", "notes")
    return path


@pytest.fixture()
def manager(tmp_path: Path) -> BinaryManager:
    config = Config.defaults()
    return BinaryManager(config, root=tmp_path / "llamacpp", system="linux")


def test_the_platform_names_follow_the_releases() -> None:
    assert platform_key("win32") == "windows"
    assert platform_key("linux") == "linux"
    assert platform_key("darwin") == "macos"


def test_every_platform_has_a_cpu_fallback_last() -> None:
    assert available_backends("linux")[-1] == "cpu"
    assert available_backends("windows")[-1] == "cpu"
    assert available_backends("darwin") == ("metal",)


def test_auto_and_an_unknown_backend_end_on_the_cpu_build() -> None:
    """``auto`` here has no hardware to look at: the build that runs everywhere is the CPU.

    The vendor-aware answer is ``policy.resolve_backend``; this function is the last resort,
    so it must never fail over a missing GPU and never claim a build it did not resolve.
    """
    assert resolve_build("auto", "linux", "b1", machine="x86_64").backend == "cpu"
    assert resolve_build("auto", "win32", "b1", machine="AMD64").backend == "cpu"
    assert resolve_build("auto", "darwin", "b1", machine="arm64").backend == "metal"
    assert resolve_build("not-a-backend", "linux", "b1", machine="x86_64").backend == "cpu"
    assert (
        resolve_build("vulkan", "linux", "b1", machine="x86_64").asset
        == "llama-b1-bin-ubuntu-vulkan-x64.tar.gz"  # Linux builds are tarballs
    )


def test_a_non_x64_machine_is_told_to_use_its_own_build() -> None:
    with pytest.raises(BinaryError) as error:
        resolve_build("cpu", "linux", "b1", machine="aarch64")
    assert "external" in str(error.value)


def test_the_macos_build_ignores_the_x64_rule() -> None:
    assert resolve_build("metal", "darwin", "b1", machine="arm64").backend == "metal"


def test_a_digest_must_match(tmp_path: Path) -> None:
    archive = make_archive(tmp_path / "a.zip")
    digest = sha256_of(archive)
    verify_sha256(archive, digest)
    with pytest.raises(BinaryError) as error:
        verify_sha256(archive, "0" * 64)
    assert "does not match" in str(error.value)
    with pytest.raises(BinaryError):
        verify_sha256(archive, "")


def test_install_verifies_extracts_and_switches(manager: BinaryManager, tmp_path: Path) -> None:
    build = resolve_build("cpu", "linux", "b1", machine="x86_64")
    archive = make_archive(tmp_path / "asset.zip")
    installed = manager.install(archive, build=build, expected_sha256=sha256_of(archive))

    assert installed.build_id == "b1-linux-cpu"
    assert installed.executable.is_file()
    assert installed.executable.name == "llama-server.exe"
    assert manager.current_file.is_file()
    assert manager.executable() == installed.executable
    assert manager.status()["ready"] is True
    # The archive is never the tree: a copy of the executable exists inside the build.
    assert manager.bin_dir.is_dir()


def test_a_nested_tree_is_found(manager: BinaryManager, tmp_path: Path) -> None:
    build = resolve_build("cpu", "linux", "b1", machine="x86_64")
    archive = make_archive(tmp_path / "asset.zip", folder="llama-b1-bin-ubuntu-x64")
    installed = manager.install(archive, build=build, expected_sha256=sha256_of(archive))
    assert installed.executable.is_file()
    assert "llama-b1-bin-ubuntu-x64" in str(installed.executable)


def test_a_wrong_digest_installs_nothing(manager: BinaryManager, tmp_path: Path) -> None:
    build = resolve_build("cpu", "linux", "b1", machine="x86_64")
    archive = make_archive(tmp_path / "asset.zip")
    with pytest.raises(BinaryError):
        manager.install(archive, build=build, expected_sha256="1" * 64)
    assert manager.installed() is None
    assert not (manager.bin_dir / build.id).exists()


def test_an_archive_without_a_server_is_refused(manager: BinaryManager, tmp_path: Path) -> None:
    build = resolve_build("cpu", "linux", "b1", machine="x86_64")
    archive = make_archive(tmp_path / "asset.zip", server=False)
    with pytest.raises(BinaryError) as error:
        manager.install(archive, build=build, expected_sha256=sha256_of(archive))
    assert "no llama-server" in str(error.value)
    assert manager.installed() is None


def test_rollback_returns_to_the_previous_build(manager: BinaryManager, tmp_path: Path) -> None:
    first = resolve_build("cpu", "linux", "b1", machine="x86_64")
    second = resolve_build("vulkan", "linux", "b1", machine="x86_64")
    for build in (first, second):
        archive = make_archive(tmp_path / f"{build.id}.zip")
        manager.install(archive, build=build, expected_sha256=sha256_of(archive))
    assert manager.installed().build_id == second.id

    rolled = manager.rollback()
    assert rolled.build_id == first.id
    assert manager.installed().build_id == first.id
    # Rolling back twice swaps again: it is a switch, not a stack.
    assert manager.rollback().build_id == second.id


def test_rollback_without_a_previous_build_fails(manager: BinaryManager) -> None:
    with pytest.raises(BinaryError) as error:
        manager.rollback()
    assert "no previous build" in str(error.value)


def test_install_cleans_the_retired_trees(manager: BinaryManager, tmp_path: Path) -> None:
    build = resolve_build("cpu", "linux", "b1", machine="x86_64")
    archive = make_archive(tmp_path / "asset.zip")
    digest = sha256_of(archive)
    manager.install(archive, build=build, expected_sha256=digest)
    manager.install(archive, build=build, expected_sha256=digest)  # same build again
    leftover = [path for path in manager.bin_dir.iterdir() if ".old-" in path.name]
    assert leftover == []


def test_external_mode_points_at_the_users_binary(tmp_path: Path) -> None:
    binary = tmp_path / "my-llama-server"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    config = Config.defaults()
    config.set("llamacpp.binary_mode", "external")
    config.set("llamacpp.binary_path", str(binary))
    manager = BinaryManager(config, root=tmp_path / "llamacpp")
    assert manager.mode() == "external"
    assert manager.executable() == binary
    assert manager.status()["ready"] is True


def test_external_mode_without_a_path_explains_itself(tmp_path: Path) -> None:
    config = Config.defaults()
    config.set("llamacpp.binary_mode", "external")
    manager = BinaryManager(config, root=tmp_path / "llamacpp")
    with pytest.raises(BinaryError) as error:
        manager.executable()
    assert "binary_path is empty" in str(error.value)


def test_managed_mode_without_an_install_says_what_to_run(tmp_path: Path) -> None:
    manager = BinaryManager(Config.defaults(), root=tmp_path / "llamacpp")
    with pytest.raises(BinaryError) as error:
        manager.executable()
    assert "--llamacpp install" in str(error.value)


def test_a_file_url_is_copied_by_the_fetcher(manager: BinaryManager, tmp_path: Path) -> None:
    source = make_archive(tmp_path / "source.zip")
    destination = manager.fetch(f"file://{source}", tmp_path / "downloaded.zip")
    assert destination.is_file()
    assert sha256_of(destination) == sha256_of(source)


def test_the_pinned_release_is_a_single_constant() -> None:
    # One place to bump, and the asset names are derived from it.
    assert binary_module.PINNED_RELEASE
    assert binary_module.PINNED_RELEASE in resolve_build("cpu", "linux", machine="x86_64").url


def test_find_server_prefers_the_top_level(tmp_path: Path) -> None:
    (tmp_path / "nested").mkdir()
    top = tmp_path / "llama-server"
    nested = tmp_path / "nested" / "llama-server"
    top.write_text("x", encoding="utf-8")
    nested.write_text("x", encoding="utf-8")
    assert find_server(tmp_path) == top
    assert find_server(tmp_path / "missing") is None


def test_install_from_release_takes_the_asset_the_release_names(tmp_path: Path) -> None:
    """The digest comes from the release metadata, not from a hash typed by hand."""
    import json

    fixture = Path(__file__).parent / "fixtures" / "llamacpp_release.json"
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    archive = make_archive(tmp_path / "llama-b13269-bin-win-vulkan-x64.zip", folder="build")
    digest = sha256_of(archive)
    for asset in payload["assets"]:
        if asset["name"] == "llama-b13269-bin-win-vulkan-x64.zip":
            asset["digest"] = f"sha256:{digest}"
            asset["browser_download_url"] = f"file://{archive}"
            asset["size"] = archive.stat().st_size
    config = Config.defaults()
    manager = BinaryManager(config, root=tmp_path / "llamacpp", system="windows")

    installed = manager.install_from_release(
        backend="vulkan", fetch_json=lambda _url: payload, tag="b13269", machine="x86_64"
    )

    assert installed.build_id.endswith("windows-vulkan")
    assert installed.sha256 == digest
    assert installed.executable.is_file()


def test_install_from_release_refuses_a_digest_that_does_not_match(tmp_path: Path) -> None:
    import json

    fixture = Path(__file__).parent / "fixtures" / "llamacpp_release.json"
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    archive = make_archive(tmp_path / "asset.zip", folder="build")
    for asset in payload["assets"]:
        if asset["name"] == "llama-b13269-bin-win-vulkan-x64.zip":
            asset["browser_download_url"] = f"file://{archive}"
            asset["size"] = archive.stat().st_size
    config = Config.defaults()
    manager = BinaryManager(config, root=tmp_path / "llamacpp", system="windows")
    with pytest.raises(BinaryError, match="SHA256"):
        manager.install_from_release(
            backend="vulkan", fetch_json=lambda _url: payload, tag="b13269", machine="x86_64"
        )


def test_linux_publishes_cuda_too_so_an_nvidia_card_uses_it_there() -> None:
    """The release has ``llama-<tag>-bin-ubuntu-cuda-13.5-x64``: leaving it out of the table
    pushed every Linux NVIDIA machine onto Vulkan for no reason."""
    assert "cuda" in available_backends("linux")
    assert "cuda" in available_backends("windows")
    build = resolve_build("cuda", "linux", "b1", machine="x86_64")
    assert build.asset.endswith("ubuntu-cuda-13.5-x64.tar.gz")


def cuda_payload(tmp_path: Path, *, runtime: bool = True) -> dict:
    """Return the saved release answer with both real archives bound to files on disk."""
    import json

    fixture = Path(__file__).parent / "fixtures" / "llamacpp_release.json"
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    server = make_archive(tmp_path / "llama-b13269-bin-win-cuda-13.5-x64.zip", folder="build")
    bound = {
        "llama-b13269-bin-win-cuda-13.5-x64.zip": server,
    }
    if runtime:
        runtime_zip = tmp_path / "cudart-llama-b13269-bin-win-cuda-13.5-x64.zip"
        with zipfile.ZipFile(runtime_zip, "w") as archive:
            archive.writestr("cudart/bin/cudart64_13.dll", "runtime")
            archive.writestr("cudart/bin/cublas64_13.dll", "runtime")
        bound["cudart-llama-b13269-bin-win-cuda-13.5-x64.zip"] = runtime_zip
    for asset in payload["assets"]:
        path = bound.get(asset["name"])
        if path is None:
            continue
        asset["digest"] = f"sha256:{sha256_of(path)}"
        asset["browser_download_url"] = f"file://{path}"
        asset["size"] = path.stat().st_size
    if not runtime:
        # A release that publishes no runtime: the entry is gone, not merely unbound.
        payload["assets"] = [item for item in payload["assets"] if "cudart" not in item["name"]]
    return payload


def test_a_cuda_install_brings_its_runtime_beside_the_server(tmp_path: Path) -> None:
    """Without the runtime a CUDA server starts, lists no device and answers on the CPU."""
    payload = cuda_payload(tmp_path)
    config = Config.defaults()
    manager = BinaryManager(config, root=tmp_path / "llamacpp", system="windows")

    installed = manager.install_from_release(
        backend="cuda", fetch_json=lambda _url: payload, tag="b13269", machine="x86_64"
    )

    assert installed.build_id.endswith("windows-cuda")
    # The DLLs sit flat beside the executable, which is the only place the loader looks:
    # an archive that nests its files into ``build/`` must not get them one level up.
    beside = installed.executable.parent
    assert (beside / "cudart64_13.dll").is_file()
    assert (beside / "cublas64_13.dll").is_file()
    assert installed.executable.name == "llama-server.exe"


def test_a_cuda_install_without_a_published_runtime_still_installs(tmp_path: Path) -> None:
    """A release that ships no cudart is not an error: the build is installed as it is."""
    payload = cuda_payload(tmp_path, runtime=False)
    config = Config.defaults()
    manager = BinaryManager(config, root=tmp_path / "llamacpp", system="windows")

    installed = manager.install_from_release(
        backend="cuda", fetch_json=lambda _url: payload, tag="b13269", machine="x86_64"
    )

    assert installed.executable.is_file()
    assert [entry.name for entry in installed.directory.glob("*.dll")] == []


def test_the_runtime_is_verified_before_it_touches_a_build(tmp_path: Path) -> None:
    config = Config.defaults()
    manager = BinaryManager(config, root=tmp_path / "llamacpp", system="windows")
    build = resolve_build("cuda", "win32", "b1", machine="x86_64")
    server = make_archive(tmp_path / "server.zip", folder="build")
    installed = manager.install(server, build=build, expected_sha256=sha256_of(server))
    archive = tmp_path / "cudart.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("cudart64_13.dll", "runtime")

    with pytest.raises(BinaryError, match="does not match"):
        manager.install_runtime(archive, directory=installed.directory, expected_sha256="2" * 64)

    assert not (installed.directory / "cudart64_13.dll").exists()
    placed = manager.install_runtime(
        archive, directory=installed.directory, expected_sha256=sha256_of(archive)
    )
    assert [path.name for path in placed] == ["cudart64_13.dll"]


# ---------------------------------------------------------------- the update check
def release_payload() -> dict:
    """Return the saved release answer, the same document the release tests read."""
    import json

    fixture = Path(__file__).parent / "fixtures" / "llamacpp_release.json"
    return json.loads(fixture.read_text(encoding="utf-8"))


def installed_linux_cpu(tmp_path: Path, manager: BinaryManager) -> None:
    """Install a build under the pinned tag, so the check has something to compare."""
    build = resolve_build("cpu", "linux", binary_module.PINNED_RELEASE, machine="x86_64")
    archive = make_archive(tmp_path / "asset.zip")
    manager.install(archive, build=build, expected_sha256=sha256_of(archive))


def test_the_check_compares_the_installed_build_with_the_published_one(
    manager: BinaryManager, tmp_path: Path
) -> None:
    """The pinned release publishes exactly what is installed: nothing to do, exit 3."""
    installed_linux_cpu(tmp_path, manager)
    offer = manager.check_update(
        backend="cpu", machine="x86_64", fetch_json=lambda _url: release_payload()
    )

    assert offer.state == "current"
    assert offer.installed == f"{binary_module.PINNED_RELEASE}-linux-cpu"
    assert offer.due is False
    assert "nothing to update" in offer.describe()
    # The check never touches the install: it reads a document and compares two names.
    assert manager.installed() is not None


def test_a_build_from_another_release_is_an_offered_update(
    manager: BinaryManager, tmp_path: Path
) -> None:
    """The case the policy exists for: an old install, a newer pinned release."""
    old = resolve_build("cpu", "linux", "b13000", machine="x86_64")
    archive = make_archive(tmp_path / "asset.zip")
    manager.install(archive, build=old, expected_sha256=sha256_of(archive))

    offer = manager.check_update(
        backend="cpu", machine="x86_64", fetch_json=lambda _url: release_payload()
    )

    assert offer.state == "available"
    assert offer.installed == "b13000-linux-cpu"
    assert offer.offered == f"{binary_module.PINNED_RELEASE}-linux-cpu"
    assert offer.due is True
    # The size is the published archive size, so the window can say what it costs before
    # anything is downloaded.
    assert offer.size > 0
    assert "available" in offer.describe()


def test_the_offer_of_a_cuda_build_carries_its_runtime(tmp_path: Path) -> None:
    """A CUDA server without its runtime runs on the CPU: the offer is both archives."""
    config = Config.defaults()
    manager = BinaryManager(config, root=tmp_path / "llamacpp", system="windows")
    old = resolve_build("cuda", "win32", "b13000", machine="x86_64")
    archive = make_archive(tmp_path / "asset.zip")
    manager.install(archive, build=old, expected_sha256=sha256_of(archive))
    payload = release_payload()
    sizes = {
        asset["name"]: asset["size"] for asset in payload["assets"] if "win-cuda-" in asset["name"]
    }

    offer = manager.check_update(backend="cuda", machine="x86_64", fetch_json=lambda _url: payload)

    assert offer.state == "available"
    assert offer.offered == f"{binary_module.PINNED_RELEASE}-windows-cuda"
    assert len(sizes) == 2  # the server archive and its cudart
    assert offer.size == sum(sizes.values())


def test_a_policy_of_off_makes_no_check_at_all(tmp_path: Path) -> None:
    """``off`` is the user saying "do not ask": it must not fetch the feed to find out."""
    config = Config.defaults()
    config.set("llamacpp.binary_update", "off")
    manager = BinaryManager(config, root=tmp_path / "llamacpp", system="linux")
    installed_linux_cpu(tmp_path, manager)
    calls: list[str] = []

    def fetch(url: str) -> dict:
        calls.append(url)
        return release_payload()

    offer = manager.check_update(backend="cpu", machine="x86_64", fetch_json=fetch)

    assert offer.state == "off"
    assert offer.due is False
    assert calls == []


def test_an_external_binary_and_an_empty_install_are_states_not_errors(tmp_path: Path) -> None:
    config = Config.defaults()
    empty = BinaryManager(config, root=tmp_path / "llamacpp", system="linux")
    assert empty.check_update(fetch_json=lambda _url: release_payload()).state == "not-installed"

    config.set("llamacpp.binary_mode", "external")
    external = BinaryManager(config, root=tmp_path / "llamacpp", system="linux")
    offer = external.check_update(fetch_json=lambda _url: release_payload())
    assert offer.state == "external"
    assert "nothing to update" in offer.describe()


def test_a_feed_that_cannot_be_read_is_reported_not_raised(
    manager: BinaryManager, tmp_path: Path
) -> None:
    """An offline machine still opens the window: the check says why it knows nothing."""
    installed_linux_cpu(tmp_path, manager)

    def broken(_url: str) -> dict:
        raise OSError("no route to host")

    offer = manager.check_update(backend="cpu", machine="x86_64", fetch_json=broken)

    assert offer.state == "error"
    assert "no route to host" in offer.reason
    assert offer.due is False


def test_the_install_reads_the_same_feed_the_check_read(tmp_path: Path) -> None:
    """One seam, so a test cannot bind the check to one document and the install to another."""
    from coachhud.llamacpp.releases import ReleaseError

    config = Config.defaults()
    manager = BinaryManager(
        config,
        root=tmp_path / "llamacpp",
        system="linux",
        release_fetcher=lambda url: (_ for _ in ()).throw(ReleaseError(f"{url} is gone")),
    )
    installed_linux_cpu(tmp_path, manager)

    assert manager.check_update(backend="cpu", machine="x86_64").state == "error"
    with pytest.raises(BinaryError, match="is gone"):
        manager.install_from_release(backend="cpu", machine="x86_64")
