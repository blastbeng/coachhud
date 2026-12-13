"""AWS Signature Version 4, stdlib only.

Bedrock is the only AWS service CoachHUD talks to, but the signer is generic:
canonical request, string to sign, derived signing key and the Authorization
header. The derivation is checked against the key AWS documents for its own
example credentials.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
from urllib.parse import parse_qsl, quote, urlsplit

ALGORITHM = "AWS4-HMAC-SHA256"


def _sign(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def signing_key(secret_key: str, date: str, region: str, service: str) -> bytes:
    """Derive the scoped signing key for one day, region and service."""
    key = _sign(f"AWS4{secret_key}".encode(), date)
    for part in (region, service, "aws4_request"):
        key = _sign(key, part)
    return key


def canonical_request(
    method: str, url: str, headers: dict[str, str], payload: bytes
) -> tuple[str, str]:
    """Return ``(canonical request, signed headers)`` for a request."""
    split = urlsplit(url)
    query = "&".join(
        f"{quote(key, safe='-_.~')}={quote(value, safe='-_.~')}"
        for key, value in sorted(parse_qsl(split.query, keep_blank_values=True))
    )
    normalized = {key.lower(): " ".join(value.split()) for key, value in headers.items()}
    canonical_headers = "".join(f"{key}:{normalized[key]}\n" for key in sorted(normalized))
    signed_headers = ";".join(sorted(normalized))
    payload_hash = hashlib.sha256(payload).hexdigest()
    canonical = "\n".join(
        [
            method.upper(),
            quote(split.path or "/", safe="/-_.~"),
            query,
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )
    return canonical, signed_headers


def sign_headers(
    url: str,
    *,
    access_key: str,
    secret_key: str,
    region: str,
    service: str,
    payload: bytes,
    headers: dict[str, str] | None = None,
    method: str = "POST",
    timestamp: dt.datetime | None = None,
    session_token: str = "",
) -> dict[str, str]:
    """Return the headers to send, including ``Authorization`` and ``X-Amz-Date``."""
    moment = timestamp or dt.datetime.now(dt.UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.UTC)
    amz_date = moment.strftime("%Y%m%dT%H%M%SZ")
    date = moment.strftime("%Y%m%d")

    signed_input = {"host": urlsplit(url).netloc, "x-amz-date": amz_date}
    signed_input.update(headers or {})
    if session_token:
        signed_input["x-amz-security-token"] = session_token

    canonical, signed_headers = canonical_request(method, url, signed_input, payload)
    scope = f"{date}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [ALGORITHM, amz_date, scope, hashlib.sha256(canonical.encode("utf-8")).hexdigest()]
    )
    signature = hmac.new(
        signing_key(secret_key, date, region, service),
        string_to_sign.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    signed_input["Authorization"] = (
        f"{ALGORITHM} Credential={access_key}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return signed_input


__all__ = ["ALGORITHM", "canonical_request", "sign_headers", "signing_key"]
