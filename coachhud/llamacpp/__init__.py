"""The managed local inference provider: binaries, devices and the server process.

llama.cpp is a first-class provider in CoachHUD, not a side experiment: the app can
download a pinned ``llama-server`` build, place it under its own data directory,
launch it on a chosen device with an ephemeral key on loopback, unload it when idle
and reap it on exit. Model weights and the binary are downloaded on first use and
never shipped in the release archive.

The provider itself is the catalog row ``llamacpp-managed``, resolved at runtime from
what this package reports, so there is exactly one definition of the endpoint.
"""

from __future__ import annotations

from coachhud.llamacpp.binary import (
    BinaryError,
    BinaryManager,
    Build,
    Installed,
    available_backends,
    resolve_build,
    sha256_of,
    verify_sha256,
)
from coachhud.llamacpp.device import (
    Choice,
    Device,
    DeviceError,
    DevicesReport,
    budget_mb,
    choose_device,
    enumerate_devices,
    fits,
    total_ram_mb,
)
from coachhud.llamacpp.models import (
    DEFAULT_ENTRY,
    DEFAULT_MODEL_REPO,
    GGUFInfo,
    HfFile,
    HfModel,
    HuggingFaceClient,
    ModelEntry,
    ModelError,
    ModelManager,
    ModelRecord,
    RepoPlan,
    choose_shards,
    default_entry,
    download,
    estimate,
    gguf_sibling,
    parse_gguf,
    repo_key,
    slug_of,
    vision_suggestions,
)
from coachhud.llamacpp.policy import (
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
from coachhud.llamacpp.provider import PROVIDER_ID, managed_spec
from coachhud.llamacpp.server import ServerError, ServerManager, ServerState

__all__ = [
    "DEFAULT_ENTRY",
    "DEFAULT_MODEL_REPO",
    "NO_GGUF",
    "OFFERED",
    "OVERSIZED",
    "PROVIDER_ID",
    "TEXT_ONLY",
    "BinaryError",
    "BinaryManager",
    "Build",
    "Candidate",
    "Choice",
    "Device",
    "DeviceError",
    "DevicesReport",
    "GGUFInfo",
    "HfFile",
    "HfModel",
    "HuggingFaceClient",
    "Installed",
    "ModelEntry",
    "ModelError",
    "ModelManager",
    "ModelRecord",
    "RepoPlan",
    "SelectionPolicy",
    "ServerError",
    "ServerManager",
    "ServerState",
    "available_backends",
    "budget_for",
    "budget_mb",
    "choose_device",
    "choose_shards",
    "default_entry",
    "download",
    "enumerate_devices",
    "estimate",
    "fits",
    "gguf_sibling",
    "judge",
    "managed_spec",
    "parse_gguf",
    "repo_key",
    "resolve_build",
    "rough_estimate",
    "sha256_of",
    "slug_of",
    "total_ram_mb",
    "verify_sha256",
    "vision_suggestions",
]
