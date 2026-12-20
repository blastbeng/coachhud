"""``coachhud --doctor``: what works, what does not, and why — without guessing.

Every line is a fact observed right now: version, config file, writable folders,
keyring backend, provider, capture backend, optional subsystems. Offline by
default; ``--live`` is the only mode that may touch the network, and it reports
SKIP (exit 0) when the intended live provider is not configured.
"""

from __future__ import annotations

import platform
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from coachhud import APP_NAME, __version__
from coachhud.capture import (
    CaptureError,
    CaptureUnavailable,
    Identity,
    create_enumerator,
    create_grabber,
    display_available,
    filter_targets,
)
from coachhud.catalog import CatalogError, get_spec
from coachhud.config import Config, config_dir, data_dir, memory_db_path
from coachhud.providers import ProviderError
from coachhud.providers.budget import SessionBudget
from coachhud.providers.keys import key_source
from coachhud.providers.registry import create as create_provider

PASS = "PASS"
WARN = "WARN"
FAIL = "FAIL"
SKIP = "SKIP"

#: Live probes must leave room for a reasoning model to finish its thought before the
#: answer starts: eight tokens is enough for a plain chat model and always truncated for
#: a thinking one, which then has no answer to return.
PROBE_MAX_TOKENS = 256
VISION_PROBE_MAX_TOKENS = 1536


@dataclass(frozen=True)
class Result:
    """One doctor line."""

    status: str
    name: str
    detail: str


