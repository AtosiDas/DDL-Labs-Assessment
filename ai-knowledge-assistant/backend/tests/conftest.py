"""Test configuration.

* A dedicated PostgreSQL database `<your db>_test` (same server as DATABASE_URL, or TEST_DATABASE_URL)
  is dropped and recreated on every run, then migrated with Alembic — so migrations are tested too.
* Business data is re-seeded before every test, with "today" frozen at Sat 5 Dec 2026.
* Offline by default: deterministic hashing embedder + scripted LLM (no network, no API key).
  Set RUN_LIVE_LLM_TESTS=1 to also run tests/test_live_ai.py against real Gemini + MiniLM.
* `pytest --report=../docs/test_report.md` writes the test report (case / expected / actual / result).
"""
from __future__ import annotations

import os
import tempfile
from datetime import date
from pathlib import Path

import pytest

FROZEN_TODAY = date(2026, 12, 5)  # Saturday; the demo scenarios are written against this date
LIVE = os.getenv("RUN_LIVE_LLM_TESTS") == "1"

# ---------------------------------------------------------------- environment (before app imports)
from app.config import Settings  # noqa: E402  (only reads settings; creates no engine)

_base_url = os.getenv("TEST_DATABASE_URL") or Settings().database_url
_head, _, _tail = _base_url.rpartition("/")
_dbname, _sep, _query = _tail.partition("?")
if not _dbname.endswith("_test"):
    _dbname = f"{_dbname}_test"
TEST_DB_NAME = _dbname
TEST_DB_URL = f"{_head}/{_dbname}{_sep}{_query}"
ADMIN_DB_URL = f"{_head}/postgres{_sep}{_query}"

os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="kb_test_uploads_")
os.environ["PRELOAD_EMBEDDING_MODEL"] = "false"
os.environ["SIMILARITY_THRESHOLD"] = ""  # per-backend calibrated default
os.environ["SANITIZE_RETRIEVED_INSTRUCTIONS"] = "true"
if not LIVE:
    os.environ["EMBEDDING_BACKEND"] = "hashing"

from app.config import BACKEND_DIR, get_settings  # noqa: E402

get_settings.cache_clear()

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select, text  # noqa: E402

from app import seed as seed_module  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.llm.factory import set_llm  # noqa: E402
from app.llm.scripted import ScriptedLLM  # noqa: E402
from app.models import Employee  # noqa: E402


def _recreate_database() -> None:
    assert TEST_DB_NAME.endswith("_test"), "refusing to drop a non-test database"
    eng = create_engine(ADMIN_DB_URL, isolation_level="AUTOCOMMIT")
    with eng.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    eng.dispose()


@pytest.fixture(scope="session", autouse=True)
def test_database():
    from alembic import command
    from alembic.config import Config

    _recreate_database()
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(cfg, "head")

    from app.rag.ingestion import ingest_directory

    with SessionLocal() as db:
        seed_module.seed(db, today=FROZEN_TODAY)
        results = ingest_directory(db)
        assert all(r.action != "failed" for r in results), [r.message for r in results]
    yield


@pytest.fixture(autouse=True)
def fresh_data(monkeypatch):
    """Clean business data + frozen clock for every test. Documents/chunks persist (ingested once)."""
    with SessionLocal() as db:
        seed_module.reset(db)
        seed_module.seed(db, today=FROZEN_TODAY)
    for target in ("app.agent.agent.today_local", "app.api.routes.chat.today_local",
                   "app.services.leave_service.today_local"):
        monkeypatch.setattr(target, lambda: FROZEN_TODAY)
    yield
    set_llm(None)


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    with TestClient(app_instance()) as c:
        yield c


def app_instance():
    from app.main import app

    return app


@pytest.fixture
def emp(db):
    def get(code: str) -> Employee:
        return db.scalar(select(Employee).where(Employee.employee_code == code))
    return get


@pytest.fixture
def scripted():
    """scripted(steps) installs a ScriptedLLM as the process-wide LLM and returns it."""
    def install(steps):
        llm = ScriptedLLM(steps)
        set_llm(llm)
        return llm
    return install


def H(code: str) -> dict:
    return {"X-Employee-Id": code}


# ---------------------------------------------------------------- test report plugin
_RESULTS: list[dict] = []

SECTION_TITLES = {
    "test_parsing_chunking": "Document parsing & chunking",
    "test_retrieval": "Retrieval quality & re-ingestion",
    "test_tools": "Tool input validation & execution",
    "test_business_rules": "Business rules (balance, dates, duplicates, confirmation)",
    "test_api": "API endpoints incl. invalid input & error responses",
    "test_agent": "Agent behaviour (supported / unsupported / ambiguous, chaining, context)",
    "test_failures": "Failure handling (LLM / database / vector store / embeddings)",
    "test_isolation": "User data isolation between employees",
    "test_live_ai": "Live AI questions (real Gemini + MiniLM; independently verifiable)",
}


