# Agreed Evaluation Metric

## Primary metric: full-row accuracy on aligned rows

A predicted row is a **full match** when all five fields match simultaneously
after normalisation:

| Field | Normalisation before comparison |
|-------|--------------------------------|
| `medicine` | strip, lowercase, collapse whitespace |
| `batch` | strip, uppercase; `"-"` / `"–"` / `None` → `""` |
| `expiry` | `normalise_expiry()` → `YYYY-MM`; `None` if unrecognised |
| `quantity` | cast to `int` |
| `rate` | cast to `float`, round to 2 dp |

**Formula:**

```
full_row_accuracy = full_row_matches / aligned_rows
```

where `aligned_rows` = rows present in both labels and predictions
(keyed on `bill_id` + `line_no`).

Missing rows (in labels but not in predictions) reduce `aligned_rows` and
are listed separately as `missing_in_pred`.  They are not counted as matches.

## Secondary metrics (reported alongside primary)

Per-field accuracy for each of medicine, batch, expiry, quantity, rate.
These identify *which* field is driving failures — useful for diagnosing
whether the problem is OCR, expiry parsing, or name cleaning.

## Why this metric

- It is interpretable: "X % of bill lines were extracted completely correctly."
- It penalises every kind of error equally: a wrong expiry is as bad as a
  wrong medicine name.
- Per-field breakdown lets us credit partial wins (e.g. 100 % expiry accuracy
  on PDFs even when medicine names have typos).

## What is not measured here

- **Recall at bill level:** whether the system extracted the right *number* of
  lines from each bill.  `missing_in_pred` counts this but it is not rolled
  into the primary metric.
- **Latency and cost:** logged per LLM call in the `llm_logs` database table.
  Report p50/p95 latency and total cost separately.
- **Claim quality:** the return-claim draft is assessed by human review, not
  automatically.

## Baseline (synthetic data, PDF bills only, no Tesseract)

| Metric | Baseline score |
|--------|---------------|
| Full-row accuracy | 84.3 % (226 / 268 aligned) |
| medicine | 84.3 % |
| batch | 100.0 % |
| expiry | 100.0 % |
| quantity | 100.0 % |
| rate | 100.0 % |
| Missing rows (photo bills) | 65 / 333 (19.5 %) |

The 15.7 % medicine failure rate is entirely typos — names copied verbatim
from the bill instead of corrected.  The LLM step is expected to fix this.

## Target (end of project, synthetic eval)

| Metric | Target |
|--------|--------|
| Full-row accuracy (PDF + OCR) | ≥ 90 % |
| medicine accuracy | ≥ 92 % |
| Missing rows (all file types) | ≤ 5 % |

Targets are aspirational.  Report actual numbers from `results/` — do not
invent or round up scores.
