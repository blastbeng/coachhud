"""HTTP transport shared by the family adapters.

One place decides timeouts, retries and error messages, so every provider fails
the same way: retry once on 5xx and timeouts with a little jitter, never retry a
4xx, and always tell the user what to check next.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from typing import Any

import httpx

from coachhud.providers import ProviderRequestError
from coachhud.providers.cancel import CancelToken

MAX_ERROR_DETAIL = 300


def _detail(response: httpx.Response) -> str:
    """Extract a short, printable error message from a provider response."""
    try:
        payload = response.json()
    except ValueError:
        text = response.text or ""
    else:
        if isinstance(payload, dict):
            error = payload.get("error", payload)
            if isinstance(error, dict):
                text = str(error.get("message") or error.get("code") or error)
            else:
                text = str(error)
        else:
            text = str(payload)
    text = " ".join(text.split())
    return text[:MAX_ERROR_DETAIL]


def _actionable(status: int, provider: str, detail: str) -> str:
    if status in (401, 403):
        return (
            f"{provider}: authentication failed (HTTP {status}). Check the API key: "
            f"store it in the OS keyring or set the provider's environment variable."
        )
    if status == 404:
        return (
            f"{provider}: endpoint or model not found (HTTP 404). Check provider.model "
            f"and provider.base_url. {detail}"
        )
    if status == 429:
        return (
            f"{provider}: rate limited or out of quota (HTTP 429). Wait, lower "
            f"max_tokens, or use another key. {detail}"
        )
    if 400 <= status < 500:
        return f"{provider}: request rejected (HTTP {status}). {detail}"
    return f"{provider}: server error (HTTP {status}). {detail}"


class HttpTransport:
    """Small wrapper around :mod:`httpx` with retries and typed errors."""

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        jitter: Callable[[], float] | None = None,
        cancel: CancelToken | None = None,
    ) -> None:
        self._client = client
        self._jitter = jitter or (lambda: random.uniform(0.0, 0.25))
        # One slot the pipeline fills before a request: a cancelled ask stops at the very
        # boundary of the next HTTP call instead of waiting for a timeout it does not need.
        self.cancel = cancel

    def post_json(
        self,
        url: str,
        *,
        provider: str,
        headers: dict[str, str] | None = None,
        payload: dict[str, Any],
        params: dict[str, str] | None = None,
        timeout: float = 60.0,
        retries: int = 1,
        before_send: Callable[[str, bytes], dict[str, str]] | None = None,
    ) -> tuple[dict[str, Any], int]:
        """POST JSON and return the decoded body plus the HTTP status."""
        last_error: Exception | None = None

        for attempt in range(retries + 1):
            if self.cancel is not None:
                self.cancel.raise_if_cancelled()
            request_headers = dict(headers or {})
            send_json = True
            body_bytes = b""
            if before_send is not None:
                # Signed requests hash the exact bytes, so serialise once and send them.
                body_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
                send_json = False
                request_headers = before_send(url, body_bytes)
            try:
                if self._client is not None:
                    response = self._client.post(
                        url,
                        headers=request_headers,
                        json=payload if send_json else None,
                        content=None if send_json else body_bytes,
                        params=params,
                        timeout=timeout,
                    )
                else:
                    with httpx.Client() as client:
                        response = client.post(
                            url,
                            headers=request_headers,
                            json=payload if send_json else None,
                            content=None if send_json else body_bytes,
                            params=params,
                            timeout=timeout,
                        )
            except httpx.TimeoutException as exc:
                last_error = exc
                if attempt >= retries:
                    raise ProviderRequestError(
                        f"{provider}: request timed out after {timeout:g}s; "
                        "raise provider.timeout_s or try again"
                    ) from exc
                self._sleep()
                continue
            except httpx.HTTPError as exc:
                raise ProviderRequestError(f"{provider}: network error: {exc}") from exc

            if response.status_code >= 500 and attempt < retries:
                last_error = ProviderRequestError(str(response.status_code))
                self._sleep()
                continue

            if response.status_code >= 400:
                raise ProviderRequestError(
                    _actionable(response.status_code, provider, _detail(response))
                )

            try:
                decoded = response.json()
            except ValueError as exc:
                raise ProviderRequestError(
                    f"{provider}: the response is not JSON; check base_url and chat_path"
                ) from exc
            if not isinstance(decoded, dict):
                raise ProviderRequestError(f"{provider}: unexpected response shape")
            return decoded, response.status_code

        raise ProviderRequestError(  # pragma: no cover - loop always returns or raises
            f"{provider}: request failed after {retries + 1} attempts: {last_error}"
        )

    def get_json(
        self,
        url: str,
        *,
        provider: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        """GET JSON with the same error mapping."""
        if self.cancel is not None:
            self.cancel.raise_if_cancelled()
        try:
            if self._client is not None:
                response = self._client.get(
                    url, headers=headers or {}, params=params, timeout=timeout
                )
            else:
                with httpx.Client() as client:
                    response = client.get(
                        url, headers=headers or {}, params=params, timeout=timeout
                    )
        except httpx.HTTPError as exc:
            raise ProviderRequestError(f"{provider}: network error: {exc}") from exc

        if response.status_code >= 400:
            raise ProviderRequestError(
                _actionable(response.status_code, provider, _detail(response))
            )
        try:
            decoded = response.json()
        except ValueError as exc:
            raise ProviderRequestError(f"{provider}: the response is not JSON") from exc
        return decoded if isinstance(decoded, dict) else {"data": decoded}

    def post_bytes(
        self,
        url: str,
        *,
        provider: str,
        headers: dict[str, str] | None = None,
        payload: dict[str, Any],
        params: dict[str, str] | None = None,
        timeout: float = 60.0,
        retries: int = 1,
    ) -> bytes:
        """POST JSON and return the raw body, for the endpoints that do not answer JSON.

        Speech is the one: ``/audio/speech`` answers a WAV, so the response is never
        decoded. Everything else — retry on 5xx and on timeouts, no retry on a 4xx, the
        same actionable sentence — is exactly what :meth:`post_json` does, so a speech
        failure reads like any other provider failure.
        """
        last_error: Exception | None = None

        for attempt in range(retries + 1):
            if self.cancel is not None:
                self.cancel.raise_if_cancelled()
            try:
                if self._client is not None:
                    response = self._client.post(
                        url, headers=headers, json=payload, params=params, timeout=timeout
                    )
                else:
                    with httpx.Client() as client:
                        response = client.post(
                            url, headers=headers, json=payload, params=params, timeout=timeout
                        )
            except httpx.TimeoutException as exc:
                last_error = exc
                if attempt >= retries:
                    raise ProviderRequestError(
                        f"{provider}: the request timed out after {timeout:g}s; "
                        "raise provider.timeout_s or try again"
                    ) from exc
                self._sleep()
                continue
            except httpx.HTTPError as exc:
                raise ProviderRequestError(f"{provider}: network error: {exc}") from exc

            if response.status_code >= 500 and attempt < retries:
                last_error = ProviderRequestError(str(response.status_code))
                self._sleep()
                continue

            if response.status_code >= 400:
                raise ProviderRequestError(
                    _actionable(response.status_code, provider, _detail(response))
                )
            return response.content

        raise ProviderRequestError(  # pragma: no cover - loop always returns or raises
            f"{provider}: request failed after {retries + 1} attempts: {last_error}"
        )

    def _sleep(self) -> None:
        import time

        delay = self._jitter()
        if self.cancel is not None:
            # The backoff is part of the request: a cancelled ask must not sit it out.
            self.cancel.raise_if_cancelled()
            if self.cancel.wait(delay):
                self.cancel.raise_if_cancelled()
            return
        time.sleep(delay)


__all__ = ["HttpTransport"]
