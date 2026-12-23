# Baseline Failure Report

**Eval version:** `baseline`
**Predictions file:** `evals/baseline_preds.csv`
**Run date:** 2026-12-23
**Note:** All numbers come from `results/baseline.json`. This is a synthetic-data
eval; real-bill accuracy must be measured separately.

---

## Summary

| Metric | Value |
|--------|-------|
| Label rows (ground truth) | 333 |
| Predicted rows | 268 |
| Aligned rows | 268 |
| Missing rows (not predicted) | 65 |
| medicine accuracy | 84.3% (226/268) |
| batch accuracy | 100.0% (268/268) |
| expiry accuracy | 100.0% (268/268) |
| quantity accuracy | 100.0% (268/268) |
| rate accuracy | 100.0% (268/268) |
| **Full-row accuracy** | **84.3% (226/268)** |

The baseline extracts batch, expiry, quantity and rate perfectly on every
aligned row.  Every full-row failure is caused by a medicine name typo.

---

## Failure pattern 1 — Medicine name typos (42 rows, 100 % of mismatches)

The printed bill carries a deliberately mutated name (drop, swap, or double a
character).  The baseline copies the printed name verbatim; the label stores
the correct name.  This is by design and is the main extraction problem the
LLM pipeline must solve.

The 42 failing rows span all four layouts and all five distributors — typos are
layout-agnostic.  Examples:

| Bill | Layout | Printed (pred) | Correct (label) | Mutation |
|------|--------|----------------|-----------------|----------|
| B001 L1 | A | `Amoxicilin 500mg Cap` | `Amoxicillin 500mg Cap` | drop `l` |
| B001 L3 | A | `Levoceetirizine 5mg Tab` | `Levocetirizine 5mg Tab` | double `e` |
| B004 L4 | C | `Betadnie Ointment 20g` | `Betadine Ointment 20g` | swap `ni`→`nie` |
| B024 L6 | A | `Insuin Glargine 100IU/ml Vial` | `Insulin Glargine 100IU/ml Vial` | drop `l` |
| B046 L5 | C | `Alodipine 5mg Tab` | `Amlodipine 5mg Tab` | drop `m` |
| B060 L1 | B | `Pntoprazole 40mg Tab` | `Pantoprazole 40mg Tab` | drop `a` |

**Root cause:** pure regex/text copy — no fuzzy matching or spelling correction.

**Fix required:** the LLM extraction step should return the correct clean name
even when the bill has a typo.  The eval metric counts this as a failure because
typo correction is part of the extraction task (see `docs/cleaning_notes.md §2`).

---

## Failure pattern 2 — Photo bills (65 rows, 12 bills, all missing)

Tesseract is not installed in the current development environment.  Every photo
bill (file type `photo`, 12 bills, 65 label rows) produced zero predictions.

| Bill | Layout | Missing rows | Messy flags |
|------|--------|-------------|-------------|
| B002 | A | 5 | expiry_style_1/3/4; lowercase; typo |
| B007 | B | 6 | expiry_style_1/2/3/4; missing_batch |
| B008 | C | 8 | expiry_style_0/1/2/3 |
| B009 | D | 8 | expiry_style_0/1/2/3/4; missing_batch; typo |
| B015 | C | 3 | expiry_style_2/3; missing_batch |
| B016 | C | 3 | expiry_style_0/1; typo |
| B018 | A | 6 | expiry_style_1/3/4; lowercase; missing_batch; typo |
| B041 | D | 6 | expiry_style_0/1/2/3/4 |
| B044 | B | 4 | expiry_style_0/4; lowercase |
| B048 | B | 4 | expiry_style_0/2/4; typo |
| B052 | B | 4 | expiry_style_0/1/3 |
| B057 | A | 8 | expiry_style_0/1/3/4; missing_batch; typo |

**Root cause:** `tesseract` binary not on PATH on the Windows development machine.

**Fix:** install Tesseract (`choco install tesseract` on Windows, or
`apt-get install tesseract-ocr` in Docker) and re-run.  The regex parsers are
already wired — OCR text feeds the same layout parsers as PDF text.  Accuracy
on photo bills will be lower than PDF due to rotation, blur and noise.

---

## What the baseline gets right

- **Batch:** 100 % — batch tokens are unambiguous short alphanumerics; the regex
  captures them exactly and `norm_batch` maps `-` to `""` as expected.
- **Expiry:** 100 % — all five expiry formats are matched by `_EXP_PAT` and
  `normalise_expiry()` converts them to `YYYY-MM` correctly.
- **Quantity:** 100 % — integers (layout A/B/C) and `N STR` (layout D) are
  parsed without error.
- **Rate:** 100 % — `\d+\.\d{2}` anchoring is reliable across all layouts.
- **Layout C column reorder:** handled correctly (QTY first, EXP before BATCH).
- **Layout D pack suffixes:** stripped before storing the medicine name.
- **Layout D scheme lines:** filtered before attempting to parse.

---

## Adjusted accuracy (PDF-only bills)

Excluding the 12 photo bills from denominator:

| Metric | Value |
|--------|-------|
| PDF label rows | 268 |
| Predicted PDF rows | 268 |
| Medicine accuracy (PDF only) | 84.3% (226/268) |
| Full-row accuracy (PDF only) | 84.3% (226/268) |

All 42 PDF failures are typo-induced medicine name mismatches.  When Tesseract
is added, the overall row count will rise to 333; photo OCR accuracy will
further reduce the medicine and full-row scores.

---

## Next steps

1. Install Tesseract and re-run to populate photo-bill predictions.
2. Use the LLM extraction step to correct typos in medicine names (expected
   to push medicine and full-row accuracy above 95 %).
3. Track real-bill accuracy separately once mentor-supplied bills are added.
