"""AWS SigV4: the derivation matches the documented example, signing is stable."""

from __future__ import annotations

import datetime as dt

from coachhud.providers.awsv4 import ALGORITHM, canonical_request, sign_headers, signing_key

# The AWS documentation example credentials and their published derived key.
SECRET = "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"
DERIVED_KEY = "f4780e2d9f65fa895f9c67b32ce1baf0b0d8a43505a000a1a9e090d414db404d"
URL = "https://bedrock-runtime.us-east-1.amazonaws.com/model/example/invoke"
MOMENT = dt.datetime(2026, 2, 3, 4, 5, 6, tzinfo=dt.UTC)


def test_signing_key_matches_the_documented_derivation() -> None:
    assert signing_key(SECRET, "20120215", "us-east-1", "iam").hex() == DERIVED_KEY


def test_canonical_request_sorts_headers_and_hashes_the_payload() -> None:
    canonical, signed = canonical_request(
        "POST",
        URL,
        {"content-type": "application/json", "host": "bedrock-runtime.us-east-1.amazonaws.com"},
        b'{"a":1}',
    )
    assert signed == "content-type;host"
    lines = canonical.splitlines()
    assert lines[0] == "POST"
    assert lines[1] == "/model/example/invoke"
    assert lines[2] == ""
    assert lines[3] == "content-type:application/json"
    assert len(lines[-1]) == 64  # sha256 hex digest of the payload


def test_sign_headers_has_the_documented_shape() -> None:
    headers = sign_headers(
        URL,
        access_key="AKIDEXAMPLE",
        secret_key=SECRET,
        region="us-east-1",
        service="bedrock",
        payload=b'{"a":1}',
        headers={"content-type": "application/json"},
        timestamp=MOMENT,
    )
    assert headers["x-amz-date"] == "20260203T040506Z"
    assert headers["host"] == "bedrock-runtime.us-east-1.amazonaws.com"
    assert headers["Authorization"].startswith(
        f"{ALGORITHM} Credential=AKIDEXAMPLE/20260203/us-east-1/bedrock/aws4_request"
    )
    assert "SignedHeaders=content-type;host;x-amz-date" in headers["Authorization"]


def test_signing_is_deterministic_and_payload_sensitive() -> None:
    kwargs = {
        "access_key": "AKIDEXAMPLE",
        "secret_key": SECRET,
        "region": "us-east-1",
        "service": "bedrock",
        "timestamp": MOMENT,
    }
    first = sign_headers(URL, payload=b"one", **kwargs)["Authorization"]
    same = sign_headers(URL, payload=b"one", **kwargs)["Authorization"]
    other = sign_headers(URL, payload=b"two", **kwargs)["Authorization"]
    assert first == same
    assert first != other


def test_session_token_is_signed_when_present() -> None:
    headers = sign_headers(
        URL,
        access_key="AKIDEXAMPLE",
        secret_key=SECRET,
        region="us-east-1",
        service="bedrock",
        payload=b"{}",
        timestamp=MOMENT,
        session_token="token-value",
    )
    assert headers["x-amz-security-token"] == "token-value"
    assert "x-amz-security-token" in headers["Authorization"]
