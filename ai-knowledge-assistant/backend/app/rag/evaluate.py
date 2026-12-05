"""Retrieval evaluation + threshold calibration.

Runs every question in tests/data/retrieval_eval.json against the current index and reports
hit@1 / hit@3 / hit@k, MRR, and the score distribution of supported vs unsupported questions,
then suggests a similarity threshold that separates them.

Usage (from backend/, after `python -m app.rag.ingest_samples`):
    python -m app.rag.evaluate            # uses RETRIEVAL_TOP_K
    python -m app.rag.evaluate --k 8
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

from app.config import BACKEND_DIR, get_settings
from app.db.session import SessionLocal
from app.rag.embeddings import get_embedder
from app.rag.retriever import search

EVAL_FILE = BACKEND_DIR / "tests" / "data" / "retrieval_eval.json"


def load_eval(path: Path = EVAL_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description="Evaluate retrieval quality")
    ap.add_argument("--k", type=int, default=s.retrieval_top_k)
    args = ap.parse_args()
    data = load_eval()
    emb = get_embedder()
    print(f"Backend: {s.embedding_backend} ({emb.name}) | k={args.k} | "
          f"current threshold={s.effective_similarity_threshold}\n")

    hits1 = hits3 = hitsk = 0
    rr: list[float] = []
    supported_top: list[float] = []
    supported_expected: list[float] = []
    with SessionLocal() as db:
        print("SUPPORTED QUESTIONS")
        for item in data["supported"]:
            res = search(db, item["q"], top_k=args.k, threshold=-1.0, include_below_threshold=True)
            rank = next((i + 1 for i, r in enumerate(res)
                         if r.document_name == item["doc"] and r.section == item["section"]), None)
            doc_rank = next((i + 1 for i, r in enumerate(res) if r.document_name == item["doc"]), None)
            hits1 += rank == 1
            hits3 += bool(rank and rank <= 3)
            hitsk += rank is not None
            rr.append(1 / rank if rank else 0.0)
            top = res[0].score if res else 0.0
            supported_top.append(top)
            if rank:
                supported_expected.append(res[rank - 1].score)
            mark = "OK " if rank == 1 else ("~  " if rank else "MISS")
            got = f"{res[0].document_name} / {res[0].section}" if res else "-"
            print(f" {mark} rank={rank or '-':>2} doc_rank={doc_rank or '-':>2} top={top:.3f}  {item['q']}")
            if rank != 1:
                print(f"       expected: {item['doc']} / {item['section']}\n       got:      {got}")

        print("\nUNSUPPORTED QUESTIONS")
        unsupported_top = []
        for q in data["unsupported"]:
            res = search(db, q, top_k=1, threshold=-1.0, include_below_threshold=True)
            top = res[0].score if res else 0.0
            unsupported_top.append(top)
            print(f"      top={top:.3f}  {q}   (nearest: {res[0].citation if res else '-'})")

    n = len(data["supported"])
    print("\nSUMMARY")
    print(f"  hit@1 = {hits1}/{n} ({hits1 / n:.0%})   hit@3 = {hits3}/{n} ({hits3 / n:.0%})   "
          f"hit@{args.k} = {hitsk}/{n} ({hitsk / n:.0%})   MRR = {statistics.mean(rr):.3f}")
    print(f"  supported top-1 score:   min={min(supported_top):.3f}  median={statistics.median(supported_top):.3f}")
    print(f"  expected-chunk score:    min={min(supported_expected or [0]):.3f}")
    print(f"  unsupported top-1 score: max={max(unsupported_top):.3f}  median={statistics.median(unsupported_top):.3f}")
    lo, hi = max(unsupported_top), min(supported_top)
    # Missing a supported answer is worse than letting an unsupported question reach the LLM
    # (which is instructed to say "not found" when excerpts lack the answer), so the threshold
    # must sit BELOW the weakest supported score, with a safety margin.
    recall_safe = round(hi - 0.05, 2)
    if hi > lo:
        print(f"  -> separable. Suggested SIMILARITY_THRESHOLD = {round((lo + hi) / 2, 2)} (midpoint of the gap)")
    else:
        rejected = sum(s < recall_safe for s in unsupported_top)
        print(f"  -> NOT cleanly separable (weakest supported {hi:.3f} <= strongest unsupported {lo:.3f}).")
        print(f"     Suggested SIMILARITY_THRESHOLD = {recall_safe} (weakest supported - 0.05): keeps every supported")
        print(f"     question and rejects {rejected}/{len(unsupported_top)} unsupported ones at retrieval; the rest "
              "rely on the LLM grounding rule.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
