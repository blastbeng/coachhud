"""API key resolution: keyring, then environment, then opt-in plaintext."""

from __future__ import annotations

from coachhud.catalog import get_spec
from coachhud.config import Config
from coachhud.providers import keys


class FakeKeyring:
    def __init__(self, stored: dict[str, str] | None = None) -> None:
        self.stored = stored or {}

    def get_password(self, service: str, name: str) -> str | None:
        return self.stored.get(f"{service}:{name}")

    def set_password(self, service: str, name: str, value: str) -> None:
        self.stored[f"{service}:{name}"] = value

    def delete_password(self, service: str, name: str) -> None:
        self.stored.pop(f"{service}:{name}", None)


def _config(storage: str = "keyring", plaintext: str = "") -> Config:
    config = Config.defaults()
    config.data["provider"]["id"] = "openai"
    config.data["provider"]["api_key_storage"] = storage
    config.data["provider"]["api_key"] = plaintext
    return config


def test_keyring_wins(monkeypatch) -> None:
    fake = FakeKeyring({"coachhud:openai": "from-keyring"})
    monkeypatch.setattr(keys, "_keyring", lambda: fake)
    monkeypatch.setenv("OPENAI_API_KEY", "from-env")
    config = _config(plaintext="from-plaintext")
    assert keys.resolve_api_key(config, get_spec("openai")) == "from-keyring"
    assert keys.key_source(config, get_spec("openai")) == "keyring"


def test_environment_is_the_fallback(monkeypatch) -> None:
    monkeypatch.setattr(keys, "_keyring", lambda: FakeKeyring())
    monkeypatch.setenv("OPENAI_API_KEY", "from-env")
    config = _config(plaintext="from-plaintext")
    assert keys.resolve_api_key(config, get_spec("openai")) == "from-env"
    assert keys.key_source(config, get_spec("openai")) == "env:OPENAI_API_KEY"


def test_plaintext_is_the_last_resort(monkeypatch) -> None:
    monkeypatch.setattr(keys, "_keyring", lambda: FakeKeyring())
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    config = _config(plaintext="from-plaintext")
    assert keys.resolve_api_key(config, get_spec("openai")) == "from-plaintext"
    assert keys.key_source(config, get_spec("openai")) == "plaintext"


def test_storage_env_skips_the_keyring(monkeypatch) -> None:
    fake = FakeKeyring({"coachhud:openai": "from-keyring"})
    monkeypatch.setattr(keys, "_keyring", lambda: fake)
    monkeypatch.setenv("OPENAI_API_KEY", "from-env")
    config = _config(storage="env", plaintext="from-plaintext")
    assert keys.resolve_api_key(config, get_spec("openai")) == "from-env"


def test_missing_key_is_reported(monkeypatch) -> None:
    monkeypatch.setattr(keys, "_keyring", lambda: FakeKeyring())
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    config = _config()
    assert keys.resolve_api_key(config, get_spec("openai")) is None
    assert keys.key_source(config, get_spec("openai")) == "missing"


def test_store_and_forget_round_trip(monkeypatch) -> None:
    fake = FakeKeyring()
    monkeypatch.setattr(keys, "_keyring", lambda: fake)
    keys.store_api_key("openai", "secret-value")
    assert fake.stored == {"coachhud:openai": "secret-value"}
    keys.forget_api_key("openai")
    assert fake.stored == {}


def test_no_keyring_backend_refuses_to_store(monkeypatch) -> None:
    monkeypatch.setattr(keys, "_keyring", lambda: None)
    try:
        keys.store_api_key("openai", "x")
    except RuntimeError as exc:
        assert "keyring" in str(exc)
    else:  # pragma: no cover - the call must raise
        raise AssertionError("storing without a keyring must fail")


def test_a_provider_that_needs_no_key_is_reported_as_not_required(monkeypatch) -> None:
    monkeypatch.setattr(keys, "_keyring", lambda: FakeKeyring())
    monkeypatch.delenv("COACH_API_KEY", raising=False)
    config = _config()
    assert keys.key_required(get_spec("llamacpp-managed")) is False
    assert keys.key_source(config, get_spec("llamacpp-managed")) == "not required"
    assert keys.key_source(config, get_spec("llamacpp")) == "not required"
    assert keys.key_required(get_spec("openai")) is True
