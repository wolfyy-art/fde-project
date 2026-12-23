"""
tests/test_baseline.py

Unit tests for evals/baseline.py.

Coverage:
  - Each layout parser (A, B, C, D) on canned text strings
  - Header / skip-line filtering
  - Scheme line skipping (layout D)
  - Pack-suffix stripping (layout D)
  - Missing batch (dash) preserved as-is for eval.py's normaliser
  - extract_bill() dispatcher
  - run() integration against real data/bills for a small sample
"""

import csv
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# Skip any test that calls Tesseract when the binary is not on this machine.
_TESSERACT_AVAILABLE = shutil.which("tesseract") is not None
needs_tesseract = pytest.mark.skipif(
    not _TESSERACT_AVAILABLE,
    reason="Tesseract not installed — OCR tests skipped on this machine",
)

from evals.baseline import (
    Line,
    extract_bill,
    parse_layout_a,
    parse_layout_b,
    parse_layout_c,
    parse_layout_d,
    run,
)


# ── Layout A ──────────────────────────────────────────────────────────────────

LAYOUT_A_TEXT = """\
METRO DRUG HOUSE
SYNTHETIC SAMPLE - not a real invoice
GSTIN: 00SYNTH9459A1Z0 Ph: 99999 25203
Invoice No: ME-6913 Date: 19-02-2026
To: Sample Medical Store (synthetic)
Item Batch Exp Qty Rate Amount
Amoxicilin 500mg Cap TW1301 Jan-27 20 323.63 6472.60
Metformin 500mg Tab UP38X Apr-28 120 128.79 15454.80
Levoceetirizine 5mg Tab FZ64B JUN 2026 24 74.19 1780.56
Total: 23707.96
"""


class TestLayoutA:
    def test_extracts_three_lines(self):
        lines = parse_layout_a(LAYOUT_A_TEXT, "B001")
        assert len(lines) == 3

    def test_first_line_fields(self):
        line = parse_layout_a(LAYOUT_A_TEXT, "B001")[0]
        assert line.medicine == "Amoxicilin 500mg Cap"   # typo preserved
        assert line.batch    == "TW1301"
        assert line.expiry   == "Jan-27"
        assert line.quantity == "20"
        assert line.rate     == "323.63"

    def test_line_numbers_sequential(self):
        lines = parse_layout_a(LAYOUT_A_TEXT, "B001")
        assert [l.line_no for l in lines] == [1, 2, 3]

    def test_header_row_skipped(self):
        lines = parse_layout_a(LAYOUT_A_TEXT, "B001")
        medicines = [l.medicine for l in lines]
        assert "Item" not in medicines

    def test_total_row_skipped(self):
        lines = parse_layout_a(LAYOUT_A_TEXT, "B001")
        medicines = [l.medicine for l in lines]
        assert not any("Total" in m for m in medicines)

    def test_expiry_style3_captured(self):
        # "JUN 2026" is style 3 — must be captured verbatim, not normalised here
        line = parse_layout_a(LAYOUT_A_TEXT, "B001")[2]
        assert line.expiry == "JUN 2026"


# ── Layout B ──────────────────────────────────────────────────────────────────

LAYOUT_B_TEXT = """\
DELTA MEDICO AGENCIES
SYNTHETIC SAMPLE - not a real invoice
GSTIN: 00SYNTH5442A1Z0 Ph: 99999 53964
1. aceclofenac 100mg tab B:DE43 E:2028-07 10 x 335.38 = 3353.80
2. Doxycycline 100mg Cap B:JK87A E:Feb-27 30 x 95.60 = 2868.00
3. Salbutamol Inhaler 200 MDI B:- E:01/2027 5 x 376.39 = 1881.95
Total: 8103.75
"""


class TestLayoutB:
    def test_extracts_three_lines(self):
        lines = parse_layout_b(LAYOUT_B_TEXT, "B006")
        assert len(lines) == 3

    def test_missing_batch_dash_preserved(self):
        # Batch "-" must be kept as-is; eval's norm_batch converts it to ""
        line = parse_layout_b(LAYOUT_B_TEXT, "B006")[2]
        assert line.batch == "-"

    def test_lowercase_medicine_preserved(self):
        line = parse_layout_b(LAYOUT_B_TEXT, "B006")[0]
        assert line.medicine == "aceclofenac 100mg tab"

    def test_expiry_formats_various(self):
        lines = parse_layout_b(LAYOUT_B_TEXT, "B006")
        assert lines[0].expiry == "2028-07"   # style 4
        assert lines[1].expiry == "Feb-27"    # style 2
        assert lines[2].expiry == "01/2027"   # style 1

    def test_header_not_captured(self):
        lines = parse_layout_b(LAYOUT_B_TEXT, "B006")
        assert all(l.medicine != "DELTA MEDICO AGENCIES" for l in lines)


# ── Layout C ──────────────────────────────────────────────────────────────────

LAYOUT_C_TEXT = """\
GREEN CROSS WHOLESALE
SYNTHETIC SAMPLE - not a real invoice
QTY PRODUCT EXP BATCH NO RATE
60 ACECLOFENAC 100MG TAB NOV 2026 JR41 364.57
5 CLOTRIMAZOLE CREAM 15G 2027-11 DB9301 436.20
60 LOSARTAN 50MG TAB 06/2028 HF62X 100.12
50 BETADNIE OINTMENT 20G Jun-27 BF58 123.02
Total: 36213.40
"""


