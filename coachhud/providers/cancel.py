"""Stopping a request that is already running.

The interface needs one control that ends an ask the player no longer wants: a slow
CPU-only generation, a provider that hangs until its timeout, a tool round that is
clearly going nowhere. Cancellation is a one-way flag the request watches at every
boundary the app owns — before the capture, before each model request, before and
during an in-flight MCP tool call, before delivery and before the memory write — so a cancelled ask never leaves
half an answer in the panel, never speaks it and never remembers it.

The flag lives here, next to the transport that reads it, because both the pipeline and
the family adapters need it and neither may import the other.
"""

from __future__ import annotations

import threading


class RequestCancelled(Exception):
    """The request was cancelled on purpose; it is not a failure of the provider."""


class CancelToken:
    """A one-way flag: the interface sets it, the request reads it.

    One token per :class:`coachhud.pipeline.Pipeline`, cleared at the start of every ask.
    Clearing before each request means the token a caller kept from a previous ask is
    still the live one, and a stale ``cancel()`` cannot kill the next request.
    """

    def __init__(self) -> None:
        self._event = threading.Event()

    @property
    def cancelled(self) -> bool:
        """Return True once someone asked this request to stop."""
        return self._event.is_set()

    def cancel(self) -> None:
        """Ask the running request to stop at its next boundary."""
        self._event.set()

    def clear(self) -> None:
        """Arm the token again for the next request."""
        self._event.clear()

    def raise_if_cancelled(self) -> None:
        """Raise :class:`RequestCancelled` when the flag is set."""
        if self._event.is_set():
            raise RequestCancelled("the request was cancelled")

    def wait(self, timeout: float) -> bool:
        """Sleep up to ``timeout`` seconds, returning early when the flag is set."""
        return self._event.wait(timeout)


__all__ = ["CancelToken", "RequestCancelled"]
