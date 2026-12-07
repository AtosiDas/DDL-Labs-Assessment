"""CLI: ingest the sample knowledge base.

Usage (from backend/):
    python -m app.rag.ingest_samples          # skip unchanged files
    python -m app.rag.ingest_samples --force  # re-index everything
"""
import argparse
import sys

from app.config import SAMPLE_DOCS_DIR
from app.db.session import SessionLocal
from app.rag.ingestion import ingest_directory


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--force", action="store_true", help="re-index even if a file is unchanged")
    args = ap.parse_args()
    with SessionLocal() as db:
        results = ingest_directory(db, SAMPLE_DOCS_DIR, force=args.force)
    failed = 0
    for r in results:
        print(f"  [{r.action:9}] {r.document.original_name:42} chunks={r.document.chunk_count:3}  {r.message}")
        failed += r.action == "failed"
    print(f"Done: {len(results)} files, {failed} failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
