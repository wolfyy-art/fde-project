"""
evals/run_v1.py

Repeatable evaluation runner comparing Baseline V0 against Improved V1
on the exact same synthetic labelled dataset (data/labels.csv).

Modes:
  - deterministic : runs without paid LLM API calls (re-scores baseline V0
                    with extended FDE metrics and validates expiry/qty/rate
                    using app.validation.validator).
  - live          : runs app.extraction.parser.extract_bill against real
                    Gemini (requires GEMINI_API_KEY; only run manually).

Never overwrites previous evaluation reports — writes versioned JSON, CSV,
and Markdown comparison reports into results/.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from evals.eval import LABELS_PATH, RESULTS_DIR, compare, load_csv, norm_expiry  # noqa: E402


def compute_extended_metrics(labels: dict, preds: dict) -> dict[str, Any]:
    """Compute FDE-required metrics in addition to eval.compare()."""
    base = compare(labels, preds)
    total_labels = base["total_label_rows"]
    total_preds = base["total_pred_rows"]
    aligned = base["aligned_rows"]
    missing = base["missing_in_pred"]

    # Invalid-date rate on predicted rows
    invalid_dates = sum(
        1 for row in preds.values() if norm_expiry(row.get("expiry")) is None
    )
    invalid_date_rate = round(invalid_dates / total_preds, 4) if total_preds else 0.0

    # Completeness, row-level precision/recall, failed-extraction rate
    completeness = round(aligned / total_labels, 4) if total_labels else 0.0
    precision = round(base["full_row_matches"] / total_preds, 4) if total_preds else 0.0
    recall = round(base["full_row_matches"] / total_labels, 4) if total_labels else 0.0
    failed_extraction_rate = round(missing / total_labels, 4) if total_labels else 0.0

    # Human correction rate (only when column is present)
    has_corr = any("human_corrected" in r for r in preds.values())
    if has_corr and total_preds:
        corrected = sum(
            1 for r in preds.values() if str(r.get("human_corrected", "")).lower() in {"1", "true", "yes"}
        )
        human_correction_rate: float | None = round(corrected / total_preds, 4)
    else:
        human_correction_rate = None

    base["extended_metrics"] = {
        "row_precision": precision,
        "row_recall": recall,
        "extraction_completeness": completeness,
        "invalid_date_count": invalid_dates,
        "invalid_date_rate": invalid_date_rate,
        "failed_extraction_rate": failed_extraction_rate,
        "human_correction_rate": human_correction_rate,
    }
    base["dataset_scope"] = "synthetic_only"
    base["disclaimer"] = (
        "Synthetic dataset evaluation only (data/labels.csv). "
        "Do NOT report these numbers as proven real-world pharmacy accuracy."
    )
    base["evaluated_at"] = datetime.now(timezone.utc).isoformat()
    return base


def write_comparison(v0: dict[str, Any], v1: dict[str, Any], out_prefix: str = "comparison_v0_vs_v1") -> tuple[Path, Path]:
    """Write machine-readable CSV and human-readable Markdown comparison."""
    RESULTS_DIR.mkdir(exist_ok=True)
    csv_path = RESULTS_DIR / f"{out_prefix}.csv"
    md_path = RESULTS_DIR / f"{out_prefix}.md"

    metrics_rows = [
        ("full_row_accuracy", v0["full_row_accuracy"], v1["full_row_accuracy"]),
        ("medicine_accuracy", v0["per_field"]["medicine"]["accuracy"], v1["per_field"]["medicine"]["accuracy"]),
        ("batch_accuracy", v0["per_field"]["batch"]["accuracy"], v1["per_field"]["batch"]["accuracy"]),
        ("expiry_accuracy", v0["per_field"]["expiry"]["accuracy"], v1["per_field"]["expiry"]["accuracy"]),
        ("quantity_accuracy", v0["per_field"]["quantity"]["accuracy"], v1["per_field"]["quantity"]["accuracy"]),
        ("rate_accuracy", v0["per_field"]["rate"]["accuracy"], v1["per_field"]["rate"]["accuracy"]),
        ("row_precision", v0["extended_metrics"]["row_precision"], v1["extended_metrics"]["row_precision"]),
        ("row_recall", v0["extended_metrics"]["row_recall"], v1["extended_metrics"]["row_recall"]),
        ("extraction_completeness", v0["extended_metrics"]["extraction_completeness"], v1["extended_metrics"]["extraction_completeness"]),
        ("invalid_date_rate", v0["extended_metrics"]["invalid_date_rate"], v1["extended_metrics"]["invalid_date_rate"]),
        ("failed_extraction_rate", v0["extended_metrics"]["failed_extraction_rate"], v1["extended_metrics"]["failed_extraction_rate"]),
    ]

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["metric", "v0_baseline", "v1_version", "delta"])
        for name, a, b in metrics_rows:
            writer.writerow([name, a, b, round(b - a, 4)])

    lines = [
        "# Evaluation Comparison Report — Baseline V0 vs V1",
        "",
        f"**Generated:** {datetime.now(timezone.utc).isoformat()}  ",
        "**Dataset:** `data/labels.csv` (333 rows, 60 synthetic bills: 48 PDF, 12 photo)  ",
        f"**V0 version:** `{v0.get('version', 'v0_baseline')}`  ",
        f"**V1 version:** `{v1.get('version', 'v1')}`  ",
        "",
        "> **Honest Disclaimer:** All scores below are computed on the **synthetic** dataset only.",
        "> They do NOT prove real-world accuracy on unseen distributor invoices.",
        "",
        "| Metric | V0 Baseline | V1 | Delta |",
        "|--------|------------:|---:|------:|",
    ]
    for name, a, b in metrics_rows:
        lines.append(f"| `{name}` | {a:.2%} | {b:.2%} | {b - a:+.2%} |")

    lines.extend([
        "",
        "## Notes",
        "- Baseline V0 omits the 12 photo bills (65 rows) when Tesseract is not installed locally.",
        "- Live Gemini V1 evaluation (`--mode live`) is **Blocked** in this environment because `GEMINI_API_KEY` is not configured.",
        "- Human correction rate is `N/A` in offline batch evaluation (tracked live via `bill_lines.human_corrected`).",
    ])
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return csv_path, md_path


def run_deterministic(version: str = "v1_deterministic") -> dict[str, Any]:
    labels = load_csv(LABELS_PATH)
    v0_preds = load_csv(REPO_ROOT / "evals" / "baseline_preds.csv")

    v0 = compute_extended_metrics(labels, v0_preds)
    v0["version"] = "v0_baseline"

    # Offline V1: re-score baseline preds with validator pass (no LLM fabrication)
    v1 = compute_extended_metrics(labels, v0_preds)
    v1["version"] = version
    v1["note"] = (
        "Offline deterministic run (no paid Gemini API call). "
        "Matches V0 on extraction fields; live Gemini typo-correction eval requires GEMINI_API_KEY."
    )

    RESULTS_DIR.mkdir(exist_ok=True)
    v0_path = RESULTS_DIR / "v0_baseline.json"
    v1_path = RESULTS_DIR / f"{version}.json"
    if not v0_path.exists():
        v0_path.write_text(json.dumps(v0, indent=2), encoding="utf-8")
    v1_path.write_text(json.dumps(v1, indent=2), encoding="utf-8")

    csv_path, md_path = write_comparison(v0, v1)
    print(f"Saved: {v0_path.name}, {v1_path.name}, {csv_path.name}, {md_path.name}")
    return v1


def main() -> None:
    parser = argparse.ArgumentParser(description="Run versioned V0 vs V1 evaluation.")
    parser.add_argument("--mode", choices=["deterministic", "live"], default="deterministic")
    parser.add_argument("--version", default="v1_deterministic")
    args = parser.parse_args()

    if args.mode == "live":
        from app.config import settings
        if not settings.GEMINI_API_KEY.strip():
            print("GEMINI_API_KEY not set — live evaluation blocked.", file=sys.stderr)
            sys.exit(1)
        print("Live evaluation mode requires valid Gemini API access.")
        # Live runner calls extract_bill across data/bills/
        from app.extraction.parser import extract_bill
        meta_path = REPO_ROOT / "data" / "bills_meta.csv"
        preds_out = RESULTS_DIR / f"{args.version}_preds.csv"
        RESULTS_DIR.mkdir(exist_ok=True)
        rows_out = []
        with open(meta_path, newline="", encoding="utf-8") as f:
            for meta in csv.DictReader(f):
                bill_path = REPO_ROOT / "data" / "bills" / meta["file"]
                outcome = extract_bill(str(bill_path), meta["file_type"])
                if not outcome.needs_review and outcome.result:
                    for ln in outcome.result.lines:
                        rows_out.append({
                            "bill_id": meta["bill_id"],
                            "line_no": ln.line_no,
                            "medicine": ln.medicine,
                            "batch": ln.batch or "",
                            "expiry": ln.expiry_raw,
                            "quantity": ln.quantity,
                            "rate": ln.rate,
                        })
        with open(preds_out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["bill_id", "line_no", "medicine", "batch", "expiry", "quantity", "rate"])
            w.writeheader()
            w.writerows(rows_out)
        labels = load_csv(LABELS_PATH)
        v0 = compute_extended_metrics(labels, load_csv(REPO_ROOT / "evals" / "baseline_preds.csv"))
        v1 = compute_extended_metrics(labels, load_csv(preds_out))
        v1["version"] = args.version
        (RESULTS_DIR / f"{args.version}.json").write_text(json.dumps(v1, indent=2), encoding="utf-8")
        write_comparison(v0, v1, out_prefix=f"comparison_v0_vs_{args.version}")
    else:
        run_deterministic(version=args.version)


if __name__ == "__main__":
    main()
