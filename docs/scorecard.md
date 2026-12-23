# 16-Point FDE Scorecard

This scorecard mirrors the standard FDE assessment rubric.  Fill in each cell
honestly.  Every score must be supported by evidence (a file path, a test name,
a screenshot, or a measured number).  Do not round up or estimate.

---

## Section 1 — Problem and data (4 points)

| # | Criterion | Max | Your score | Evidence |
|---|-----------|-----|------------|----------|
| 1.1 | Problem statement is clear: who is affected, what goes wrong, why it matters | 1 | | `docs/problem_statement.md` |
| 1.2 | At least one discovery session documented (names removed) | 1 | | `docs/discovery_notes_*.md` |
| 1.3 | Dataset described: source, size, labelling rules, known limits | 1 | | `data/DATA_README.md`, `docs/cleaning_notes.md` |
| 1.4 | Synthetic vs real data distinction is explicit; scores labelled accordingly | 1 | | `docs/agreed_metric.md §Baseline` |

**Section 1 total: __ / 4**

---

## Section 2 — Evaluation (3 points)

| # | Criterion | Max | Your score | Evidence |
|---|-----------|-----|------------|----------|
| 2.1 | Metric agreed and documented before building the LLM pipeline | 1 | | `docs/agreed_metric.md` |
| 2.2 | Baseline (no LLM) score measured and saved | 1 | | `results/baseline.json`, `results/baseline_failures.md` |
| 2.3 | Eval script is automated and reproducible (`python evals/eval.py ...`) | 1 | | `evals/eval.py`, CI step in `.github/workflows/ci.yml` |

**Section 2 total: __ / 3**

---

## Section 3 — Extraction pipeline (3 points)

| # | Criterion | Max | Your score | Evidence |
|---|-----------|-----|------------|----------|
| 3.1 | PDF text extraction without LLM (pdfplumber) | 1 | | `evals/baseline.py::extract_text_pdf` |
| 3.2 | OCR path for photo bills (Tesseract) | 1 | | `evals/baseline.py::extract_text_photo`, `app/extraction/ocr.py` |
| 3.3 | LLM called only when simpler extraction is insufficient; output validated against Pydantic schema | 1 | | `app/extraction/parser.py`, `app/llm/schemas.py` |

**Section 3 total: __ / 3**

---

## Section 4 — LLM design (3 points)

| # | Criterion | Max | Your score | Evidence |
|---|-----------|-----|------------|----------|
| 4.1 | PII masked before any text goes to the LLM | 1 | | `app/security/masking.py`, `app/llm/client.py::call_gemini` |
| 4.2 | Every LLM call logged (timestamp, tokens, cost, success/error) | 1 | | `app/db/models.py::LLMLog`, `app/llm/client.py` |
| 4.3 | Date math and totals are plain Python, never the LLM | 1 | | `app/expiry/checker.py`, `app/claims/drafter.py` |

**Section 4 total: __ / 3**

---

## Section 5 — Safety and human control (2 points)

| # | Criterion | Max | Your score | Evidence |
|---|-----------|-----|------------|----------|
| 5.1 | No claim is sent externally without explicit human approval in the UI | 1 | | `ui/app.py::Approve Claim page`, `app/api/routes.py::approve_claim` |
| 5.2 | Secrets are in `.env` (git-ignored); `.env.example` is committed | 1 | | `.gitignore`, `.env.example` |

**Section 5 total: __ / 2**

---

## Section 6 — Engineering quality (1 point)

| # | Criterion | Max | Your score | Evidence |
|---|-----------|-----|------------|----------|
| 6.1 | Tests pass in CI; meaningful commit messages; no secrets in history | 1 | | `tests/`, `.github/workflows/ci.yml`, `git log --oneline` |

**Section 6 total: __ / 1**

---

## Grand total: __ / 16

---

## Notes and gaps

(List anything you have not yet completed and your plan to close each gap.)

| Gap | Plan | Target date |
|-----|------|-------------|
| | | |
