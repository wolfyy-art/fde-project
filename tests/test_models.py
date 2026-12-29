"""
tests/test_models.py

Tests for app/db/models.py.

Strategy: use an in-process SQLite database (no Postgres needed) so the tests
run offline and fast.  SQLAlchemy's sync engine is used here because we are
only checking schema structure and ORM round-trips, not async behaviour.

Every test corresponds to a named guardrail in docs/guardrail_checklist.md.
"""

import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.db.models import (
    Base,
    Bill,
    BillLine,
    BillStatus,
    Claim,
    ClaimStatus,
    Distributor,
    LLMLog,
    ReturnItem,
)


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def engine():
    """In-memory SQLite engine; tables created once for all tests in this module."""
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return eng


@pytest.fixture
def session(engine):
    """Fresh session per test; rolls back after each test so they are isolated."""
    with Session(engine) as sess:
        yield sess
        sess.rollback()


# ── Schema structure ──────────────────────────────────────────────────────────

class TestSchema:
    def test_all_tables_created(self, engine):
        """GUARDRAIL: all six domain tables must exist after create_all."""
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert {"bills", "bill_lines", "distributors", "return_items", "claims", "llm_logs"}.issubset(tables)

    def test_bills_has_sha256(self, engine):
        """GUARDRAIL-sha256: bills table must have sha256 column for duplicate detection."""
        cols = {c["name"] for c in inspect(engine).get_columns("bills")}
        assert "sha256" in cols

    def test_bills_has_needs_review(self, engine):
        """GUARDRAIL-needs_review: bills table must have needs_review flag."""
        cols = {c["name"] for c in inspect(engine).get_columns("bills")}
        assert "needs_review" in cols

    def test_bill_lines_has_confidence(self, engine):
        """GUARDRAIL-confidence: bill_lines must have confidence column for LLM quality tracking."""
        cols = {c["name"] for c in inspect(engine).get_columns("bill_lines")}
        assert "confidence" in cols

    def test_bill_lines_has_shelf_qty(self, engine):
        """GUARDRAIL-shelf_qty: bill_lines must have shelf_qty for owner stock confirmation."""
        cols = {c["name"] for c in inspect(engine).get_columns("bill_lines")}
        assert "shelf_qty" in cols

    def test_bill_lines_has_flagged(self, engine):
        """GUARDRAIL-flagged: bill_lines must have flagged + flag_reason columns."""
        cols = {c["name"] for c in inspect(engine).get_columns("bill_lines")}
        assert "flagged" in cols
        assert "flag_reason" in cols

    def test_bill_lines_has_expiry_raw(self, engine):
        """bill_lines must store both the raw expiry string and the normalised YYYY-MM."""
        cols = {c["name"] for c in inspect(engine).get_columns("bill_lines")}
        assert "expiry_raw" in cols
        assert "expiry" in cols

    def test_llm_logs_has_bill_fk(self, engine):
        """GUARDRAIL-llm_log_bill_fk: llm_logs must link back to bills for per-bill cost tracking."""
        fks = inspect(engine).get_foreign_keys("llm_logs")
        referred = {fk["referred_table"] for fk in fks}
        assert "bills" in referred

    def test_return_items_has_value_rs(self, engine):
        """return_items must carry pre-computed rupee value."""
        cols = {c["name"] for c in inspect(engine).get_columns("return_items")}
        assert "value_rs" in cols

    def test_bill_status_enum_includes_needs_review(self):
        """GUARDRAIL-needs_review_status: BillStatus must include 'needs_review' value."""
        assert BillStatus.needs_review == "needs_review"


# ── ORM round-trips ───────────────────────────────────────────────────────────

class TestBillRoundTrip:
    def test_create_bill_defaults(self, session):
        """A new Bill gets status=pending and needs_review=False by default."""
        bill = Bill(
            bill_id="TEST01",
            filename="TEST01.pdf",
            file_type="pdf",
            distributor="Metro Drug House",
        )
        session.add(bill)
        session.flush()
        assert bill.status == BillStatus.pending
        assert bill.needs_review is False

    def test_bill_sha256_unique(self, session):
        """Two bills with the same sha256 must violate the unique constraint."""
        from sqlalchemy.exc import IntegrityError

        b1 = Bill(bill_id="SHA01", filename="a.pdf", file_type="pdf",
                  distributor="X", sha256="abc123")
        b2 = Bill(bill_id="SHA02", filename="b.pdf", file_type="pdf",
                  distributor="X", sha256="abc123")
        session.add(b1)
        session.flush()
        session.add(b2)
        with pytest.raises(IntegrityError):
            session.flush()

    def test_bill_id_unique(self, session):
        """Two bills with the same bill_id must violate the unique constraint."""
        from sqlalchemy.exc import IntegrityError

        b1 = Bill(bill_id="DUP01", filename="a.pdf", file_type="pdf", distributor="X")
        b2 = Bill(bill_id="DUP01", filename="b.pdf", file_type="pdf", distributor="X")
        session.add(b1)
        session.flush()
        session.add(b2)
        with pytest.raises(IntegrityError):
            session.flush()


