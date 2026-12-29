# Evaluation Comparison Report — Baseline V0 vs V1

**Generated:** 2026-12-29T14:34:57.098544+00:00  
**Dataset:** `data/labels.csv` (333 rows, 60 synthetic bills: 48 PDF, 12 photo)  
**V0 version:** `v0_baseline`  
**V1 version:** `v1_deterministic`  

> **Honest Disclaimer:** All scores below are computed on the **synthetic** dataset only.
> They do NOT prove real-world accuracy on unseen distributor invoices.

| Metric | V0 Baseline | V1 | Delta |
|--------|------------:|---:|------:|
| `full_row_accuracy` | 84.33% | 84.33% | +0.00% |
| `medicine_accuracy` | 84.33% | 84.33% | +0.00% |
| `batch_accuracy` | 100.00% | 100.00% | +0.00% |
| `expiry_accuracy` | 100.00% | 100.00% | +0.00% |
| `quantity_accuracy` | 100.00% | 100.00% | +0.00% |
| `rate_accuracy` | 100.00% | 100.00% | +0.00% |
| `row_precision` | 84.33% | 84.33% | +0.00% |
| `row_recall` | 67.87% | 67.87% | +0.00% |
| `extraction_completeness` | 80.48% | 80.48% | +0.00% |
| `invalid_date_rate` | 0.00% | 0.00% | +0.00% |
| `failed_extraction_rate` | 19.52% | 19.52% | +0.00% |

## Notes
- Baseline V0 omits the 12 photo bills (65 rows) when Tesseract is not installed locally.
- Live Gemini V1 evaluation (`--mode live`) is **Blocked** in this environment because `GEMINI_API_KEY` is not configured.
- Human correction rate is `N/A` in offline batch evaluation (tracked live via `bill_lines.human_corrected`).
