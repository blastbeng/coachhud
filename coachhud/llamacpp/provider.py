"""The ``llamacpp-managed`` provider row, resolved from a running server.

The catalog row is static data with a placeholder endpoint; the port and the API key
only exist while the managed server runs, so they come from
:class:`~coachhud.llamacpp.server.ServerState` at request time. Keeping the resolution
here means the endpoint has exactly one definition and the UI, the pipeline and
``--providers`` all see the same one.
"""

from __future__ import annotations

from dataclasses import replace

from coachhud.catalog import ProviderSpec, get_spec
from coachhud.llamacpp.server import ServerState

PROVIDER_ID = "llamacpp-managed"


def managed_spec(state: ServerState, *, vision: bool = False) -> ProviderSpec:
    """Return the managed row pointed at ``state``, with its ephemeral key.

    ``vision`` is passed in from the model manager: the capability belongs to the
    bound projector, never to the catalog file.
    """
    spec = get_spec(PROVIDER_ID)
    return replace(
        spec,
        base_url=state.base_url or spec.base_url,
        vision="yes" if vision else "no",
        notes=(
            f"{spec.notes} Running on {state.base_url or 'loopback'}; "
            f"{'vision' if vision else 'text-only'} model bound."
        ),
    )


__all__ = ["PROVIDER_ID", "managed_spec"]