def _write_probe(directory: Path) -> str | None:
    """Return an error string when ``directory`` cannot be written to."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".doctor-", delete=True):
            pass
    except OSError as exc:
        return f"{directory}: {exc}"
    return None


def _check_python() -> Result:
    detail = f"{platform.python_version()} on {platform.system()} {platform.machine()}"
    return Result(PASS, "python", detail)


def _check_runtime() -> Result:
    if getattr(sys, "frozen", False):
        return Result(PASS, "runtime", f"packaged build {__version__}")
    if sys.prefix == sys.base_prefix:
        return Result(WARN, "runtime", "running outside a virtual environment; use .venv")
    return Result(PASS, "runtime", f"source checkout in {sys.prefix}")


def _check_config(config: Config) -> Result:
    path = config.source_path
    if path is None or not path.exists():
        return Result(WARN, "config", f"no file at {path}: built-in defaults are in use")
    profile = config.active_profile
    context = str(config.profile().get("context", "singleplayer"))
    return Result(
        PASS,
        "config",
        f"{path} (schema_version {config.get('schema_version')}, profile {profile}, {context})",
    )


def _check_config_dir() -> Result:
    error = _write_probe(config_dir())
    return Result(FAIL if error else PASS, "config dir", error or str(config_dir()))


def _check_data_dir() -> Result:
    error = _write_probe(data_dir())
    return Result(FAIL if error else PASS, "data dir", error or str(data_dir()))


def _check_prompt(config: Config) -> Result:
    from coachhud.pipeline import PromptError, effective_prompt, untrusted_rules_present

    try:
        state = effective_prompt(config)
    except PromptError as exc:
        return Result(FAIL, "prompt", str(exc))
    if not untrusted_rules_present(state.text):
        return Result(
            WARN, "prompt", f"{state.describe()} — the untrusted-content rules are missing"
        )
    return Result(PASS, "prompt", state.describe())


def _check_language(config: Config) -> Result:
    """Say which language the answer is written in and which layer chose it.

    The chain is profile override -> app.answer_language -> interface language. A user who
    gets the wrong language reads the source here instead of working out precedence by hand.
    """
    from coachhud.pipeline.prompt import language_name

    code = config.answer_language_code()
    profile = config.active_profile
    table = config.profiles().get(profile)
    profile_code = ""
    if isinstance(table, dict):
        profile_code = str(table.get("answer_language", "") or "").strip()
    if profile_code:
        source = f"profile {profile} override (profiles.{profile}.answer_language)"
    elif str(config.get("app.answer_language", "") or "").strip():
        source = "app.answer_language"
    else:
        source = "interface language (app.language)"
    interface = str(config.get("app.language", "en") or "en")
    detail = f"{language_name(code)} ({code}) from {source}; interface: {interface}"
    return Result(PASS, "language", detail)


def _check_keyring(config: Config) -> Result:
    storage = str(config.get("provider.api_key_storage", "keyring"))
    if storage == "env":
        return Result(PASS, "keyring", "api_key_storage=env: keys are read from the environment")

    try:
        import keyring

        backend = keyring.get_keyring()
    except Exception as exc:  # pragma: no cover - backend specific
        return Result(WARN, "keyring", f"unavailable ({exc}); keys fall back to the environment")

    module = type(backend).__module__
    name = type(backend).__name__
    if "fail" in module.lower():
        return Result(
            WARN,
            "keyring",
            "no OS keyring backend available; keys fall back to the environment variable",
        )
    return Result(PASS, "keyring", f"{module}.{name}")


def _check_provider(config: Config) -> Result:
    provider_id = str(config.get("provider.id", "echo"))
    if provider_id == "echo":
        model = str(config.get("provider.model", "") or "echo-1")
        return Result(PASS, "provider", f"echo/{model} — offline, no key required")

    try:
        spec = get_spec(provider_id)
    except CatalogError as exc:
        return Result(SKIP, "provider", str(exc))

    model = str(config.get("provider.model", "") or spec.default_model)
    source = key_source(config, spec)
    detail = f"{provider_id}/{model} tier {spec.tier}, vision {spec.vision}, key: {source}"
    if source == "missing":
        return Result(
            WARN,
            "provider",
            f"{detail} — no API key: store it in the OS keyring or set the environment variable",
        )
    return Result(PASS, "provider", detail)


def _check_budget(config: Config) -> Result:
    """Report the per-session ceiling, which a fresh process has not spent yet."""
    budget = SessionBudget.from_config(config)
    return Result(PASS, "budget", budget.caps())


def _redaction_note(config: Config) -> str:
    """Return the privacy-mask count, including the entries that were dropped.

    A malformed region is skipped at capture time with a warning, so the doctor says how
    many are really active: a mask the user believes in and the app ignores is worse than
    no mask at all.
    """
    from coachhud.capture.redaction import parse_masks

    entries = [str(entry) for entry in (config.get("capture.redaction", []) or [])]
    masks = parse_masks(entries)
    note = f"privacy: {len(masks)} redaction region(s)"
    dropped = len(entries) - len(masks)
    if dropped:
        note += f", {dropped} invalid entry(ies) ignored"
    return note


def _check_capture(config: Config) -> Result:
    note = _redaction_note(config)
    try:
        grabber = create_grabber(config)
    except CaptureUnavailable as exc:
        return Result(SKIP, "capture", f"{exc}; {note}")
    except CaptureError as exc:
        return Result(FAIL, "capture", f"{exc}; {note}")
    if not grabber.available():
        return Result(SKIP, "capture", f"{grabber.describe()}; {note}")
    return Result(PASS, "capture", f"{grabber.describe()}; {note}")


def _check_portal(config: Config) -> Result:
    """Report which Wayland transport capture will use, without asking for a frame.

    The live ``ScreenCast`` stream is named when it is available, because that is the path
    the preview and a fast tick need; the single-shot screenshot portal is named with the
    reason the stream is not running, so the doctor never says "portal" without saying
    which transport the user will actually get.
    """
    if sys.platform != "linux":
        return Result(SKIP, "portal", "not a Linux session")
    from coachhud.capture.portal import PortalScreenshotClient
    from coachhud.capture.portal_stream import ScreenCastStream

    timeout = float(config.get("capture.portal_timeout", 20) or 20)
    stream = ScreenCastStream(timeout=timeout) if bool(config.get("capture.stream", True)) else None
    if stream is not None and stream.available():
        return Result(PASS, "portal", stream.describe())
    client = PortalScreenshotClient(timeout=timeout)
    reason = "" if stream is None else f"; live stream unavailable: {stream.unavailable_reason}"
    if client.available():
        return Result(PASS, "portal", f"{client.describe()}{reason}")
    return Result(
        WARN,
        "portal",
        f"{client.describe()}{reason} — Wayland capture uses this portal; on a session "
        "without it use the X11 backend or the fake backend",
    )


def _check_windows(config: Config) -> Result:
    enumerator = create_enumerator(config)
    if not enumerator.available():
        _, reason = display_available()
        return Result(SKIP, "windows", f"{enumerator.name}: {reason}")
    try:
        targets = filter_targets(enumerator.list())
    except CaptureError as exc:
        return Result(WARN, "windows", str(exc))
    identity = Identity.from_config(config)
    detail = f"{len(targets)} attachable window(s) via {enumerator.name}"
    if identity.empty:
        return Result(PASS, "windows", detail)
    if any(identity.matches(target) for target in targets):
        return Result(PASS, "windows", f"{detail}; attached: {identity.describe()}")
    # The identity is stored but the window is gone: the loop is in the typed
    # "target lost or minimised" pause, so a bare PASS here would be a false green —
    # it would say the coach is ready while nothing can be captured.
    return Result(
        WARN,
        "windows",
        f"{detail}; attached: {identity.describe()} is not one of them, so the coach is "
        "paused (target lost or minimised) and says nothing until that window is visible "
        "again — reopen it, or attach another one from the Capture page",
    )


def _check_probe(config: Config) -> Result:
    """Report whether the live capture probe is acknowledged, and what it would offer."""
    allowlist = [str(item) for item in (config.get("capture.probe_allowlist") or [])]
    if not bool(config.get("capture.probe_consent", False)):
        return Result(
            SKIP,
            "probe",
            "not acknowledged: one real frame is only read on request — run "
            "--capture-probe --probe-window <substring>",
        )
    scope = f"allowlist: {', '.join(allowlist)}" if allowlist else "no allowlist"
    return Result(
        PASS,
        "probe",
        f"acknowledged; {scope}; one confirmed window at a time, echoed locally, never sent",
    )


def _check_triggers(config: Config) -> Result:
    from coachhud.triggers import describe_triggers

    attached = not Identity.from_config(config).empty
    line = describe_triggers(config, attached=lambda: attached)
    if config.get("app.safe_mode"):
        # Silent by design, but the reason is actionable: leaving safe mode is the fix,
        # so the line warns instead of claiming the coach is ready.
        return Result(WARN, "coach", line)
    return Result(PASS, "coach", line)


def _check_ocr(config: Config) -> Result:
    from coachhud.triggers.ocr import engine_state

    if not config.coach_value("ocr_enabled", True):
        return Result(SKIP, "ocr", _off_reason(config, "coach.ocr_enabled"))

    usable, detail = engine_state()
    if not usable:
        return Result(
            WARN,
            "ocr",
            f"{detail}; the model still reports what it reads on screen",
        )
    languages = str(config.coach_value("ocr_languages", "eng") or "eng")
    return Result(PASS, "ocr", f"{detail}; languages: {languages}")


def _check_delivery(config: Config) -> Result:
    from coachhud.delivery.anchors import Rect, place
    from coachhud.theme import resolve_theme, surface_theme

    channels = config.get("delivery.channels") or []
    if not channels:
        return Result(FAIL, "delivery", "no channel is active: an answer would go nowhere")

    theme, warning = resolve_theme(str(config.get("app.theme", "") or ""))
    anchor = str(config.get("delivery.panel_anchor", "top-right"))
    try:
        rect = place(
            (int(config.get("delivery.panel_width", 440)), 200),
            Rect(0, 0, 1920, 1080),
            anchor,
            int(config.get("delivery.panel_safe_margin", 24)),
        )
    except Exception as exc:
        return Result(FAIL, "delivery", str(exc))

    detail = (
        f"channels: {', '.join(str(channel) for channel in channels)}; "
        f"theme: {theme.id}; panel {anchor} at {rect.x},{rect.y}"
    )
    if warning:
        detail += f"; theme fallback: {warning}"
    # A surface theme is what makes the overlay readable over a bright scene, so the doctor
    # resolves both instead of leaving the user with the application theme and no answer.
    for surface, key in (("panel", "delivery.panel_theme"), ("toast", "delivery.toast_theme")):
        chosen = str(config.get(key, "") or "")
        if not chosen:
            detail += f"; {surface} theme follows the app"
            continue
        _loaded, surface_warning = surface_theme(theme.id, chosen)
        detail += f"; {surface} theme: {_loaded.id}"
        if surface_warning:
            detail += f" ({surface_warning})"
    if "tts" in channels:
        # The voice is resolved per answer language, so the doctor says which one it found
        # and where: a missing voice degrades visibly instead of speaking in the wrong one.
        from coachhud.delivery.tts import voice_for_locale

        choice = voice_for_locale(config)
        detail += f"; voice: {choice.describe()}"
        if not config.get("delivery.tts_enabled"):
            detail += "; tts channel needs delivery.tts_enabled=true"
    if "clipboard" in channels and not config.get("delivery.clipboard_copy"):
        detail += "; clipboard channel needs delivery.clipboard_copy=true"
    # The overlay path is a promise the user can check: a frameless click-through window,
    # and on Wayland the compositor decides placement because no layer-shell binding is
    # installed. Naming it here is what keeps the limitation visible instead of implied.
    from coachhud.delivery.transport import overlay_transport

    detail += f"; overlay: {overlay_transport()}"
    return Result(PASS, "delivery", detail)


def _off_reason(config: Config, key: str) -> str:
    """Say who switched a tool off: safe mode, or the file itself.

    ``--doctor`` is handed the *effective* configuration, so under safe mode a tool the
    file still enables arrives here already off. Saying "disabled in the config
    (search.enabled = false)" about a key that says ``true`` is the same lie the coach
    line used to tell, and safe mode is only named when it is the reason in force.
    """
    if config.get("app.safe_mode"):
        return "disabled (safe mode forces it off)"
    return f"disabled in the config ({key} = false)"


def _check_search(config: Config) -> Result:
    from coachhud.pipeline.availability import search_state
    from coachhud.search import SearchService, search_enabled

    if not search_enabled(config):
        return Result(SKIP, "search", _off_reason(config, "search.enabled"))

    service = SearchService(config)
    usable = [slot.name for slot in service.slots if slot.usable]
    blocked = [slot.describe() for slot in service.slots if not slot.usable]
    # Search ships on: an unusable chain is a setup gap, not a broken installation.
    # The request still completes without the tool, which is why this is a warning. The
    # decision comes from the same resolver the pipeline notes and the top bar use.
    state = search_state(config, service=service)
    if state.needs_setup:
        suffix = "; asks continue without search" if service.slots else ""
        return Result(WARN, "search", f"needs setup: {state.reason}{suffix}")

    from coachhud.search.chain import default_cache

    cache = default_cache(config)
    if not cache.directory.parent.exists() and _write_probe(cache.directory.parent):
        return Result(WARN, "search", f"the data folder is not writable: {cache.directory.parent}")

    detail = (
        f"chain: {', '.join(usable)}; cache {int(config.get('search.cache_ttl_s', 900))}s, "
        f"{int(config.get('search.cache_max_mb', 16))} MB; "
        f"{service.cache_size() // 1024} KB cached"
    )
    if blocked:
        detail += f"; skipped: {'; '.join(blocked)}"
    if config.get("search.fetch_top_result"):
        detail += f"; fetches the top page ({int(config.get('search.fetch_char_cap', 4000))} chars)"
    return Result(PASS, "search", detail)


def _check_search_live(config: Config) -> Result:
    from coachhud.pipeline.availability import search_state
    from coachhud.search import SearchError, SearchService, search_enabled

    if not search_enabled(config):
        return Result(SKIP, "search live", _off_reason(config, "search.enabled"))
    service = SearchService(config)
    state = search_state(config, service=service)
    if state.needs_setup:
        # Enabled but unusable is a setup gap, never a failed probe: keyless engines answer a
        # bot challenge, so asking the network would only turn a setup message into a FAIL.
        return Result(SKIP, "search live", f"needs setup: {state.reason}; exit 0")
    started = time.monotonic()
    try:
        bundle = service.search("coachhud desktop gaming coach", max_results=3, use_cache=False)
    except SearchError as exc:
        return Result(FAIL, "search live", str(exc))
    elapsed = time.monotonic() - started
    if bundle.empty:
        detail = "; ".join(bundle.notes) or "no provider returned a hit"
        return Result(FAIL, "search live", detail)
    return Result(PASS, "search live", f"{bundle.describe()} in {elapsed:.2f}s")


def _check_memory(config: Config) -> Result:
    from coachhud.memory import MemoryError, build_embedder, memory_enabled, read_stats
    from coachhud.security.redaction import redact

    if not memory_enabled(config):
        return Result(SKIP, "memory", _off_reason(config, "memory.enabled"))

    try:
        embedder = build_embedder(config)
    except (MemoryError, ProviderError) as exc:
        return Result(FAIL, "memory", str(exc))

    if str(config.get("memory.backend", "sqlite")) == "chroma":
        url = str(config.get("memory.chroma_url", "") or "").strip()
        env_name = str(config.get("memory.chroma_url_env", "COACH_CHROMA_URL") or "")
        where = url or (f"${env_name}" if env_name else "no endpoint")
        return Result(
            PASS,
            "memory",
            f"backend chroma at {where} (not contacted; --doctor --live --memory probes it); "
            f"{embedder.identify()}",
        )

    configured = str(config.get("memory.db_path", "") or "").strip()
    path = Path(configured).expanduser() if configured else memory_db_path()
    try:
        stats = read_stats(path)
    except MemoryError as exc:
        return Result(FAIL, "memory", redact(str(exc)))
    stale, size = stats["entries"], stats["size_bytes"]
    error = _write_probe(path.parent)
    if error:
        return Result(WARN, "memory", f"the data folder is not writable: {error}")
    detail = (
        f"backend sqlite at {redact(str(path))}, {stale} entries, {size / 1024:.1f} KB, "
        f"top {int(config.get('memory.top_k', 5))} at >= "
        f"{float(config.get('memory.min_similarity', 0.2)):.2f}, {embedder.identify()}"
    )
    detail += f"; collections {', '.join(config.get('memory.collections') or [])}"
    if bool(config.get("memory.autocapture", False)):
        detail += "; autocapture on"
    ttl = int(config.get("memory.ttl_days", 0) or 0)
    if ttl:
        detail += f"; ttl {ttl} d"
    if ttl and not bool(config.get("memory.ttl_confirmed", True)):
        pending = _pending_expiry(config, path)
        return Result(
            WARN,
            "memory",
            f"{detail}; the {ttl}-day limit is not confirmed yet: {pending} older "
            "entries are kept until you accept it, in the memory settings or with "
            "`coachhud --set memory.ttl_confirmed=true`",
        )
    return Result(PASS, "memory", detail)


def _check_learning(config: Config) -> Result:
    """Report what the coach learned, without creating a store on a machine that has none."""
    from coachhud.config import learning_db_path
    from coachhud.memory import FactStore, learning_enabled
    from coachhud.security.redaction import redact

    if not learning_enabled(config):
        return Result(SKIP, "learning", "disabled in the config (coach.learning.enabled = false)")
    configured = str(config.get("coach.learning.db_path", "") or "").strip()
    path = Path(configured).expanduser() if configured else learning_db_path()
    carry = int(config.get("coach.learning.prompt_facts", 12) or 0)
    if not path.exists():
        return Result(
            PASS,
            "learning",
            f"nothing learned yet for {redact(str(config.profile().get('game', '') or config.active_profile))}; "
            f"a correction is stored in {redact(str(path))}; carry at most {carry} per request",
        )
    store = FactStore(config)
    try:
        stats = store.stats()
        detail = (
            f"{stats['game_facts']} game fact(s) and {stats['session_facts']} session fact(s) "
            f"for {redact(str(stats['game']))} at {redact(str(path))}; carry at most {carry} "
            "per request; `coachhud --learned` prints them"
        )
        # A store that cannot be written is a warning, never a failed doctor: learning
        # never blocks advice.
        if store.state != "ready":
            return Result(WARN, "learning", f"{detail}; {store.state}")
        return Result(PASS, "learning", detail)
    finally:
        store.close()


def _pending_expiry(config: Config, path: Path) -> int:
    """Count what the unconfirmed TTL would remove, without creating the database."""
    from coachhud.memory.sqlite_backend import count_older

    days = max(0, int(config.get("memory.ttl_days", 0) or 0))
    if days <= 0:
        return 0
    try:
        return count_older(path, time.time() - days * 86_400)
    except Exception:  # pragma: no cover - a file that cannot be read is reported above
        return 0


def _check_memory_live(config: Config) -> Result:
    from coachhud.memory import MemoryError, MemoryStore, memory_enabled

    if not memory_enabled(config):
        return Result(SKIP, "memory live", _off_reason(config, "memory.enabled"))
    started = time.monotonic()
    probe = f"coachhud memory probe {int(time.time())}"
    try:
        store = MemoryStore(config)
        try:
            entry = store.remember(probe, collection="session", meta={"kind": "doctor"})
            hits = store.recall(probe, collections=["session"], min_similarity=0.0)
            store.forget(entry.id)
        finally:
            store.close()
    except MemoryError as exc:
        return Result(FAIL, "memory live", str(exc))
    elapsed = time.monotonic() - started
    if not hits:
        return Result(FAIL, "memory live", "a probe was written but could not be recalled")
    return Result(
        PASS,
        "memory live",
        f"{store.backend.name} round trip in {elapsed:.2f}s: "
        f"stored, recalled at {hits[0].score:.2f} and removed",
    )


def _check_llamacpp(config: Config) -> Result:
    """Report the binary, the device choice and the reason for it, in one line."""
    from coachhud.llamacpp import (
        BinaryError,
        BinaryManager,
        DeviceError,
        ServerManager,
        available_backends,
        choose_device,
        enumerate_devices,
        resolve_build,
    )

    binaries = BinaryManager(config)
    status = binaries.status()
    parts = [
        f"binary {status['mode']}",
        f"update {status['update']}",
        f"backends {', '.join(available_backends()) or 'none'}",
    ]
    report = enumerate_devices()
    # The same answer the CLI and the local model page give: the vendor picks the build,
    # ``auto`` names it, and a configured value these cards cannot run is replaced with a
    # reason instead of failing a download halfway.
    from coachhud.llamacpp.policy import resolve_backend

    backend, backend_reason = resolve_backend(config, devices=report)
    parts.append(f"backend {backend} ({backend_reason})")
    if status["mode"] == "external":
        parts.append(f"external {status['external'] or 'unset'}")
    else:
        try:
            build = resolve_build(backend)
            parts.append(f"pinned {build.id}")
        except BinaryError as exc:
            parts.append(f"pinned build unavailable: {exc}")
        parts.append(f"installed {status.get('installed') or 'none'}")

    try:
        choice = choose_device(
            report,
            policy=str(config.get("llamacpp.device_policy", "auto") or "auto"),
            index=int(config.get("llamacpp.device_index", -1) or -1),
            tensor_split=[float(weight) for weight in (config.get("llamacpp.tensor_split") or [])],
        )
        parts.append(f"device {choice.describe()}")
    except DeviceError as exc:
        parts.append(f"device policy unusable: {exc}")

    server = ServerManager(config, binary=binaries).status()
    parts.append(f"server {server.describe()}")
    limit = int(config.get("llamacpp.idle_unload_s", 0) or 0)
    parts.append(
        "idle unload never (llamacpp.idle_unload_s = 0)"
        if limit <= 0
        else f"idle unload after {limit}s"
    )

    if not status["ready"]:
        headroom = int(config.get("llamacpp.vram_headroom_mb", 2048) or 0)
        return Result(
            WARN,
            "llamacpp",
            f"needs setup: no llama-server yet; {'; '.join(parts)}; "
            f"VRAM headroom left to the game: {headroom} MB; "
            "run `coachhud --llamacpp install` (nothing is downloaded without it)",
        )
    try:
        binaries.executable()
    except BinaryError as exc:  # pragma: no cover - covered by the ready flag above
        return Result(FAIL, "llamacpp", str(exc))
    return Result(PASS, "llamacpp", "; ".join(parts))


def _check_local_model(config: Config) -> Result:
    """Report the weights, the estimate and whether the model can see the screen.

    Capability is read from the file that is actually installed: an entry with no
    ``mmproj`` is text-only, and saying so here is what keeps the UI honest.
    """
    from coachhud.llamacpp import ModelError, ModelManager

    manager = ModelManager(config)
    status = manager.status()
    if not status["ready"]:
        return Result(WARN, "local model", f"needs setup: {status['reason']}")

    active = next(item for item in status["entries"] if item["installed"])
    parts = [f"{active['id']}"]
    if active.get("quant"):
        parts.append(f"{active['quant']}")
    if active.get("layers"):
        parts.append(f"{active['layers']} layers")
    if active.get("context"):
        parts.append(f"{active['context']} ctx")
    parts.append("vision" if active["vision"] else "text-only (no mmproj bound)")
    if active.get("estimate"):
        parts.append(str(active["estimate"]))
    try:
        device = manager.entry(active["id"])
        choice = None
        from coachhud.llamacpp import choose_device, enumerate_devices

        choice = choose_device(
            enumerate_devices(),
            policy=str(config.get("llamacpp.device_policy", "auto") or "auto"),
            index=int(config.get("llamacpp.device_index", -1) or -1),
            tensor_split=[float(weight) for weight in (config.get("llamacpp.tensor_split") or [])],
        )
        headroom = int(config.get("llamacpp.vram_headroom_mb", 2048) or 0)
        info = manager.info(device)
        if info is not None and choice.devices:
            free = sum(item.free_mb for item in choice.devices)
            from coachhud.llamacpp import budget_mb, estimate

            projector = manager.projector_path(device)
            cost = estimate(
                info,
                context=device.context,
                projector_bytes=projector.stat().st_size if projector else 0,
            )
            budget = budget_mb(choice.devices[0], headroom)
            if free and cost.total_mb > budget:
                return Result(
                    WARN,
                    "local model",
                    "; ".join(parts)
                    + f"; will not fit alongside the game: {cost.total_mb:.0f} MB against "
                    f"{budget} MB left after a {headroom} MB headroom (try a smaller quant)",
                )
        del choice
    except ModelError:  # a policy that cannot be satisfied is not a model problem
        pass
    except Exception:  # enumeration is optional information
        pass
    return Result(PASS, "local model", "; ".join(parts))


def _check_mcp(config: Config) -> Result:
    from coachhud.mcpclient import MCPConfigError, MCPManager, mcp_enabled
    from coachhud.pipeline.availability import mcp_state

    if not mcp_enabled(config):
        # "disabled" is the state; the clause says why, so a user reading the line does
        # not think a broken server turned it off. Safe mode is a separate reason and is
        # only named when it is the one in force.
        safe = " (safe mode forces it off)" if config.get("app.safe_mode") else ""
        return Result(SKIP, "mcp", f"disabled: MCP is opt-in{safe}")

    try:
        manager = MCPManager(config)
        specs = manager.specs
    except MCPConfigError as exc:
        return Result(FAIL, "mcp", str(exc))

    enabled = [spec for spec in specs if spec.enabled]
    state = mcp_state(config, specs=specs)
    if state.needs_setup:
        suffix = ": nothing is offered" if specs else ""
        return Result(WARN, "mcp", f"enabled but {state.reason}{suffix}")

    from coachhud.security.policy import denied_reason

    denied = [name for spec in enabled for name in spec.tools if denied_reason(name)]
    detail = manager.describe() + "; nothing is started until a question needs it"
    if denied:
        detail += f"; {len(denied)} configured tool(s) denied by fair play"
    return Result(PASS, "mcp", detail)


def _check_mcp_live(config: Config) -> Result:
    from coachhud.mcpclient import MCPConfigError, MCPError, MCPManager, mcp_enabled

    if not mcp_enabled(config):
        return Result(SKIP, "mcp live", "disabled in the config")
    try:
        manager = MCPManager(config)
        enabled = manager.enabled_specs()
    except MCPConfigError as exc:
        return Result(FAIL, "mcp live", str(exc))
    if not enabled:
        return Result(SKIP, "mcp live", "no enabled server; exit 0")

    started = time.monotonic()
    results: list[str] = []
    failures: list[str] = []
    for spec in enabled:
        try:
            results.append(manager.test(spec.id))
        except MCPError as exc:
            failures.append(str(exc))
    elapsed = time.monotonic() - started
    if failures:
        return Result(FAIL, "mcp live", "; ".join(failures))
    return Result(
        PASS,
        "mcp live",
        f"{len(results)} server(s) handshook in {elapsed:.2f}s: " + "; ".join(results),
    )


def _check_llamacpp_live(config: Config) -> Result:
    """Ask HuggingFace what the active entry would download, without downloading it.

    This is the live test of the path that actually breaks in the field: the weights.
    It resolves the default (or configured) entry through the same client the installer
    uses — including the ``-GGUF`` fallback — and reports the files, the size and the
    vision state. An unreachable HuggingFace is a SKIP (exit 0), never a failure: the
    app still works with an installed model and no network.
    """
    from coachhud.llamacpp import ModelError, ModelManager

    manager = ModelManager(config)
    try:
        entry = manager.entry("")
    except ModelError as exc:
        return Result(SKIP, "llamacpp live", str(exc))
    installed = manager.model_path(entry)
    if not entry.repo:
        state = "installed" if installed else "missing"
        return Result(
            PASS if installed else WARN,
            "llamacpp live",
            f"{entry.id} is a local file: {state}, nothing to download",
        )

    started = time.monotonic()
    try:
        plan = manager.plan(entry.repo)
    except Exception as exc:  # the network is not a gate: report it and go on
        return Result(
            SKIP,
            "llamacpp live",
            f"needs setup: HuggingFace did not answer for {entry.repo} ({exc}); exit 0",
        )
    elapsed = time.monotonic() - started
    detail = (
        f"{entry.id} → {plan.describe()}, "
        f"{'installed' if installed else 'not downloaded yet'}, "
        f"resolved in {elapsed:.2f}s"
    )
    if plan.redirected:
        detail += f"; {plan.origin} has no GGUF, the repack does"
    if installed is None:
        detail += (
            f"; run `coachhud --llamacpp add --llamacpp-repo {plan.repo} --llamacpp-accept-license`"
        )
    return Result(PASS, "llamacpp live", detail)


def coach_prompt(config: Config, question: str) -> str:
    """Render the prompt the coach really sends, for the live vision check.

    A vision check that asks "name the main colour" proves the transport accepts an
    image; it proves nothing about the product. This renders the shipped (or the
    override) prompt with the same variables the pipeline uses, so the answer the
    operator reads in ``--doctor --live --vision`` came from the app's own contract.
    """
    from coachhud.memory import correction_prompts_enabled
    from coachhud.pipeline.prompt import MODE_ASK, render_prompt
    from coachhud.pipeline.runner import answer_language, channel_line_limit
    from coachhud.pipeline.store import effective_prompt

    channel, max_lines = channel_line_limit(config)
    profile = config.profile()
    # This check asks a question of one frame: it is the ask entry point, with no continuity
    # behind it, so the two blocks a coaching tick fills are empty here.
    values = {
        "game": str(profile.get("game", "") or config.active_profile),
        "profile": config.active_profile,
        "mode": MODE_ASK,
        "question": question,
        "observation": "",
        "recent": "",
        "advice_history": "",
        "learned": "",
        "context": "",
        "memory": "",
        "search": "",
        "history": "",
        "channel": channel,
        "max_lines": max_lines,
        "language": answer_language(config),
        "tools": "",
    }
    return render_prompt(
        effective_prompt(config).text,
        values,
        switches={"correction_prompts": correction_prompts_enabled(config)},
    )


def _check_frames(
    provider: object,
    config: Config,
    frames: Sequence[str | Path],
    expect: str,
) -> list[Result]:
    """Send each real frame through the coach prompt and report what came back."""
    from coachhud.capture import FileGrabber
    from coachhud.pipeline.runner import DEFAULT_QUESTION

    results: list[Result] = []
    wanted = " ".join(str(expect or "").split())
    for raw in frames:
        grabber = FileGrabber(raw)
        label = f"provider live (vision: {grabber.path.name})"
        try:
            frame = grabber.grab()
        except CaptureError as exc:
            results.append(Result(FAIL, label, str(exc)))
            continue
        question = DEFAULT_QUESTION
        started = time.monotonic()
        try:
            answer = provider.complete(
                [
                    {"role": "system", "content": coach_prompt(config, question)},
                    {"role": "user", "content": question},
                ],
                images=[frame.to_jpeg(int(config.get("capture.jpeg_quality", 80)))],
                params={
                    "max_tokens": int(config.get("provider.max_tokens", 700) or 700),
                    "temperature": 0.0,
                },
            )
        except ProviderError as exc:
            results.append(Result(FAIL, label, str(exc)))
            continue
        elapsed = time.monotonic() - started
        text = " ".join(str(answer.text or "").split())
        detail = (
            f"{frame.width}x{frame.height} read in {elapsed:.2f}s, "
            f"{answer.usage.total_tokens} tokens; answer: {text[:160] or '(empty)'}"
        )
        if not wanted:
            # No expectation means the person reads the answer instead of trusting a
            # green line: the transport works, the content is unproven.
            results.append(
                Result(WARN, label, f"{detail} — no --expect given, so nothing was asserted")
            )
        elif wanted.casefold() in text.casefold():
            results.append(Result(PASS, label, f"{detail} — contains {wanted!r}"))
        else:
            results.append(Result(FAIL, label, f"{detail} — does not contain {wanted!r}"))
    return results


def _check_live(
    config: Config,
    vision: bool,
    frames: Sequence[str | Path] = (),
    expect: str = "",
) -> list[Result]:
    provider_id = str(config.get("provider.id", "echo"))
    if provider_id == "echo":
        return [Result(SKIP, "provider live", "the echo provider is offline by design")]

    try:
        spec = get_spec(provider_id)
    except CatalogError as exc:
        return [Result(SKIP, "provider live", str(exc))]

    source = key_source(config, spec)
    if source == "missing":
        return [
            Result(
                SKIP,
                "provider live",
                f"{provider_id}: no API key in the keyring or in the provider environment "
                "variable — live checks skipped, exit 0",
            )
        ]

    try:
        from coachhud.llamacpp.runtime import LocalError, is_managed, local_provider

        provider = local_provider(config) if is_managed(config) else create_provider(config)
    except (ProviderError, LocalError) as exc:
        return [Result(FAIL, "provider live", str(exc))]

    results: list[Result] = []
    target = provider.model
    try:
        models = provider.list_models()
    except ProviderError as exc:
        results.append(Result(FAIL, "provider live (models)", str(exc)))
    else:
        found = not models or any(
            model == target or model.endswith(f"/{target}") for model in models
        )
        status = PASS if found else WARN
        detail = f"{len(models)} model(s) listed" if models else "model list not exposed"
        if models and not found:
            detail += f"; {target} is not among them"
        results.append(Result(status, "provider live (models)", detail))

    started = time.monotonic()
    try:
        completion = provider.complete(
            [{"role": "user", "content": "Reply with the single word OK."}],
            params={"max_tokens": PROBE_MAX_TOKENS, "temperature": 0.0},
        )
    except ProviderError as exc:
        results.append(Result(FAIL, "provider live (completion)", str(exc)))
    else:
        elapsed = time.monotonic() - started
        results.append(
            Result(
                PASS,
                "provider live (completion)",
                f"{completion.model or target} answered in {elapsed:.2f}s, "
                f"{completion.usage.total_tokens} tokens",
            )
        )

    if frames:
        results.extend(_check_frames(provider, config, frames, expect))
    elif vision:
        started = time.monotonic()
        try:
            frame = create_grabber(config, backend="fake").grab()
            answer = provider.complete(
                [
                    {
                        "role": "user",
                        "content": "A synthetic test frame is attached. Name its main colour in "
                        "one short sentence.",
                    }
                ],
                images=[frame.to_jpeg()],
                params={"max_tokens": VISION_PROBE_MAX_TOKENS, "temperature": 0.0},
            )
        except (CaptureError, ProviderError) as exc:
            results.append(Result(FAIL, "provider live (vision)", str(exc)))
        else:
            elapsed = time.monotonic() - started
            results.append(
                Result(
                    PASS,
                    "provider live (vision)",
                    f"{frame.width}x{frame.height} frame accepted in {elapsed:.2f}s, "
                    f"answer of {len(answer.text)} characters",
                )
            )
    return results


def run(
    config: Config,
    *,
    live: bool = False,
    vision: bool = False,
    frames: Sequence[str | Path] = (),
    expect: str = "",
    search: bool = False,
    memory: bool = False,
    mcp: bool = False,
    llamacpp: bool = False,
    stream: Callable[[str], None] = print,
) -> int:
    """Run the checks, print one line each, and return 1 when something failed."""
    effective = config.effective()
    results: list[Result] = [
        _check_python(),
        _check_runtime(),
        _check_config(config),
        _check_config_dir(),
        _check_data_dir(),
        _check_keyring(effective),
        _check_provider(effective),
        _check_budget(effective),
        _check_capture(effective),
        _check_portal(effective),
        _check_windows(effective),
        _check_probe(effective),
        _check_triggers(effective),
        _check_ocr(effective),
        _check_delivery(effective),
        _check_prompt(effective),
        _check_language(effective),
        _check_search(effective),
        _check_memory(effective),
        _check_learning(effective),
        _check_mcp(effective),
    ]

    if llamacpp:
        results.append(_check_llamacpp(effective))
        results.append(_check_local_model(effective))

    if live:
        results.extend(_check_live(effective, vision, frames, expect))
        if search:
            results.append(_check_search_live(effective))
        if memory:
            results.append(_check_memory_live(effective))
        if mcp:
            results.append(_check_mcp_live(effective))
        if llamacpp:
            results.append(_check_llamacpp_live(effective))

    stream(f"{APP_NAME} {__version__} doctor")
    for result in results:
        stream(f"{result.status:<4} {result.name}: {result.detail}")

    counts = {
        status: sum(1 for item in results if item.status == status)
        for status in (PASS, WARN, FAIL, SKIP)
    }
    stream(
        "doctor: " + ", ".join(f"{counts[status]} {status}" for status in (PASS, WARN, FAIL, SKIP))
    )
    return 1 if counts[FAIL] else 0


__all__ = ["FAIL", "PASS", "SKIP", "WARN", "Result", "run"]
