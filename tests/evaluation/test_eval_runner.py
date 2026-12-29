"""Evaluation pipeline tests."""

from pathlib import Path

from evals.eval import LABELS_PATH, load_csv
from evals.run_v1 import compute_extended_metrics

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_extended_metrics_computed_on_baseline():
    labels = load_csv(LABELS_PATH)
    preds = load_csv(REPO_ROOT / "evals" / "baseline_preds.csv")
    res = compute_extended_metrics(labels, preds)
    ext = res["extended_metrics"]
    assert res["dataset_scope"] == "synthetic_only"
    assert "synthetic" in res["disclaimer"].lower()
    assert 0.0 <= ext["row_precision"] <= 1.0
    assert 0.0 <= ext["row_recall"] <= 1.0
    assert 0.0 <= ext["extraction_completeness"] <= 1.0
    assert ext["invalid_date_rate"] == 0.0
    assert ext["failed_extraction_rate"] > 0.0
