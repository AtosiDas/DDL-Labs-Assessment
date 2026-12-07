"""Retrieval quality (known expected sources) and live re-ingestion.

Offline these run on the deterministic hashing embedder; the real-model numbers
(MiniLM: hit@3 100%, MRR 0.939) come from `python -m app.rag.evaluate`, see docs/rag_evaluation.md.
"""
import json

import pytest

from app.config import BACKEND_DIR
from app.rag.ingestion import delete_document, ingest_bytes
from app.rag.retriever import search

EVAL = json.loads((BACKEND_DIR / "tests" / "data" / "retrieval_eval.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("item", EVAL["supported"], ids=[i["q"][:45] for i in EVAL["supported"]])
def test_expected_source_in_top_k(db, item):
    """Policy question with a known answer location. Expected: the expected document AND section are in the top-5 results."""
    results = search(db, item["q"], top_k=5, threshold=-1.0, include_below_threshold=True)
    pairs = [(r.document_name, r.section) for r in results]
    assert (item["doc"], item["section"]) in pairs, pairs


def _rank_stats(db, hybrid: bool) -> tuple[float, float]:
    """(hit@3, MRR@10) of the expected section over the evaluation set."""
    hits, rr = 0, 0.0
    for item in EVAL["supported"]:
        res = search(db, item["q"], top_k=10, threshold=-1.0, include_below_threshold=True, hybrid=hybrid)
        rank = next((i + 1 for i, r in enumerate(res)
                     if (r.document_name, r.section) == (item["doc"], item["section"])), None)
        hits += bool(rank and rank <= 3)
        rr += 1 / rank if rank else 0
    n = len(EVAL["supported"])
    return hits / n, rr / n


def test_hybrid_does_not_degrade_retrieval(db, record_property):
    """Hybrid (vector + full-text, RRF) vs vector-only on the 19-question evaluation set. Expected: hybrid hit@3 is not lower and its MRR is within 0.03 of vector-only (on wording that matches the documents a strong embedder is already near its ceiling)."""
    h_hit, h_mrr = _rank_stats(db, True)
    v_hit, v_mrr = _rank_stats(db, False)
    record_property("actual", f"hybrid hit@3 {h_hit:.0%}, MRR {h_mrr:.3f} · vector-only hit@3 {v_hit:.0%}, MRR {v_mrr:.3f}")
    assert h_hit >= v_hit
    assert h_mrr >= v_mrr - 0.03


def test_hybrid_handles_vocabulary_mismatch(db):
    """Question worded unlike the documents: "Tell me how many leaves will be allotted at the very first time" (documents say "entitled", "pro-rated", "new joiners"). Expected: hybrid ranks a new-joiner / entitlement section in the top 3."""
    expected = {("Onboarding_Guide.pdf", "7. Leave for New Joiners"),
                ("Leave_Policy.pdf", "8. Pro-rated Entitlement for New Joiners"),
                ("Leave_Policy.pdf", "3. Summary of Annual Entitlements"),
                ("Leave_Policy.pdf", "2. Leave Year")}
    res = search(db, "Tell me how many leaves will be allotted at the very first time", top_k=3,
                 threshold=-1.0, include_below_threshold=True, hybrid=True)
    assert expected & {(r.document_name, r.section) for r in res}, [(r.document_name, r.section) for r in res]


def test_unrelated_question_not_answerable(db):
    """Gibberish query sharing no vocabulary with any document. Expected: nothing passes the similarity threshold, so the agent gets found=false."""
    assert search(db, "zxqv blorf quim") == []


def test_keyword_hits_alone_do_not_make_query_answerable(db):
    """'What is the office wifi password?' shares words with real chunks (full-text hits) but the best cosine is below the threshold. Expected: no results — keyword matches never open the gate on their own."""
    debug = search(db, "What is the office wifi password?", top_k=5, threshold=-1, include_below_threshold=True)
    assert any(r.keyword_rank for r in debug)  # full-text search did match something
    best = max(r.score for r in debug)
    assert search(db, "What is the office wifi password?", threshold=best + 0.01) == []


def test_citation_metadata(db):
    """Search results carry citation metadata. Expected: document title, section, page (for PDFs) and upload date in every result."""
    r = search(db, "medical certificate sick leave", top_k=3)[0]
    assert r.document_name == "Leave_Policy.pdf" and r.section == "5. Sick Leave" and r.page == 1
    assert r.citation == "Leave Policy, 5. Sick Leave, page 1"
    assert r.document_uploaded_at and r.document_uploaded_at.startswith("20")


def test_new_document_searchable_immediately(db):
    """Upload the Work From Home Policy while the app is running. Expected: its content is retrievable right away (no restart)."""
    from app.config import SAMPLE_DOCS_DIR

    data = (SAMPLE_DOCS_DIR / "demo_upload" / "Work_From_Home_Policy.pdf").read_bytes()
    res = ingest_bytes(db, data, "Work_From_Home_Policy.pdf")
    try:
        assert res.action == "created" and res.document.chunk_count > 0
        hits = search(db, "How many days per week can I work from home?", top_k=3)
        assert hits and hits[0].document_name == "Work_From_Home_Policy.pdf"
        assert "2 days per week" in " ".join(h.content for h in hits)
    finally:
        delete_document(db, res.document.id)


def test_updated_document_replaces_old_content(db):
    """Re-upload a document with the same name and changed content. Expected: version 2, new fact searchable, old fact gone, unchanged re-upload is skipped."""
    v1 = b"# Parking Policy\n\n## 1. Rules\n\nVisitor parking costs Rs. 200 per day at the North gate.\n"
    v2 = b"# Parking Policy\n\n## 1. Rules\n\nVisitor parking is free of charge at the North gate.\n"
    r1 = ingest_bytes(db, v1, "Parking_Policy.md")
    try:
        assert ingest_bytes(db, v1, "Parking_Policy.md").action == "unchanged"
        r2 = ingest_bytes(db, v2, "Parking_Policy.md")
        assert r2.action == "updated" and r2.document.version == 2 and r2.document.id == r1.document.id
        text = " ".join(h.content for h in search(db, "visitor parking north gate", top_k=5))
        assert "free of charge" in text and "Rs. 200" not in text
    finally:
        delete_document(db, r1.document.id)


def test_failed_reindex_keeps_previous_version(db, monkeypatch):
    """Re-index fails (embedding model unavailable). Expected: previous version stays searchable and the error is recorded."""
    from app.rag import ingestion
    from app.rag.embeddings import EmbeddingError

    r1 = ingest_bytes(db, b"# Canteen\n\n## 1. Menu\n\nThe canteen serves masala dosa every Tuesday.\n", "Canteen.md")
    try:
        class Broken:
            dim, name = 384, "broken"
            def count_tokens(self, t): return len(t.split())
            def embed_documents(self, t): raise EmbeddingError("model down")
            def embed_query(self, t): raise EmbeddingError("model down")
        monkeypatch.setattr(ingestion, "get_embedder", lambda: Broken())
        r2 = ingest_bytes(db, b"# Canteen\n\n## 1. Menu\n\nNew menu.\n", "Canteen.md")
        assert r2.action == "failed" and "previous version 1 is still active" in r2.message
        monkeypatch.undo()
        assert any("masala dosa" in h.content for h in search(db, "canteen masala dosa Tuesday", top_k=3))
    finally:
        delete_document(db, r1.document.id)


def test_deleted_document_not_searchable(db):
    """Delete a document. Expected: its chunks are removed from search immediately."""
    r = ingest_bytes(db, b"# Gym\n\n## 1. Gym\n\nThe rooftop gym opens at 6 AM for employees.\n", "Gym_Notice.md")
    delete_document(db, r.document.id)
    assert all(h.document_name != "Gym_Notice.md"
               for h in search(db, "rooftop gym opens", top_k=5, threshold=-1, include_below_threshold=True))
