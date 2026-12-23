"""
evals/eval.py

Compare a predictions CSV against data/labels.csv field by field.

Usage:
    python evals/eval.py --preds <path/to/preds.csv> --version <name>

The predictions CSV must have the same columns as labels.csv:
    bill_id, line_no, medicine, batch, expiry, quantity, rate

Output:
    - Per-field accuracy printed to stdout.
    - Full JSON report saved to results/<version>.json.

Matching rules (from docs/cleaning_notes.md):
    medicine  — strip, lowercase, collapse whitespace → exact match
    batch     — strip, upper; "-" / "–" / None → "" → exact match
    expiry    — normalise_expiry() on both sides → YYYY-MM exact match
    quantity  — cast to int → exact match
    rate      — cast to float, round 2 dp → exact match

A row is a full-row match only when all five fields match simultaneously.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

# Allow running as a script from the repo root without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.validation.expiry_normaliser import normalise_expiry

# ── Paths ─────────────────────────────────────────────────────────────────────

REPO_ROOT   = Path(__file__).resolve().parents[1]
LABELS_PATH = REPO_ROOT / "data" / "labels.csv"
RESULTS_DIR = REPO_ROOT / "results"

FIELDS = ["medicine", "batch", "expiry", "quantity", "rate"]


# ── Field normalisers ─────────────────────────────────────────────────────────

def norm_medicine(v: str | None) -> str:
    """Lowercase, strip, collapse internal whitespace."""
    if v is None:
        return ""
    return " ".join(v.strip().lower().split())


def norm_batch(v: str | None) -> str:
    """Upper-case; treat dash variants and empty/None as empty string."""
    if v is None:
        return ""
    v = v.strip().upper()
    if v in {"-", "–", "—", "N/A", "NA", "NIL"}:
        return ""
    return v


def norm_expiry(v: str | None) -> str | None:
    """Return YYYY-MM or None if the value cannot be parsed."""
    if not v or not v.strip():
        return None
    return normalise_expiry(v.strip())


def norm_quantity(v: str | None) -> int | None:
    """Cast to int; return None on failure."""
    if v is None:
        return None
    try:
        return int(str(v).strip().split()[0])  # handle "10 STR" from layout D
    except (ValueError, IndexError):
        return None


def norm_rate(v: str | None) -> float | None:
    """Cast to float rounded to 2 dp; return None on failure."""
    if v is None:
        return None
    try:
        return round(float(str(v).strip()), 2)
    except ValueError:
        return None


# ── CSV loader ────────────────────────────────────────────────────────────────

def load_csv(path: Path) -> dict[tuple[str, int], dict]:
    """
    Load a labels-format CSV into a dict keyed by (bill_id, line_no).
    Raises FileNotFoundError if the path does not exist.
    """
    rows: dict[tuple[str, int], dict] = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["bill_id"].strip(), int(row["line_no"]))
            rows[key] = row
    return rows


# ── Core comparison ───────────────────────────────────────────────────────────

def compare(labels: dict, preds: dict) -> dict:
    """
    Align labels and predictions on (bill_id, line_no) and score each field.

    Returns a results dict suitable for JSON serialisation.
    Keys include per-field counts, accuracy values, full-row accuracy,
    and a list of per-row detail records for the failure report.
    """
    # Counts
    matched  = {f: 0 for f in FIELDS}
    full_row = 0
    rows_detail: list[dict] = []

    label_keys = set(labels.keys())
    pred_keys  = set(preds.keys())

    matched_keys   = label_keys & pred_keys
    missing_in_pred = label_keys - pred_keys   # labelled but not predicted
    extra_in_pred   = pred_keys  - label_keys  # predicted but not labelled

    for key in sorted(matched_keys):
        lab = labels[key]
        pred = preds[key]

        bill_id, line_no = key

        # Normalise both sides
        norms = {
            "medicine": (norm_medicine(lab["medicine"]),  norm_medicine(pred.get("medicine"))),
            "batch":    (norm_batch(lab["batch"]),        norm_batch(pred.get("batch"))),
            "expiry":   (norm_expiry(lab["expiry"]),      norm_expiry(pred.get("expiry"))),
            "quantity": (norm_quantity(lab["quantity"]),  norm_quantity(pred.get("quantity"))),
            "rate":     (norm_rate(lab["rate"]),          norm_rate(pred.get("rate"))),
        }

        field_ok = {f: (norms[f][0] == norms[f][1]) for f in FIELDS}

        for f in FIELDS:
            if field_ok[f]:
                matched[f] += 1

        row_ok = all(field_ok.values())
        if row_ok:
            full_row += 1

        rows_detail.append({
            "bill_id":    bill_id,
            "line_no":    line_no,
            "full_match": row_ok,
            "fields":     {
                f: {
                    "ok":    field_ok[f],
                    "label": str(norms[f][0]),
                    "pred":  str(norms[f][1]),
                }
                for f in FIELDS
            },
        })

    # Rows present in labels but absent from predictions
    for key in sorted(missing_in_pred):
        lab = labels[key]
        rows_detail.append({
            "bill_id":    key[0],
            "line_no":    key[1],
            "full_match": False,
            "fields": {
                f: {"ok": False, "label": str(lab.get(f, "")), "pred": "MISSING"}
                for f in FIELDS
            },
        })

    total_label_rows = len(label_keys)
    total_aligned    = len(matched_keys)

    per_field_accuracy = {
        f: round(matched[f] / total_aligned, 4) if total_aligned else 0.0
        for f in FIELDS
    }
    full_row_accuracy = round(full_row / total_aligned, 4) if total_aligned else 0.0

    return {
        "total_label_rows":   total_label_rows,
        "total_pred_rows":    len(pred_keys),
        "aligned_rows":       total_aligned,
        "missing_in_pred":    len(missing_in_pred),
        "extra_in_pred":      len(extra_in_pred),
        "full_row_matches":   full_row,
        "full_row_accuracy":  full_row_accuracy,
        "per_field": {
            f: {
                "matches":  matched[f],
                "accuracy": per_field_accuracy[f],
            }
            for f in FIELDS
        },
        "rows": rows_detail,
    }


# ── Printer ───────────────────────────────────────────────────────────────────

def print_summary(results: dict, version: str) -> None:
    """Print a human-readable summary table to stdout."""
    pf = results["per_field"]
    print(f"\n{'='*50}")
    print(f"  Eval: {version}")
    print(f"  Label rows : {results['total_label_rows']}")
    print(f"  Pred  rows : {results['total_pred_rows']}")
    print(f"  Aligned    : {results['aligned_rows']}")
    print(f"  Missing    : {results['missing_in_pred']}  |  Extra: {results['extra_in_pred']}")
    print(f"{'─'*50}")
    print(f"  {'Field':<12}  {'Matches':>8}  {'Accuracy':>9}")
    print(f"  {'─'*12}  {'─'*8}  {'─'*9}")
    for f in FIELDS:
        print(f"  {f:<12}  {pf[f]['matches']:>8}  {pf[f]['accuracy']:>8.1%}")
    print(f"  {'─'*12}  {'─'*8}  {'─'*9}")
    print(f"  {'full row':<12}  {results['full_row_matches']:>8}  {results['full_row_accuracy']:>8.1%}")
    print(f"{'='*50}\n")


# ── Entry point ───────────────────────────────────────────────────────────────

def run(preds_path: Path, version: str) -> dict:
    """
    Load labels and predictions, compare them, save JSON, print summary.
    Returns the results dict (useful in tests).
    """
    labels = load_csv(LABELS_PATH)
    preds  = load_csv(preds_path)
    results = compare(labels, preds)
    results["version"] = version
    results["preds_path"] = str(preds_path)

    RESULTS_DIR.mkdir(exist_ok=True)
    out_path = RESULTS_DIR / f"{version}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    print_summary(results, version)
    print(f"Saved → {out_path}")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate extraction predictions against labels.")
    parser.add_argument("--preds",   required=True, help="Path to predictions CSV")
    parser.add_argument("--version", required=True, help="Short name saved as results/<version>.json")
    args = parser.parse_args()
    run(Path(args.preds), args.version)


if __name__ == "__main__":
    main()
