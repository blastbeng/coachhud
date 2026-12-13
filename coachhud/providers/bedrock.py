"""The ``bedrock`` family: ``POST /model/{model}/invoke`` signed with AWS SigV4.

No AWS SDK is involved. Credentials come from the standard environment variables,
the endpoint from the region, and the request body uses the Anthropic-compatible
schema that Bedrock exposes for Claude models.
"""

from __future__ import annotations

import os
import time
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import quote

from coachhud.providers import Completion, Message, ProviderConfigError
from coachhud.providers._anthropic_wire import (
    encode_messages,
    parse_response,
    split_system,
    tools_payload,
)
from coachhud.providers.awsv4 import sign_headers
from coachhud.providers.base import BaseProvider

DEFAULT_REGION = "us-east-1"
DEFAULT_CHAT_PATH = "/model/{model}/invoke"
ANTHROPIC_VERSION = "bedrock-2023-05-31"


class BedrockProvider(BaseProvider):
    """Amazon Bedrock runtime, Claude schema."""

    family = "bedrock"

    def _region(self) -> str:
        configured = str(self.config.get("provider.region", "") or "")
        return configured or self.spec.region or DEFAULT_REGION

    def _credentials(self) -> tuple[str, str, str]:
        access = os.environ.get("AWS_ACCESS_KEY_ID") or (self.api_key or "")
        secret = os.environ.get("AWS_SECRET_ACCESS_KEY", "")
        token = os.environ.get("AWS_SESSION_TOKEN", "")
        if not access or not secret:
            raise ProviderConfigError(
                f"{self.label}: Bedrock needs AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY "
                "in the environment (a session token is optional)"
            )
        return access, secret, token

    @property
    def base_url(self) -> str:
        """The Bedrock runtime endpoint for the configured region."""
        override = str(self.config.get("provider.base_url", "") or "")
        return (override or f"https://bedrock-runtime.{self._region()}.amazonaws.com").rstrip("/")

    def _url(self) -> str:
        path = self.spec.chat_path or DEFAULT_CHAT_PATH
        return self.base_url + path.format(model=quote(self.model, safe=""))

    def complete(
        self,
        messages: Sequence[Message],
        images: Sequence[bytes] | None = None,
        tools: Sequence[Any] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Completion:
        """Send one signed InvokeModel request and normalise the answer."""
        max_tokens, temperature, timeout, retries = self._limits(params)
        images = self.images_for_request(images)
        access_key, secret_key, session_token = self._credentials()
        region = self._region()

        system, conversation = split_system(messages)
        payload: dict[str, Any] = {
            "anthropic_version": ANTHROPIC_VERSION,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": encode_messages(conversation, images),
        }
        if system:
            payload["system"] = system
        if tools:
            payload["tools"] = tools_payload(tools)

        url = self._url()

        def sign(url: str, body: bytes) -> dict[str, str]:
            return sign_headers(
                url,
                access_key=access_key,
                secret_key=secret_key,
                region=region,
                service="bedrock",
                payload=body,
                headers={"content-type": "application/json", "accept": "application/json"},
                session_token=session_token,
            )

        started = time.monotonic()
        data, _status = self.transport.post_json(
            url,
            provider=self.label,
            headers={},
            payload=payload,
            timeout=timeout,
            retries=retries,
            before_send=sign,
        )
        return parse_response(
            data, label=self.label, model=self.model, latency_ms=self._elapsed_ms(started)
        )


__all__ = ["BedrockProvider"]
