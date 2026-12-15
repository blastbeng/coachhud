"""The managed local model, end to end: what is installed, and one provider from it.

The three managers in this package each answer one question — is the binary there, are
the weights there, is the server up. Nothing in the app owned the chain, so a user could
download a model, select ``llamacpp-managed`` and still send requests to a placeholder
endpoint. This module is that owner: it reports the whole state in one call, starts what
is missing when starting is what the user asked for, and returns a provider pointed at
the loopback server it just started, with the ephemeral key the server was launched with.

It never installs anything: the binary and the weights need consent, so they are
downloaded from the interface (or the CLI) and this module only reports that they are
missing, with the sentence that says where to press.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from coachhud.catalog import ProviderSpec
from coachhud.config import Config
from coachhud.llamacpp.binary import BinaryError, BinaryManager
from coachhud.llamacpp.device import Choice, enumerate_devices
from coachhud.llamacpp.models import ModelEntry, ModelManager
from coachhud.llamacpp.provider import PROVIDER_ID, managed_spec
from coachhud.llamacpp.server import ServerError, ServerManager, ServerState

#: The provider id whose lifecycle this module owns.
MANAGED_ID = PROVIDER_ID


class LocalError(RuntimeError):
    """The local model cannot answer right now, and the message says what to do."""


@dataclass(frozen=True)
class LocalState:
    """Everything the local model page and the window need, in one immutable answer."""

    binary_installed: bool = False
    binary: dict[str, Any] = field(default_factory=dict)
    model_id: str = ""
    model_path: str = ""
    vision: bool = False
    estimate_mb: int = 0
    server: ServerState = field(default_factory=ServerState)
    device: str = ""
    ready: bool = False
    reason: str = ""

    def describe(self) -> str:
        """Return one line for the status bar and the log."""
        if self.ready:
            return f"local model {self.model_id or '?'}{' (vision)' if self.vision else ''}"
        return f"local model not ready: {self.reason or 'unknown reason'}"


def active_entry(config: Config, models: ModelManager) -> ModelEntry:
    """Return the model the app should load, preferring an installed one.

    ``provider.model`` names it when the managed provider is selected and the name is
    known; otherwise the first installed record wins, and only then the first configured
    entry — a configured entry without weights is a wish, not a model.
    """
    wanted = ""
    if str(config.get("provider.id", "") or "") == MANAGED_ID:
        wanted = str(config.get("provider.model", "") or "").strip()
    entries = models.entries()
    if wanted:
        for entry in entries:
            if entry.id == wanted and models.model_path(entry) is not None:
                return entry
        for record in models.records():
            if record.id == wanted:
                return ModelEntry(id=record.id, repo=record.repo, context=record.context)
    installed = models.records()
    if installed:
        first = installed[0]
        for entry in entries:
            if entry.id == first.id:
                return entry
        return ModelEntry(id=first.id, repo=first.repo, context=first.context)
    return entries[0]


class LocalRuntime:
    """Own the ``llama-server`` lifecycle for the managed provider."""

    def __init__(
        self,
        config: Config,
        *,
        binary: BinaryManager | None = None,
        models: ModelManager | None = None,
        server: ServerManager | None = None,
        devices: Any = None,
    ) -> None:
        self.config = config
        self.binary = binary or BinaryManager(config)
        self.models = models or ModelManager(config)
        self._server = server
        self._devices = devices

    def rebind(self, config: Config) -> LocalRuntime:
        """Point the runtime, and the managers it owns, at a reloaded configuration.

        The server outlives a save, and its port, device and idle limit come from the
        configuration: re-reading it here keeps one running child instead of a second
        manager that would be told another one holds the lock.
        """
        self.config = config
        for manager in (self.binary, self.models, self._server):
            if manager is not None:
                manager.config = config
        return self

    # ----------------------------------------------------------------- managers
    @property
    def server(self) -> ServerManager:
        """Return the server manager, built over the same binary and configuration."""
        if self._server is None:
            self._server = ServerManager(self.config, binary=self.binary)
        return self._server

    def devices(self) -> Any:
        """Return the read-only GPU report; a failure is a report with a reason."""
        return self._devices() if callable(self._devices) else enumerate_devices()

    def choice(self) -> Choice:
        """Return the device the configuration selects, with the reason for it."""
        return self.server.choose_device()

    # ------------------------------------------------------------------- state
    def entry(self) -> ModelEntry:
        """Return the model entry the app would load."""
        return active_entry(self.config, self.models)

    def readiness(self) -> LocalState:
        """Return the whole picture without starting anything."""
        status = self.binary.status()
        installed = bool(status.get("installed"))
        entry = self.entry()
        path = self.models.model_path(entry)
        state = self.server.status()
        vision = self.models.vision(entry)
        estimate_mb = 0
        info = self.models.info(entry)
        if info is not None:
            projector = self.models.projector_path(entry)
            estimate_mb = round(
                info.weights_mb
                + (projector.stat().st_size / (1024 * 1024) if projector else 0)
                + info.kv_bytes(entry.context) / (1024 * 1024)
            )
        reason = ""
        if not installed:
            reason = "llama-server is not installed yet"
        elif path is None:
            reason = f"no weights for {entry.id}: download it in Settings → Model → Local"
        return LocalState(
            binary_installed=installed,
            binary=status,
            model_id=entry.id,
            model_path=str(path or ""),
            vision=vision,
            estimate_mb=estimate_mb,
            server=state,
            device=state.device or self.choice().describe(),
            ready=installed and path is not None,
            reason=reason,
        )

    # ------------------------------------------------------------------ start
    def start(self, *, wait: bool = True) -> ServerState:
        """Start the server when it is not running; raise :class:`LocalError` if it cannot."""
        status = self.readiness()
        if status.binary_installed is False:
            raise LocalError(
                "the bundled llama-server is not installed: open Settings → Model → Local "
                "and press Install"
            )
        entry = self.entry()
        path = self.models.model_path(entry)
        if path is None:
            raise LocalError(
                f"no weights for {entry.id}: open Settings → Model → Local and download a model"
            )
        state = self.server.status()
        if state.running:
            return state
        projector = self.models.projector_path(entry)
        try:
            return self.server.start(
                str(path), wait=wait, entry=entry, projector=str(projector or "")
            )
        except (ServerError, BinaryError, OSError) as exc:
            raise LocalError(f"llama-server did not start: {exc}") from exc

    def stop(self) -> None:
        """Stop the server; the weights and the binary stay where they are."""
        self.server.stop()

    # ---------------------------------------------------------------- idle unload
    def idle_limit(self) -> float:
        """Return the idle limit: the model entry's when it sets one, the configuration otherwise.

        A single GPU wants the weights gone as soon as it is back to the game, and a
        different model can want a different answer, so the per-entry value wins over
        ``llamacpp.idle_unload_s``.
        """
        entry = self.entry()
        if entry.idle_unload_s:
            return float(entry.idle_unload_s)
        return float(self.config.get("llamacpp.idle_unload_s", 0) or 0)

    def idle_text(self) -> str:
        """Return what the idle limit does, in one sentence, for ``--llamacpp`` and ``--doctor``."""
        limit = self.idle_limit()
        if limit <= 0:
            return "never unloads while the app runs (llamacpp.idle_unload_s = 0)"
        return f"unloads after {int(limit)}s idle"

    def touch(self) -> None:
        """Record that the model was just used; the idle limit is measured from here."""
        self.server.touch()

    def unload_if_idle(self) -> bool:
        """Stop the server when it has been unused for its limit; return whether it did."""
        return self.server.unload_if_idle(self.idle_limit())

    # --------------------------------------------------------------- provider
    def spec(self, *, vision: bool | None = None) -> ProviderSpec:
        """Return the catalog row pointed at the running server, with its capability."""
        state = self.server.status()
        if vision is None:
            vision = self.models.vision(self.entry())
        return managed_spec(state, vision=bool(vision))

    def provider_config(self, entry: ModelEntry | None = None) -> Config:
        """Return a copy of the configuration with the loopback endpoint resolved.

        The catalog row is a placeholder (``127.0.0.1:0``): the borrowed configuration
        carries the real URL and model name, and no override of its own, so the provider
        reads the resolved endpoint instead of a stale manual one.
        """
        chosen = entry or self.entry()
        clone = Config.from_dict(self.config.effective().to_dict())
        clone.set("provider.base_url", "")
        clone.set("provider.model", chosen.id)
        return clone

    def provider(self, *, wait: bool = True) -> Any:
        """Start the server if needed and return the provider that talks to it."""
        state = self.start(wait=wait)
        # Resolving the provider is what an ask does right before it sends pixels: from
        # here the idle limit counts, so a session that keeps asking never unloads.
        self.touch()
        entry = self.entry()
        spec = managed_spec(state, vision=self.models.vision(entry))
        from coachhud.providers.registry import ADAPTERS
        from coachhud.providers.registry import create as create_provider

        adapter = ADAPTERS.get(spec.family)
        if adapter is None:  # pragma: no cover - the catalog is validated in a test
            return create_provider(self.provider_config(entry))
        return adapter(self.provider_config(entry), spec, api_key=state.api_key)


def local_provider(config: Config, *, wait: bool = True) -> Any:
    """Return the provider for ``llamacpp-managed``, starting the server when needed."""
    return LocalRuntime(config).provider(wait=wait)


def is_managed(config: Config) -> bool:
    """Return True when the selected provider is the bundled model."""
    return str(config.get("provider.id", "") or "") == MANAGED_ID


__all__ = [
    "MANAGED_ID",
    "LocalError",
    "LocalRuntime",
    "LocalState",
    "active_entry",
    "is_managed",
    "local_provider",
]
