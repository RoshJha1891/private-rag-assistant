from types import SimpleNamespace

from fastapi.testclient import TestClient
import jwt

from backend import auth as auth_module
from backend.main import app


def _make_hs256_token(sub: str, email: str, secret: str) -> str:
    return jwt.encode({"sub": sub, "email": email}, secret, algorithm="HS256")


def test_health_endpoint_ok():
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert ".md" in body["supported_extensions"]
    assert ".docx" in body["supported_extensions"]


def test_auth_enforcement_and_user_isolation(tmp_path, monkeypatch):
    secret = "super-secret-test-jwt-key-123456"
    monkeypatch.setattr(auth_module, "REQUIRE_AUTH", True)
    monkeypatch.setattr(auth_module, "SUPABASE_JWT_SECRET", secret)
    auth_module._token_cache.clear()

    # Isolate ChromaDB and uploads for the API test
    import chromadb
    from chromadb.config import Settings
    from backend import rag_engine as re_mod

    chroma_dir = tmp_path / "chromadb"
    uploads_dir = tmp_path / "uploads"
    chroma_dir.mkdir(parents=True, exist_ok=True)
    uploads_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(re_mod, "UPLOADS_DIR", uploads_dir)
    monkeypatch.setattr("backend.main.UPLOADS_DIR", uploads_dir)

    test_client_db = chromadb.PersistentClient(
        path=str(chroma_dir),
        settings=Settings(anonymized_telemetry=False),
    )
    monkeypatch.setattr(re_mod.rag_engine, "chroma_client", test_client_db)
    monkeypatch.setattr(
        re_mod.rag_engine,
        "collection",
        test_client_db.get_or_create_collection(name="api_test_col"),
    )
    monkeypatch.setattr(
        re_mod.rag_engine,
        "generate_embeddings",
        lambda texts: [[0.1, 0.2, 0.3, 0.4] for _ in texts],
    )

    client = TestClient(app)

    # Unauthenticated calls must return 401 when auth is enforced
    assert client.get("/documents").status_code == 401
    assert client.post("/chat", json={"query": "hello"}).status_code == 401

    token_alice = _make_hs256_token("alice-uuid", "alice@example.com", secret)
    token_bob = _make_hs256_token("bob-uuid", "bob@example.com", secret)

    # Alice uploads a markdown file
    upload_resp = client.post(
        "/upload",
        headers={"Authorization": f"Bearer {token_alice}"},
        files={"file": ("alice_notes.md", b"# Alice Spec\n\nAlice secret project codename is Aurora-77.", "text/markdown")},
    )
    assert upload_resp.status_code == 200
    assert upload_resp.json()["filename"] == "alice_notes.md"

    # Alice sees her document; Bob sees zero documents
    docs_alice = client.get("/documents", headers={"Authorization": f"Bearer {token_alice}"}).json()
    docs_bob = client.get("/documents", headers={"Authorization": f"Bearer {token_bob}"}).json()
    assert len(docs_alice["documents"]) == 1
    assert docs_alice["documents"][0]["filename"] == "alice_notes.md"
    assert len(docs_bob["documents"]) == 0

    # Unsupported file extension returns 400
    bad_upload = client.post(
        "/upload",
        headers={"Authorization": f"Bearer {token_alice}"},
        files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
    )
    assert bad_upload.status_code == 400


def test_chat_stream_agent_route(monkeypatch):
    monkeypatch.setattr(auth_module, "REQUIRE_AUTH", False)
    monkeypatch.setattr(auth_module, "SUPABASE_URL", "")
    monkeypatch.setattr(auth_module, "SUPABASE_ANON_KEY", "")

    def fake_stream(query, history=None, user_id="local"):
        yield 'data: {"type": "status", "content": "Searching documents..."}\n\n'
        yield 'data: {"type": "sources", "sources": []}\n\n'
        yield 'data: {"type": "token", "content": "Agent streamed ok."}\n\n'
        yield 'data: {"type": "done"}\n\n'

    monkeypatch.setattr("backend.main.ai_agent.stream_execute", fake_stream)
    client = TestClient(app)

    with client.stream("POST", "/chat/stream", json={"query": "test", "use_agent": True}) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
        assert '"type": "status"' in body
        assert "Agent streamed ok." in body