def pytest_addoption(parser):
    parser.addoption("--report", action="store", default=None,
                     help="Write a Markdown test report (case / expected / actual / result) to this path.")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.when == "call" or (rep.when == "setup" and (rep.skipped or rep.failed)):
        doc = " ".join((getattr(item.function, "__doc__", None) or item.name).split())
        case, _, expected = doc.partition("Expected:")
        callspec = getattr(item, "callspec", None)
        if callspec is not None:  # parametrized: show which case (e.g. the question) this row is
            param = next(iter(callspec.params.values()))
            case = f"{case.strip().rstrip('.')}: “{param['q']}” → {param['doc']} / {param['section']}" \
                if isinstance(param, dict) and "q" in param else f"{case.strip()} [{callspec.id}]"
        props = dict(item.user_properties)
        if rep.passed:
            actual = props.get("actual", "As expected")
        elif rep.skipped:
            reason = rep.longrepr[2] if isinstance(rep.longrepr, tuple) else str(rep.longrepr)
            actual = f"Skipped — {reason.replace('Skipped: ', '')}"
        else:
            actual = str(rep.longrepr).strip().splitlines()[-1][:300]
        _RESULTS.append({
            "module": item.module.__name__.split(".")[-1],
            "name": item.name,
            "case": case.strip().rstrip("."),
            "expected": expected.strip() or "—",
            "actual": actual,
            "outcome": {"passed": "✅ Pass", "failed": "❌ Fail", "skipped": "⏭ Skipped"}[rep.outcome],
            "question": props.get("question"),
        })


def pytest_sessionfinish(session, exitstatus):
    path = session.config.getoption("--report")
    if not path or not _RESULTS:
        return
    s = get_settings()
    total = len(_RESULTS)
    passed = sum(r["outcome"].startswith("✅") for r in _RESULTS)
    failed = sum(r["outcome"].startswith("❌") for r in _RESULTS)
    skipped = total - passed - failed
    lines = [
        "# Test Report",
        "",
        "Generated by `pytest --report` (see backend/tests). Re-run to reproduce:",
        "",
        "```powershell",
        "cd backend",
        "pytest --report=../docs/test_report.md                              # offline suite",
        "$env:RUN_LIVE_LLM_TESTS=1; pytest --report=../docs/test_report.md   # + live Gemini questions",
        "```",
        "",
        "| | |",
        "|---|---|",
        f"| Result | **{passed} passed, {failed} failed, {skipped} skipped** ({total} test cases) |",
        f"| Database | PostgreSQL + pgvector, fresh `{TEST_DB_NAME}` database migrated with Alembic |",
        f"| Embeddings | `{s.embedding_backend}`" + (f" ({s.embedding_model})" if s.embedding_backend != "hashing"
                                                     else " (deterministic, offline)") + " |",
        "| LLM | " + ("Gemini (live tests) + scripted fake LLM (offline tests)" if LIVE else
                     "Scripted fake LLM — exercises the real agent loop, tools, DB and validation; "
                     "live Gemini tests skipped") + " |",
        f"| Frozen 'today' | {FROZEN_TODAY.strftime('%a')} {FROZEN_TODAY.day} {FROZEN_TODAY.strftime('%b %Y')} |",
        "",
    ]
    order = list(SECTION_TITLES)
    for module in sorted({r["module"] for r in _RESULTS}, key=lambda m: order.index(m) if m in order else 99):
        rows = [r for r in _RESULTS if r["module"] == module]
        ok = sum(r["outcome"].startswith("✅") for r in rows)
        sk = sum(r["outcome"].startswith("⏭") for r in rows)
        tally = (f"{sk} skipped — run with RUN_LIVE_LLM_TESTS=1" if sk == len(rows)
                 else f"{ok}/{len(rows) - sk} passed" + (f", {sk} skipped" if sk else ""))
        lines += [f"## {SECTION_TITLES.get(module, module)} ({tally})", ""]
        lines += ["| # | Test case | Expected result | Actual result | Status |", "|---|---|---|---|---|"]
        for i, r in enumerate(rows, 1):
            cell = lambda t: str(t).replace("|", "\\|").replace("\n", " ")  # noqa: E731
            lines.append(f"| {i} | {cell(r['case'])} | {cell(r['expected'])} | {cell(r['actual'])} | {r['outcome']} |")
        lines.append("")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines), encoding="utf-8")