class TestBillLineRoundTrip:
    def _make_bill(self, session, bill_id="BL_TEST"):
        b = Bill(bill_id=bill_id, filename=f"{bill_id}.pdf",
                 file_type="pdf", distributor="Metro Drug House")
        session.add(b)
        session.flush()
        return b

    def test_line_links_to_bill(self, session):
        """BillLine.bill relationship must navigate back to its parent Bill."""
        bill = self._make_bill(session)
        line = BillLine(
            bill_pk=bill.id,
            line_no=1,
            medicine="Paracetamol 500mg Tab",
            batch="TW1301",
            expiry_raw="Jan-27",
            expiry="2027-01",
            quantity=20,
            rate=323.63,
            confidence=0.95,
        )
        session.add(line)
        session.flush()
        assert line.bill.bill_id == bill.bill_id

    def test_line_defaults(self, session):
        """New BillLine has is_valid=False, flagged=False by default."""
        bill = self._make_bill(session, "BL_TEST2")
        line = BillLine(bill_pk=bill.id, line_no=1,
                        medicine="X", expiry="2027-01",
                        quantity=1, rate=10.0)
        session.add(line)
        session.flush()
        assert line.is_valid is False
        assert line.flagged is False

    def test_line_confidence_stored(self, session):
        """confidence value must survive a flush/query round-trip."""
        bill = self._make_bill(session, "BL_CONF")
        line = BillLine(bill_pk=bill.id, line_no=1,
                        medicine="X", expiry="2027-01",
                        quantity=1, rate=10.0, confidence=0.42)
        session.add(line)
        session.flush()
        assert abs(line.confidence - 0.42) < 1e-6

    def test_unique_bill_line(self, session):
        """(bill_id, line_no) must be unique within a bill."""
        from sqlalchemy.exc import IntegrityError

        bill = self._make_bill(session, "BL_UQ")
        l1 = BillLine(bill_pk=bill.id, line_no=1, medicine="A",
                      expiry="2027-01", quantity=1, rate=10.0)
        l2 = BillLine(bill_pk=bill.id, line_no=1, medicine="B",
                      expiry="2027-02", quantity=2, rate=20.0)
        session.add(l1)
        session.flush()
        session.add(l2)
        with pytest.raises(IntegrityError):
            session.flush()


class TestDistributorRoundTrip:
    def test_default_return_window(self, session):
        """Distributor.return_window_days defaults to 30 days."""
        d = Distributor(name="Test Pharma")
        session.add(d)
        session.flush()
        assert d.return_window_days == 30

    def test_custom_return_window(self, session):
        """return_window_days can be set and updated (it is editable by the owner)."""
        d = Distributor(name="Custom Pharma", return_window_days=45)
        session.add(d)
        session.flush()
        assert d.return_window_days == 45
        d.return_window_days = 60
        session.flush()
        assert d.return_window_days == 60


class TestLLMLogRoundTrip:
    def test_llm_log_without_bill(self, session):
        """LLM logs may have no associated bill (e.g. claim drafting)."""
        log = LLMLog(
            purpose="claim_draft",
            latency_ms=1200,
            input_tokens=800,
            output_tokens=200,
            estimated_cost_usd=0.00012,
            success=True,
        )
        session.add(log)
        session.flush()
        assert log.bill_pk is None

    def test_llm_log_links_to_bill(self, session):
        """LLM log can optionally link to a bill for per-bill cost aggregation."""
        bill = Bill(bill_id="LOG_TEST", filename="x.pdf",
                    file_type="pdf", distributor="X")
        session.add(bill)
        session.flush()
        log = LLMLog(
            bill_pk=bill.id,
            purpose="extraction",
            latency_ms=800,
            success=True,
        )
        session.add(log)
        session.flush()
        assert log.bill.bill_id == "LOG_TEST"

    def test_llm_log_no_raw_data_columns(self, engine):
        """GUARDRAIL-no_raw_pii: llm_logs table must NOT have prompt or response columns."""
        cols = {c["name"] for c in inspect(engine).get_columns("llm_logs")}
        assert "prompt" not in cols
        assert "response" not in cols
        assert "raw_text" not in cols


class TestClaimRoundTrip:
    def test_claim_default_status(self, session):
        """GUARDRAIL-approval_gate: new Claim must start as 'draft', never 'sent'."""
        c = Claim(distributor="Metro Drug House", draft_text="Please accept return...")
        session.add(c)
        session.flush()
        assert c.status == ClaimStatus.draft
        assert c.status != ClaimStatus.sent

    def test_claim_sent_requires_explicit_set(self, session):
        """Claim only reaches 'sent' status if code explicitly sets it — no auto-send."""
        c = Claim(distributor="Metro Drug House", draft_text="...")
        session.add(c)
        session.flush()
        # Simulates the approve flow
        c.status = ClaimStatus.approved
        session.flush()
        assert c.status == ClaimStatus.approved
        assert c.status != ClaimStatus.sent
