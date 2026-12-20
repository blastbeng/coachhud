"""One cheap probe decides an unknown vision capability, once per provider and model.

The clause is explicit: ``vision: no`` is a typed error, ``unknown`` is *probed once, then
decided*. Before this module the first request that happened to carry a screenshot was the
de-facto probe — a wasted frame, a wasted turn and, on a small context window, a wasted
session. Here the probe is an 8x8 generated image, never a screenshot: it costs a handful
of tokens, it touches nothing private, and its answer is written into the configuration so
it is asked once and not per request.

The probe never *blocks* the coach on a flaky network: an error that has nothing to do
with images leaves the state ``unknown`` and is not cached, so the real request surfaces
its own typed error.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from coachhud.providers import ProviderConfigError, ProviderRequestError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.config import Config

#: The prompt the probe sends: one word, no reasoning, no language dependence beyond English
#: (the system prompt is English by contract and this is a capability check, not an answer).
PROBE_PROMPT = "Reply with the single word that names the colour of this image."

#: A reasoning model needs room to finish before its answer starts; the probe asks for one
#: word, but the budget must not cut a thinking model off before that word arrives.
PROBE_MAX_TOKENS = 256

#: Words a provider uses when it refuses an image. Lowercase, matched on the error text.
IMAGE_REFUSAL = (
    "image",
    "vision",
    "multimodal",
    "multi-modal",
    "content type",
    "unsupported content",
    "not support this type",
)


def probe_image(size: int = 8, colour: tuple[int, int, int] = (220, 30, 30)) -> bytes:
    """Return a tiny generated JPEG: the cheapest image an adapter can be asked to accept.

    JPEG on purpose, because that is the media type the coaching loop sends and the one the
    adapters label a frame with: a probe with a different format would test a path the
    product never uses.
    """
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (size, size), colour).save(buffer, format="JPEG", quality=50)
    return buffer.getvalue()


def vision_key(provider_id: str, model: str) -> str:
    """Return the cache key: one entry per provider *and* model, never per provider alone."""
    return f"{provider_id}:{model}"


def cached_vision(config: Config, key: str) -> str:
    """Return ``yes``/``no`` from the remembered probe results, ``unknown`` when absent."""
    table = config.get("provider.vision_probed", {}) or {}
    if not isinstance(table, dict):
        return "unknown"
    state = str(table.get(key, "") or "")
    return state if state in ("yes", "no") else "unknown"


def remember_vision(config: Config, key: str, state: str) -> None:
    """Store one probe result, keeping every other entry, so the next session asks nothing."""
    if state not in ("yes", "no"):
        return
    table = dict(config.get("provider.vision_probed", {}) or {})
    if table.get(key) == state:
        return
    table[key] = state
    config.set("provider.vision_probed", table)


def _refuses_images(message: str) -> bool:
    """Return True when an error says the *images* were the problem, not the request."""
    lowered = message.lower()
    return any(word in lowered for word in IMAGE_REFUSAL)


def probe_vision(provider: object) -> tuple[str, str]:
    """Ask a provider once whether it accepts images; return ``(state, detail)``.

    Success means ``yes``: the adapter accepted the image block and answered. A request
    error that names images means ``no``. Anything else — a missing key, a timeout, a 404 —
    is ``unknown``, so a broken network can never be reported as a text-only model.
    """
    complete = getattr(provider, "complete", None)
    if complete is None:  # pragma: no cover - a Provider without complete is not a provider
        return "unknown", "the provider has no complete() to probe"
    try:
        complete(
            [{"role": "user", "content": PROBE_PROMPT}],
            images=[probe_image()],
            params={"max_tokens": PROBE_MAX_TOKENS, "temperature": 0.0},
        )
    except ProviderConfigError as exc:
        return "unknown", str(exc)
    except ProviderRequestError as exc:
        if _refuses_images(str(exc)):
            return "no", str(exc)
        return "unknown", str(exc)
    except Exception as exc:  # a provider that raises something else is not a verdict
        return "unknown", f"{type(exc).__name__}: {exc}"
    return "yes", ""


def ensure_vision(config: Config, provider: object) -> str:
    """Resolve an unknown capability at activation; refuse a model that cannot see.

    ``yes`` and ``no`` are decided by the catalog or by the remembered probe and return at
    once. ``unknown`` is probed here, once, and the result is remembered. A model that
    cannot accept images is a :class:`ProviderConfigError`, exactly like one the catalog
    declares as ``no``: vision is required in this product, not a preference.
    """
    capabilities = getattr(provider, "capabilities", None)
    state = str(getattr(capabilities, "vision", "unknown") or "unknown")
    if state == "no":
        raise _vision_error(provider)
    if state == "yes":
        return state

    key = vision_key(str(getattr(provider, "id", "")), str(getattr(provider, "model", "")))
    state = cached_vision(config, key)
    if state == "unknown":
        state, _detail = probe_vision(provider)
        remember_vision(config, key, state)
    if state == "no":
        raise _vision_error(provider)
    return state


def _vision_error(provider: object) -> ProviderConfigError:
    """Return the actionable error an unusable model deserves, through its own wording."""
    vision_error = getattr(provider, "vision_error", None)
    if callable(vision_error):
        return ProviderConfigError(str(vision_error()))
    label = getattr(provider, "label", None) or getattr(provider, "id", "provider")
    model = getattr(provider, "model", "?")
    return ProviderConfigError(
        f"{label} model {model!r} cannot accept images, and CoachHUD coaches from the "
        "screen. Choose a vision model for this provider, or switch to a provider that has one."
    )


__all__ = [
    "IMAGE_REFUSAL",
    "PROBE_PROMPT",
    "cached_vision",
    "ensure_vision",
    "probe_image",
    "probe_vision",
    "remember_vision",
    "vision_key",
]
