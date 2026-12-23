"""
tests/test_eval.py

Unit tests for evals/eval.py.

Tests are grouped by concern:
  - Field normalisers (medicine, batch, expiry, quantity, rate)
  - compare() logic (perfect match, partial match, missing rows, extra rows)
  - run() integration (writes JSON to a tmp dir)

No real bills are read; all data is constructed inline.
"""

import json
import sys
from pathlib import Path

import pytest

# Allow importing from both evals/ and app/ without installing the package.
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from evals.eval import (
    compare,
    norm_batch,
    norm_expiry,
    norm_medicine,
    norm_quantity,
    norm_rate,
    run,
)


# ── norm_medicine ─────────────────────────────────────────────────────────────

class TestNormMedicine:
    def test_lowercases(self):
        assert norm_medicine("Paracetamol 500mg Tab") == "paracetamol 500mg tab"

    def test_collapses_whitespace(self):
        assert norm_medicine("  Metformin   500mg  Tab  ") == "metformin 500mg tab"

    def test_none_returns_empty(self):
        assert norm_medicine(None) == ""

    def test_already_lower(self):
        assert norm_medicine("amoxicillin 500mg cap") == "amoxicillin 500mg cap"

    def test_typo_preserved(self):
        # Typos are NOT corrected — the normaliser only folds case/whitespace.
        assert norm_medicine("Paractamol 500mg Tab") == "paractamol 500mg tab"


# ── norm_batch ────────────────────────────────────────────────────────────────

class TestNormBatch:
    def test_uppercases(self):
        assert norm_batch("tw1301") == "TW1301"

    def test_dash_becomes_empty(self):
        assert norm_batch("-") == ""

    def test_em_dash_becomes_empty(self):
        assert norm_batch("–") == ""

    def test_none_becomes_empty(self):
        assert norm_batch(None) == ""

    def test_empty_string(self):
        assert norm_batch("") == ""

    def test_na_becomes_empty(self):
        assert norm_batch("N/A") == ""

    def test_normal_batch(self):
        assert norm_batch("FZ64B") == "FZ64B"


# ── norm_expiry ───────────────────────────────────────────────────────────────

class TestNormExpiry:
    @pytest.mark.parametrize("raw,expected", [
        ("03/27",    "2027-03"),   # style 0
        ("03/2027",  "2027-03"),   # style 1
        ("Mar-27",   "2027-03"),   # style 2
        ("MAR 2027", "2027-03"),   # style 3
        ("2027-03",  "2027-03"),   # style 4
        ("mar-27",   "2027-03"),   # lowercase month
        ("12/28",    "2028-12"),   # style 0, december
    ])
    def test_all_formats(self, raw, expected):
        assert norm_expiry(raw) == expected

    def test_none_returns_none(self):
        assert norm_expiry(None) is None

    def test_empty_string_returns_none(self):
        assert norm_expiry("") is None

    def test_garbage_returns_none(self):
        assert norm_expiry("BADDATE") is None

    def test_already_canonical_passthrough(self):
        assert norm_expiry("2028-05") == "2028-05"


# ── norm_quantity ─────────────────────────────────────────────────────────────

class TestNormQuantity:
    def test_integer_string(self):
        assert norm_quantity("120") == 120

    def test_integer_with_unit(self):
        # Layout D writes "30 STR"
        assert norm_quantity("30 STR") == 30

    def test_none_returns_none(self):
        assert norm_quantity(None) is None

    def test_non_numeric_returns_none(self):
        assert norm_quantity("abc") is None

    def test_already_int(self):
        assert norm_quantity(60) == 60


# ── norm_rate ─────────────────────────────────────────────────────────────────

class TestNormRate:
    def test_float_string(self):
        assert norm_rate("323.63") == 323.63

    def test_rounds_to_2dp(self):
        assert norm_rate("74.199") == 74.2

    def test_none_returns_none(self):
        assert norm_rate(None) is None

    def test_non_numeric_returns_none(self):
        assert norm_rate("free") is None

    def test_integer_string(self):
        assert norm_rate("100") == 100.0


# ── compare() ─────────────────────────────────────────────────────────────────

def _make_row(bill_id="B001", line_no=1, medicine="Paracetamol 500mg Tab",
              batch="TW1301", expiry="2027-01", quantity="20", rate="323.63"):
    """Helper: build a minimal CSV-row dict."""
    return {
        "bill_id": bill_id, "line_no": str(line_no),
        "medicine": medicine, "batch": batch,
        "expiry": expiry, "quantity": quantity, "rate": rate,
    }


def _keyed(*rows):
    """Convert a list of row dicts into the keyed format load_csv returns."""
    return {(r["bill_id"], int(r["line_no"])): r for r in rows}


