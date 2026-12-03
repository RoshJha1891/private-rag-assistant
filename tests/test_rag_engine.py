import hashlib
from pathlib import Path

import chromadb
from chromadb.config import Settings
import docx
from reportlab.pdfgen import canvas

from backend.rag_engine import RAGEngine


def _fake_embed(texts):
    """Deterministic lightweight 8-dim embedding for offline unit tests."""
    vectors = []
    for text in texts:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        vectors.append([b / 255.0 for b in digest[:8]])
    return vectors


def _make_isolated_engine(tmp_path, monkeypatch):
    chroma_dir = tmp_path / "chromadb"
    uploads_dir = tmp_path / "uploads"
    chroma_dir.mkdir(parents=True, exist_ok=True)
    uploads_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr("backend.rag_engine.CHROMA_DIR", chroma_dir)
    monkeypatch.setattr("backend.rag_engine.UPLOADS_DIR", uploads_dir)

    engine = RAGEngine.__new__(RAGEngine)
    engine.chroma_client = chromadb.PersistentClient(
        path=str(chroma_dir),
        settings=Settings(anonymized_telemetry=False),
    )
    engine.collection = engine.chroma_client.get_or_create_collection(name="test_collection")
    monkeypatch.setattr(engine, "generate_embeddings", _fake_embed)
    return engine, uploads_dir


def test_word_aligned_chunk_overlap(tmp_path, monkeypatch):
    engine, _ = _make_isolated_engine(tmp_path, monkeypatch)
    long_sentence = " ".join([f"token{i}" for i in range(120)])
    chunks = engine.split_text_into_chunks(
        [{"text": long_sentence, "page": 1, "source": "sample.txt"}],
        chunk_size=120,
        chunk_overlap=30,
    )
    assert len(chunks) >= 3
    for chunk in chunks[1:]:
        first_word = chunk["text"].split()[0]
        assert first_word.startswith("token")


def test_multiformat_extraction_and_hybrid_search_isolation(tmp_path, monkeypatch):
    engine, uploads_dir = _make_isolated_engine(tmp_path, monkeypatch)

    # 1. TXT file for user_a
    txt_file = uploads_dir / "notes.txt"
    txt_file.write_text(
        "Error code ERR-9042 indicates DynamoDB throughput throttling during batch writes.\n\n"
        "Use exponential backoff with jitter to recover cleanly.",
        encoding="utf-8",
    )
    res_a1 = engine.ingest_document(txt_file, user_id="user_a")
    assert res_a1["chunks_created"] >= 1

    # 2. CSV file for user_a
    csv_file = uploads_dir / "pricing.csv"
    csv_file.write_text("Service,HourlyCost\nRDS-Postgres,0.125\nElastiCache,0.068\n", encoding="utf-8")
    res_a2 = engine.ingest_document(csv_file, user_id="user_a")
    assert res_a2["chunks_created"] >= 1

    # 3. DOCX file for user_b
    docx_file = uploads_dir / "secret_b.docx"
    doc = docx.Document()
    doc.add_paragraph("Project Falcon launch budget is $990,000 approved by User B.")
    doc.save(str(docx_file))
    engine.ingest_document(docx_file, user_id="user_b")

    # 4. PDF file for user_b
    pdf_file = uploads_dir / "guide_b.pdf"
    c = canvas.Canvas(str(pdf_file))
    c.drawString(72, 720, "Confidential User B guide covering Kubernetes ingress rules.")
    c.save()
    engine.ingest_document(pdf_file, user_id="user_b")

    # Hybrid search exact error code match for user_a
    hits_a = engine.similarity_search("ERR-9042 throttling", k=3, user_id="user_a")
    assert len(hits_a) >= 1
    assert hits_a[0]["source"] == "notes.txt"
    assert all(h["source"] not in {"secret_b.docx", "guide_b.pdf"} for h in hits_a)

    # User A cannot see User B's documents in listing or search
    docs_a = engine.list_documents(user_id="user_a")
    docs_b = engine.list_documents(user_id="user_b")
    assert {d["filename"] for d in docs_a["documents"]} == {"notes.txt", "pricing.csv"}
    assert {d["filename"] for d in docs_b["documents"]} == {"secret_b.docx", "guide_b.pdf"}

    # Deleting User A's document does not affect User B
    del_res = engine.delete_document("notes.txt", user_id="user_a")
    assert del_res["deleted_chunks"] >= 1
    assert {d["filename"] for d in engine.list_documents(user_id="user_b")["documents"]} == {
        "secret_b.docx",
        "guide_b.pdf",
    }

    # Resetting User A only resets User A
    engine.reset_collection(user_id="user_a")
    assert engine.list_documents(user_id="user_a")["total_chunks"] == 0
    assert engine.list_documents(user_id="user_b")["total_chunks"] >= 2


def test_strict_rag_guardrail_without_documents(tmp_path, monkeypatch):
    engine, _ = _make_isolated_engine(tmp_path, monkeypatch)
    res = engine.answer_query("Who won the 1998 World Cup?", user_id="user_empty")
    assert "No documents have been uploaded yet" in res["answer"]
    assert res["sources"] == []