class TestLayoutC:
    def test_extracts_four_lines(self):
        lines = parse_layout_c(LAYOUT_C_TEXT, "B004")
        assert len(lines) == 4

    def test_first_line_fields(self):
        line = parse_layout_c(LAYOUT_C_TEXT, "B004")[0]
        assert line.medicine == "ACECLOFENAC 100MG TAB"
        assert line.batch    == "JR41"
        assert line.expiry   == "NOV 2026"
        assert line.quantity == "60"
        assert line.rate     == "364.57"

    def test_header_row_skipped(self):
        lines = parse_layout_c(LAYOUT_C_TEXT, "B004")
        assert all(l.medicine != "PRODUCT" for l in lines)

    def test_expiry_style4(self):
        # "2027-11" style 4
        line = parse_layout_c(LAYOUT_C_TEXT, "B004")[1]
        assert line.expiry == "2027-11"


# ── Layout D ──────────────────────────────────────────────────────────────────

LAYOUT_D_TEXT = """\
ROYAL HEALTH SUPPLIERS
Description Batch Exp Qty Rate Net
Azithromycin 250mg Tab 15's NT107 DEC 2028 100 STR 210.58 21058.00
Metformin 500mg Tab 30ml BG4401 12/2028 12 STR 417.81 5013.72
Scheme: free 5
Vitamin D3 60000IU Cap 30ml ZS25 FEB 2028 200 STR 275.95 55190.00
Cetirizine 10mg Tab 10's ZK757 Mar-28 24 STR 189.89 4557.36
Total: 179131.43
"""


class TestLayoutD:
    def test_extracts_four_lines(self):
        lines = parse_layout_d(LAYOUT_D_TEXT, "B013")
        assert len(lines) == 4

    def test_pack_suffix_stripped(self):
        lines = parse_layout_d(LAYOUT_D_TEXT, "B013")
        for l in lines:
            assert "15's" not in l.medicine
            assert "30ml" not in l.medicine
            assert "10's" not in l.medicine

    def test_scheme_line_skipped(self):
        lines = parse_layout_d(LAYOUT_D_TEXT, "B013")
        assert all("Scheme" not in l.medicine for l in lines)

    def test_first_line_fields(self):
        line = parse_layout_d(LAYOUT_D_TEXT, "B013")[0]
        assert line.medicine == "Azithromycin 250mg Tab"
        assert line.batch    == "NT107"
        assert line.expiry   == "DEC 2028"
        assert line.quantity == "100"
        assert line.rate     == "210.58"

    def test_expiry_style0(self):
        # "12/2028" style 1 (MM/YYYY)
        line = parse_layout_d(LAYOUT_D_TEXT, "B013")[1]
        assert line.expiry == "12/2028"

    def test_header_skipped(self):
        lines = parse_layout_d(LAYOUT_D_TEXT, "B013")
        assert all(l.medicine != "Description" for l in lines)


# ── extract_bill dispatcher ───────────────────────────────────────────────────

class TestExtractBill:
    def test_real_pdf_layout_a(self):
        path = REPO_ROOT / "data" / "bills" / "B001.pdf"
        lines = extract_bill("B001", path, "pdf", "A")
        assert len(lines) == 3   # B001 has 3 label rows

    def test_real_pdf_layout_b(self):
        path = REPO_ROOT / "data" / "bills" / "B006.pdf"
        lines = extract_bill("B006", path, "pdf", "B")
        assert len(lines) == 6   # B006 has 6 label rows

    def test_real_pdf_layout_c(self):
        path = REPO_ROOT / "data" / "bills" / "B004.pdf"
        lines = extract_bill("B004", path, "pdf", "C")
        assert len(lines) == 4   # B004 has 4 label rows

    def test_real_pdf_layout_d(self):
        path = REPO_ROOT / "data" / "bills" / "B013.pdf"
        lines = extract_bill("B013", path, "pdf", "D")
        assert len(lines) == 7   # B013 has 7 label rows

    def test_unknown_layout_returns_empty(self):
        path = REPO_ROOT / "data" / "bills" / "B001.pdf"
        lines = extract_bill("B001", path, "pdf", "Z")
        assert lines == []

    def test_bill_id_propagated(self):
        path = REPO_ROOT / "data" / "bills" / "B001.pdf"
        lines = extract_bill("B001", path, "pdf", "A")
        assert all(l.bill_id == "B001" for l in lines)


# ── run() integration ─────────────────────────────────────────────────────────

class TestRunIntegration:
    @needs_tesseract
    def test_run_produces_csv(self, tmp_path):
        """run() must write a CSV with the correct headers and rows."""
        out = tmp_path / "preds.csv"
        lines = run(REPO_ROOT / "data" / "bills", REPO_ROOT / "data" / "bills_meta.csv", out)

        assert out.exists(), "output CSV not created"

        with open(out, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))

        assert len(rows) == len(lines), "CSV row count must match returned list"

        # Every row must have all required fields
        required = {"bill_id", "line_no", "medicine", "batch", "expiry", "quantity", "rate"}
        for row in rows:
            assert required.issubset(row.keys())

    @needs_tesseract
    def test_pdf_bills_extracted(self, tmp_path):
        """PDF bills must produce at least one line each."""
        out = tmp_path / "preds.csv"
        all_lines = run(REPO_ROOT / "data" / "bills", REPO_ROOT / "data" / "bills_meta.csv", out)
        pdf_bill_ids = set()
        with open(REPO_ROOT / "data" / "bills_meta.csv", newline="") as f:
            for row in csv.DictReader(f):
                if row["file_type"] == "pdf":
                    pdf_bill_ids.add(row["bill_id"])

        extracted_ids = {l.bill_id for l in all_lines}
        # All PDF bills must appear in the output
        assert pdf_bill_ids.issubset(extracted_ids), (
            f"Missing PDF bills: {pdf_bill_ids - extracted_ids}"
        )