class TestCompare:
    def test_perfect_match(self):
        row = _make_row()
        result = compare(_keyed(row), _keyed(row))
        assert result["full_row_accuracy"] == 1.0
        for f in ["medicine", "batch", "expiry", "quantity", "rate"]:
            assert result["per_field"][f]["accuracy"] == 1.0

    def test_medicine_typo_is_failure(self):
        label = _make_row(medicine="Paracetamol 500mg Tab")
        pred  = _make_row(medicine="Paractamol 500mg Tab")   # typo
        result = compare(_keyed(label), _keyed(pred))
        assert result["per_field"]["medicine"]["accuracy"] == 0.0
        assert result["full_row_accuracy"] == 0.0

    def test_medicine_case_insensitive(self):
        label = _make_row(medicine="Paracetamol 500mg Tab")
        pred  = _make_row(medicine="paracetamol 500mg tab")
        result = compare(_keyed(label), _keyed(pred))
        assert result["per_field"]["medicine"]["accuracy"] == 1.0

    def test_batch_dash_treated_as_empty(self):
        label = _make_row(batch="")
        pred  = _make_row(batch="-")
        result = compare(_keyed(label), _keyed(pred))
        assert result["per_field"]["batch"]["accuracy"] == 1.0

    def test_expiry_format_normalised(self):
        label = _make_row(expiry="2027-01")
        pred  = _make_row(expiry="01/2027")  # style 1
        result = compare(_keyed(label), _keyed(pred))
        assert result["per_field"]["expiry"]["accuracy"] == 1.0

    def test_expiry_mismatch(self):
        label = _make_row(expiry="2027-01")
        pred  = _make_row(expiry="2028-01")
        result = compare(_keyed(label), _keyed(pred))
        assert result["per_field"]["expiry"]["accuracy"] == 0.0

    def test_missing_pred_row_counted(self):
        label = _make_row()
        result = compare(_keyed(label), {})
        assert result["missing_in_pred"] == 1
        assert result["aligned_rows"] == 0

    def test_extra_pred_row_counted(self):
        pred  = _make_row()
        result = compare({}, _keyed(pred))
        assert result["extra_in_pred"] == 1

    def test_partial_field_match(self):
        """Three of five fields correct → full_row=0, per-field scores vary."""
        label = _make_row(medicine="Paracetamol 500mg Tab", expiry="2027-01", rate="100.00")
        pred  = _make_row(medicine="paracetamol 500mg tab", expiry="2027-01",
                          batch="WRONG", quantity="999", rate="100.00")
        result = compare(_keyed(label), _keyed(pred))
        assert result["full_row_accuracy"] == 0.0
        assert result["per_field"]["medicine"]["accuracy"] == 1.0
        assert result["per_field"]["expiry"]["accuracy"]   == 1.0
        assert result["per_field"]["rate"]["accuracy"]     == 1.0
        assert result["per_field"]["batch"]["accuracy"]    == 0.0
        assert result["per_field"]["quantity"]["accuracy"] == 0.0

    def test_multiple_rows_accuracy(self):
        """Two rows, one fully correct, one wrong expiry → 50 % full-row."""
        r1_lab = _make_row(bill_id="B001", line_no=1)
        r2_lab = _make_row(bill_id="B001", line_no=2, expiry="2027-06")
        r1_pred = _make_row(bill_id="B001", line_no=1)
        r2_pred = _make_row(bill_id="B001", line_no=2, expiry="2028-06")  # wrong
        result = compare(
            _keyed(r1_lab, r2_lab),
            _keyed(r1_pred, r2_pred),
        )
        assert result["full_row_accuracy"] == 0.5
        assert result["aligned_rows"] == 2


# ── run() integration ─────────────────────────────────────────────────────────

class TestRunIntegration:
    def test_run_writes_json_and_returns_dict(self, tmp_path):
        """run() must save a valid JSON file and return the same dict."""
        import csv as csv_mod

        # Write a minimal predictions CSV that exactly matches labels for 2 rows
        labels_path = REPO_ROOT / "data" / "labels.csv"
        preds_path  = tmp_path / "preds.csv"

        # Read first 2 label rows and use them as perfect predictions
        with open(labels_path, newline="", encoding="utf-8") as f:
            reader = list(csv_mod.DictReader(f))
        sample = reader[:2]

        with open(preds_path, "w", newline="", encoding="utf-8") as f:
            w = csv_mod.DictWriter(f, fieldnames=sample[0].keys())
            w.writeheader()
            w.writerows(sample)

        # Redirect results to tmp_path so we don't pollute results/
        import evals.eval as eval_mod
        original_results_dir = eval_mod.RESULTS_DIR
        eval_mod.RESULTS_DIR = tmp_path
        try:
            result = run(preds_path, "test_v0")
        finally:
            eval_mod.RESULTS_DIR = original_results_dir

        json_path = tmp_path / "test_v0.json"
        assert json_path.exists(), "JSON file was not created"

        with open(json_path) as f:
            saved = json.load(f)

        assert saved["version"] == "test_v0"
        assert saved["aligned_rows"] == 2
        assert saved["full_row_accuracy"] == 1.0
        # Every per-field accuracy must be 1.0 for a perfect-prediction run
        for field in ["medicine", "batch", "expiry", "quantity", "rate"]:
            assert saved["per_field"][field]["accuracy"] == 1.0, field
