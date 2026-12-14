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
)
from coachhud.llamacpp.server import ServerError, ServerManager, ServerState

__all__ = [
    "BinaryError",
    "BinaryManager",
    "Build",
    "Choice",
    "Device",
    "DeviceError",
    "DevicesReport",
    "Installed",
    "ServerError",
    "ServerManager",
    "ServerState",
    "available_backends",
    "budget_mb",
    "choose_device",
    "enumerate_devices",
    "fits",
    "resolve_build",
    "sha256_of",
    "verify_sha256",
]
