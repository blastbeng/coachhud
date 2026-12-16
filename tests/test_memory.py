"""Shared memory, offline: store rules, embeddings, both backends, export/import.

No test touches the network. Chroma is a :class:`httpx.MockTransport` that speaks
the v1 shapes the backend sends, and the SQLite file lives in ``tmp_path``. The
clock is a hand-advanced object, so TTL, ages and dedupe stay deterministic.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from coachhud.config import Config
from coachhud.memory import (
    ChromaMemory,
    HashingEmbedder,
    MemoryError,
    MemoryStore,
    MemoryUnavailable,
    ProviderEmbedder,
    SQLiteMemory,
    age_label,
    build_backend,
    build_embedder,
    content_hash,
    memory_enabled,
    normalise_text,
    parse_weights,
    read_stats,
    resolve_collection,
)
from coachhud.memory.base import MemoryRecord
from coachhud.providers import Capabilities


class Clock:
    """A wall clock the test advances by hand."""

    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_config(tmp_path: Path, **memory: object) -> Config:
    config = Config.defaults()
    config.set("memory.db_path", str(tmp_path / "memory.db"))
    config.data["memory"].update(memory)
    config.require_valid()
    return config


def make_store(tmp_path: Path, clock: Clock | None = None, **memory: object) -> MemoryStore:
    return MemoryStore(make_config(tmp_path, **memory), clock=clock or Clock())


# ------------------------------------------------------------------ pure helpers
def test_normalise_and_hash_ignore_case_and_spacing() -> None:
    assert normalise_text("  a   b\n c ") == "a b c"
    assert content_hash("Healing potion") == content_hash(" healing   POTION ")


def test_parse_weights_skips_junk_and_clamps() -> None:
    weights = parse_weights(
        ["global=1.5", "profile=abc", "=2", "session=-1", "profile:aeldari=0.25"]
    )
    assert weights == {"global": 1.5, "session": 0.0, "profile:aeldari": 0.25}


def test_resolve_collection_expands_the_game_alias() -> None:
    assert resolve_collection("game", "work") == "game:work"
    assert resolve_collection("", "work") == "game:work"
    assert resolve_collection("global", "work") == "global"


def test_the_legacy_profile_alias_now_names_the_game_collection() -> None:
    assert resolve_collection("profile", "work") == "game:work"
    assert resolve_collection("profile", "work", "poe2") == "game:poe2"


def test_age_label_steps_through_the_units() -> None:
    assert age_label(10) == "just now"
    assert age_label(600) == "10 min ago"
    assert age_label(7200) == "2 h ago"
    assert age_label(86_400 * 3) == "3 d ago"
    assert age_label(86_400 * 120) == "4 months ago"


def test_hashing_embedder_is_deterministic_and_normalised() -> None:
    embedder = HashingEmbedder(dim=64)
    first = embedder.embed(["the alpha opener"])[0]
    second = embedder.embed(["the alpha opener"])[0]
    other = embedder.embed(["a completely different sentence"])[0]
    assert first == second
    assert len(first) == 64
    assert first != other
    assert abs(sum(value * value for value in first) - 1.0) < 1e-9
    assert "64" in embedder.identify()


def test_hashing_embedder_handles_the_empty_string() -> None:
    vector = HashingEmbedder(dim=32).embed([""])[0]
    assert vector == [0.0] * 32


class FakeProvider:
    """A provider whose embeddings are as deterministic as the test needs."""

    id = "fake"
    model = "fake-embed"

    def __init__(self, vectors: list[list[float]] | None = None, *, embeddings: str = "yes"):
        self.vectors = vectors if vectors is not None else [[0.1, 0.2]]
        self.capabilities = Capabilities(vision="no", embeddings=embeddings)
        self.calls: list[tuple[list[str], str | None]] = []

    def embed(self, texts, model=None):
        self.calls.append((list(texts), model))
        return self.vectors


def test_provider_embedder_uses_the_provider_and_its_model() -> None:
    provider = FakeProvider([[1.0, 0.0], [0.0, 1.0]])
    embedder = ProviderEmbedder(provider, model="embed-small")
    assert embedder.embed(["a", "b"]) == [[1.0, 0.0], [0.0, 1.0]]
    assert provider.calls == [(["a", "b"], "embed-small")]
    assert "fake" in embedder.identify()


def test_provider_embedder_refuses_a_capability_gap() -> None:
    with pytest.raises(MemoryUnavailable, match="does not declare embeddings"):
        ProviderEmbedder(FakeProvider(embeddings="no"))


def test_provider_embedder_rejects_a_count_mismatch() -> None:
    embedder = ProviderEmbedder(FakeProvider([[1.0, 0.0]]))
    with pytest.raises(MemoryUnavailable, match="1 embeddings for 2 texts"):
        embedder.embed(["a", "b"])


def test_build_embedder_defaults_to_local(tmp_path: Path) -> None:
    assert isinstance(build_embedder(make_config(tmp_path)), HashingEmbedder)


def test_build_embedder_provider_mode_uses_the_configured_provider(tmp_path: Path) -> None:
    config = make_config(tmp_path, embeddings="provider", embeddings_model="embed-3")
    with pytest.raises(MemoryUnavailable, match="does not declare embeddings"):
        build_embedder(config)  # the echo provider declares no embeddings


def test_memory_enabled_follows_safe_mode(tmp_path: Path) -> None:
    config = make_config(tmp_path, enabled=True)
    assert memory_enabled(config)
    config.set("app.safe_mode", True)
    assert not memory_enabled(config.effective())


# ------------------------------------------------------------------- sqlite store
def test_remember_recall_and_forget_round_trip(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    entry = store.remember("the alpha opener beats the beta wall")
    assert entry.collection == "game:default"
    hits = store.recall("which opener beats the beta wall")
    assert hits and hits[0].entry.text == entry.text
    assert 0.0 < hits[0].score <= 1.0
    assert store.count() == 1
    assert store.forget(entry.id) == 1
    assert store.count() == 0


def test_the_same_text_is_stored_once_and_refreshed(tmp_path: Path) -> None:
    clock = Clock()
    store = make_store(tmp_path, clock)
    first = store.remember("hold the high ground")
    clock.advance(3600)
    again = store.remember("  Hold   the high ground ")
    assert again.id == first.id
    assert store.count() == 1
    assert again.updated_at > first.updated_at


def test_dedupe_can_be_turned_off(tmp_path: Path) -> None:
    store = make_store(tmp_path, dedupe=False)
    store.remember("same note")
    store.remember("same note")
    assert store.count() == 2


def test_minimum_similarity_filters_hits(tmp_path: Path) -> None:
    store = make_store(tmp_path, min_similarity=0.95)
    store.remember("completely unrelated words about weather")
    assert store.recall("the alpha opener") == []


def test_redaction_runs_before_the_write(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    fake_key = "sk-" + "b" * 20
    home = "/" + "home" + "/" + "alice" + "/notes"
    entry = store.remember(f"key {fake_key} mail someone@example.com from {home}")
    assert fake_key not in entry.text
    assert "someone@example.com" not in entry.text
    assert home.split("/notes")[0] not in entry.text
    assert "<redacted>" in entry.text


def test_ttl_drops_old_memories_on_the_next_write(tmp_path: Path) -> None:
    clock = Clock()
    store = make_store(tmp_path, clock, ttl_days=1)
    store.remember("yesterday's note")
    clock.advance(86_400 * 2)
    store.remember("today's note")
    texts = [entry.text for entry in store.entries()]
    assert texts == ["today's note"]


def test_an_unconfirmed_ttl_counts_but_never_deletes(tmp_path: Path) -> None:
    clock = Clock()
    store = make_store(tmp_path, clock, ttl_days=30, ttl_confirmed=False)
    store.remember("a month-old note")
    clock.advance(86_400 * 40)
    store.remember("today's note")
    # Nothing was removed, and the count says exactly what confirming would delete.
    assert store.count() == 2
    assert store.pending_expiry() == 1
    removed = store.apply_expiry()
    assert removed == 1
    assert [entry.text for entry in store.entries()] == ["today's note"]
    assert store.pending_expiry() == 0


def test_a_confirmed_ttl_expires_on_the_next_write(tmp_path: Path) -> None:
    clock = Clock()
    store = make_store(tmp_path, clock, ttl_days=30)
    store.remember("a month-old note")
    clock.advance(86_400 * 40)
    store.remember("today's note")
    assert [entry.text for entry in store.entries()] == ["today's note"]


def test_a_ttl_of_zero_counts_nothing(tmp_path: Path) -> None:
    clock = Clock()
    store = make_store(tmp_path, clock, ttl_days=0)
    store.remember("an old note")
    clock.advance(86_400 * 400)
    assert store.pending_expiry() == 0
    assert store.apply_expiry() == 0
    assert store.count() == 1


def test_eviction_keeps_the_newest_entries(tmp_path: Path) -> None:
    clock = Clock()
    store = make_store(tmp_path, clock, max_entries=10)
    for index in range(13):
        store.remember(f"note number {index}")
        clock.advance(60)
    assert store.count() == 10
    texts = [entry.text for entry in store.entries(limit=20)]
    assert "note number 0" not in texts
    assert "note number 12" in texts


def test_weights_can_remove_a_collection_from_the_ranking(tmp_path: Path) -> None:
    store = make_store(tmp_path, collections=["global", "game"], weights=["global=0"])
    store.remember("the alpha opener", collection="global")
    hits = store.recall("the alpha opener")
    assert hits == []
    store.remember("the alpha opener", collection="game")
    hits = store.recall("the alpha opener")
    assert [hit.entry.collection for hit in hits] == ["game:default"]


def test_recall_only_reads_the_selected_collections(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.remember("global note about the opener", collection="global")
    store.remember("session note about the opener", collection="session")
    hits = store.recall("opener", collections=["session"])
    # The session alias means *this* sitting, which is the collection advice is written
    # to; it is never a bare collection named "session".
    assert [hit.entry.collection for hit in hits] == [store.session_collection()]


def test_the_prompt_rendering_carries_collection_and_age(tmp_path: Path) -> None:
    clock = Clock()
    store = make_store(tmp_path, clock)
    store.remember("the alpha opener", collection="global")
    clock.advance(7200)
    hits = store.recall("alpha opener")
    line = store.render(hits)
    assert line.startswith("- [global, 2 h ago] the alpha opener")


def test_entries_can_be_limited_and_filtered(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    for index in range(4):
        store.remember(f"note {index}", collection="global")
    store.remember("profile note")
    assert len(store.entries("global", limit=2)) == 2
    assert next(entry.text for entry in store.entries("global", limit=10)) == "note 3"


def test_forget_a_collection_leaves_the_others(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.remember("global note", collection="global")
    store.remember("profile note")
    assert store.forget(collection="global") == 1
    assert store.count() == 1


def test_export_and_import_round_trip(tmp_path: Path) -> None:
    source = make_store(tmp_path / "a")
    source.remember("the alpha opener", collection="global")
    payload = source.export()
    assert payload["version"] == 1
    assert "embedding" not in json.dumps(payload)

    target = make_store(tmp_path / "b")
    imported, skipped = target.import_(payload)
    assert (imported, skipped) == (1, 0)
    assert target.recall("alpha opener", collections=["global"])[0].entry.text == "the alpha opener"

    assert target.import_(payload) == (0, 1)


def test_import_rejects_a_file_without_entries(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    with pytest.raises(MemoryError, match="no 'entries' list"):
        store.import_({"version": 1})


def test_an_empty_memory_is_refused(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    with pytest.raises(MemoryError, match="nothing to remember"):
        store.remember("   \n  ")


def test_stats_describe_the_store(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.remember("the alpha opener")
    stats = store.stats()
    assert stats.backend == "sqlite"
    assert stats.entries == 1
    assert "game:default" in stats.collections
    assert "local hashing" in stats.embedder
    assert "sqlite" in stats.describe()
    assert stats.size_bytes > 0


def test_python_ranking_is_used_when_the_extension_is_absent(tmp_path: Path) -> None:
    backend = SQLiteMemory(tmp_path / "memory.db", vector_search=False)
    assert backend.has_vectors is False
    store = MemoryStore(make_config(tmp_path), backend=backend)
    store.remember("the alpha opener beats the beta wall")
    hits = store.recall("beta wall")
    assert hits and hits[0].score > 0.2


def test_read_stats_does_not_create_a_database(tmp_path: Path) -> None:
    path = tmp_path / "missing.db"
    assert read_stats(path) == {"entries": 0, "size_bytes": 0}
    assert not path.exists()


def test_read_stats_reports_a_database_it_cannot_read(tmp_path: Path) -> None:
    # A file that exists but is not a database must not read as "empty": the caller has to
    # be able to tell a healthy zero from a broken store.
    path = tmp_path / "memory.db"
    path.write_bytes(b"\x00 this is not a sqlite database")
    with pytest.raises(MemoryError) as caught:
        read_stats(path)
    assert "memory.db" in str(caught.value)


def test_read_stats_treats_an_empty_file_as_empty(tmp_path: Path) -> None:
    # A zero-byte file is a database whose schema was never created: empty, not broken.
    path = tmp_path / "memory.db"
    path.write_bytes(b"")
    assert read_stats(path) == {"entries": 0, "size_bytes": 0}


def test_sqlite_record_search_respects_the_dimension(tmp_path: Path) -> None:
    backend = SQLiteMemory(tmp_path / "memory.db")
    backend.upsert(
        MemoryRecord(
            id="one",
            collection="global",
            text="short vector",
            created_at=1.0,
            updated_at=1.0,
            digest="d1",
            embedding=(1.0, 0.0),
        )
    )
    assert backend.search(["global"], [1.0, 0.0, 0.0], 5) == []
    assert len(backend.search(["global"], [1.0, 0.0], 5)) == 1
    backend.close()


# ------------------------------------------------------------------------- chroma
def _matches(metadata: dict, where: dict | None) -> bool:
    """Evaluate the small subset of the Chroma ``where`` language the backend sends."""
    if not where:
        return True
    if "$and" in where:
        return all(_matches(metadata, clause) for clause in where["$and"])
    for key, expected in where.items():
        if isinstance(expected, dict) and "$in" in expected:
            if metadata.get(key) not in expected["$in"]:
                return False
        elif metadata.get(key) != expected:
            return False
    return True


def fake_chroma(seen: list[dict], *, distance: float = 0.1) -> tuple[httpx.Client, dict]:
    state: dict = {"created": False, "documents": {}, "metadatas": {}}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        seen.append(
            {
                "method": request.method,
                "path": path,
                "body": body,
                "query": request.url.query.decode(),
            }
        )
        if request.method == "GET" and path == "/api/v1/collections/coachhud":
            if not state["created"]:
                return httpx.Response(404, json={"error": "not found"})
            return httpx.Response(200, json={"id": "col-1", "name": "coachhud"})
        if request.method == "POST" and path == "/api/v1/collections":
            state["created"] = True
            return httpx.Response(200, json={"id": "col-1", "name": "coachhud"})
        if path.endswith("/upsert"):
            for identifier, document, metadata in zip(
                body["ids"], body["documents"], body["metadatas"], strict=False
            ):
                state["documents"][identifier] = document
                state["metadatas"][identifier] = metadata
            return httpx.Response(200, json={})
        if path.endswith("/query"):
            ids = [
                i for i in state["documents"] if _matches(state["metadatas"][i], body.get("where"))
            ]
            ids = ids[: body.get("n_results", 1)]
            return httpx.Response(
                200,
                json={
                    "ids": [ids],
                    "documents": [[state["documents"][i] for i in ids]],
                    "metadatas": [[state["metadatas"][i] for i in ids]],
                    "distances": [[distance for _ in ids]],
                },
            )
        if path.endswith("/get"):
            ids = list(state["documents"])
            if body.get("ids"):
                ids = [i for i in body["ids"] if i in state["documents"]]
            else:
                ids = [i for i in ids if _matches(state["metadatas"][i], body.get("where"))]
            return httpx.Response(
                200,
                json={
                    "ids": ids,
                    "documents": [state["documents"][i] for i in ids],
                    "metadatas": [state["metadatas"][i] for i in ids],
                },
            )
        if path.endswith("/update"):
            for identifier, metadata in zip(body["ids"], body["metadatas"], strict=False):
                state["metadatas"][identifier] = metadata
            return httpx.Response(200, json={})
        if path.endswith("/delete"):
            for identifier in body.get("ids", []):
                state["documents"].pop(identifier, None)
                state["metadatas"].pop(identifier, None)
            return httpx.Response(200, json={})
        if path.endswith("/count"):
            return httpx.Response(200, json=len(state["documents"]))
        return httpx.Response(404, json={"error": f"unhandled {request.method} {path}"})

    return httpx.Client(transport=httpx.MockTransport(handler)), state


def test_chroma_requires_an_endpoint() -> None:
    with pytest.raises(MemoryUnavailable, match="no endpoint is set"):
        ChromaMemory("")


def test_chroma_backend_creates_the_collection_and_queries_it() -> None:
    seen: list[dict] = []
    client, _state = fake_chroma(seen)
    backend = ChromaMemory("http://chroma.test:8000", client=client)
    store = MemoryStore(make_config(Path("/tmp")), backend=backend)

    store.remember("the alpha opener beats the beta wall")
    hits = store.recall("alpha opener")

    assert seen[0]["path"] == "/api/v1/collections/coachhud"
    assert seen[1]["method"] == "POST" and seen[1]["path"] == "/api/v1/collections"
    assert any(item["path"].endswith("/upsert") for item in seen)
    upsert = next(item for item in seen if item["path"].endswith("/upsert"))
    assert upsert["body"]["metadatas"][0]["collection"] == "game:default"
    assert upsert["body"]["embeddings"][0]

    query = next(item for item in seen if item["path"].endswith("/query"))
    # The sitting and the game are always recalled alongside the configured ones.
    assert query["body"]["where"] == {"collection": {"$in": store.collections()}}
    assert "tenant=default_tenant" in seen[0]["query"]
    assert [hit.entry.text for hit in hits] == ["the alpha opener beats the beta wall"]
    assert hits[0].score == pytest.approx(0.9)


def test_chroma_delete_all_removes_every_entry() -> None:
    seen: list[dict] = []
    client, state = fake_chroma(seen)
    store = MemoryStore(make_config(Path("/tmp")), backend=ChromaMemory("http://x", client=client))
    store.remember("one", collection="global")
    store.remember("two", collection="global")
    assert len(state["documents"]) == 2
    assert store.forget() == 2
    assert state["documents"] == {}


def test_chroma_unreachable_is_a_typed_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = ChromaMemory("http://chroma.test:8000", client=client)
    with pytest.raises(MemoryUnavailable, match="unreachable"):
        backend.count()


def test_chroma_http_error_names_the_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = ChromaMemory("http://chroma.test:8000", client=client)
    with pytest.raises(MemoryUnavailable, match="HTTP 500"):
        backend.count()


def test_build_backend_chroma_reads_the_environment(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("COACH_CHROMA_URL", "http://chroma.test:8000")
    config = make_config(tmp_path, backend="chroma")
    backend = build_backend(config)
    assert isinstance(backend, ChromaMemory)
    assert backend.url == "http://chroma.test:8000"
    backend.close()


def test_build_backend_chroma_without_a_url_fails(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("COACH_CHROMA_URL", raising=False)
    with pytest.raises(MemoryUnavailable, match="no endpoint is set"):
        build_backend(make_config(tmp_path, backend="chroma"))


# ------------------------------------------------- the coach learns, per game and per run
def test_the_session_and_the_game_are_always_recalled_first(tmp_path) -> None:
    store = MemoryStore(make_config(tmp_path), game="Path of Exile 2", session_id="s1")
    assert store.session_collection() == "session:default:s1"
    # The namespace is the profile id, not the game's display name.
    assert store.game_collection() == "game:default"
    collections = store.collections()
    assert collections[:2] == ["session:default:s1", "game:default"]
    assert "global" in collections


def test_the_game_collection_falls_back_to_the_profile_name(tmp_path) -> None:
    store = MemoryStore(make_config(tmp_path), session_id="s1")
    assert store.game_name() == "default"
    assert store.game_collection() == "game:default"


def test_two_profiles_of_one_title_never_share_a_collection(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("profiles.melee.game", "Path of Exile 2")
    config.set("profiles.caster.game", "Path of Exile 2")
    melee = MemoryStore(config, session_id="s1")
    melee.remember_teaching("those four minions are mine")
    config.activate_profile("caster")
    caster = MemoryStore(config, session_id="s1")
    assert melee.game_collection() == "game:default"
    assert caster.game_collection() == "game:caster"
    # The correction made in one profile is not a fact of the other one.
    assert caster.teachings() == []
    melee.close()
    caster.close()


def test_a_lesson_lives_in_the_game_collection_and_survives_a_new_run(tmp_path) -> None:
    first = MemoryStore(make_config(tmp_path), game="Path of Exile 2", session_id="s1")
    entry = first.remember_teaching("the four small creatures around me are my minions")
    assert entry.collection == "game:default"
    assert entry.meta["kind"] == "teaching"
    assert "my minions" in entry.text
    assert entry.text.startswith("The player told you, about Path of Exile 2:")
    first.close()

    # A new run has a new session id — the lesson is still there, the advice is not.
    second = MemoryStore(make_config(tmp_path), game="Path of Exile 2", session_id="s2")
    lessons = second.teachings()
    assert [hit.entry.text for hit in lessons] == [entry.text]
    assert second.recall("what should I do now?") == [] or all(
        "minions" not in hit.entry.text for hit in second.recall("what should I do now?")
    )
    second.close()


def test_a_lesson_is_returned_even_when_the_question_shares_no_words(tmp_path) -> None:
    store = MemoryStore(make_config(tmp_path), game="Path of Exile 2", session_id="s1")
    store.remember_teaching("those four minions are mine")
    # The similarity floor would drop it: the lesson bypasses it on purpose.
    taught = store.teachings()
    assert taught and taught[0].entry.text.endswith("those four minions are mine")
    hit = taught[0]
    assert hit.score == 1.0


def test_an_empty_lesson_is_refused(tmp_path) -> None:
    store = MemoryStore(make_config(tmp_path), game="Path of Exile 2", session_id="s1")
    with pytest.raises(MemoryError):
        store.remember_teaching("   ")


def test_autocapture_advice_stays_in_the_sitting(tmp_path) -> None:
    store = MemoryStore(make_config(tmp_path), game="Path of Exile 2", session_id="s1")
    store.remember("Q: what now?\nA: take the left corridor", collection=store.session_collection())
    assert store.entries("session:default:s1")
    assert store.entries("game:default") == []
