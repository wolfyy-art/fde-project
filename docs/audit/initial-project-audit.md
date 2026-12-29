# Initial Project Audit — Pharmacy Expiry Rescue

**Audit Date:** 2026-12-29  
**Repository:** `https://github.com/wolfyy-art/fde-project.git`  
**Default Branch:** `master` (local HEAD `75ebfbd`, 3 commits ahead of `origin/master` at `089ba03`)  
**Working Branch Created:** `feature/fde-phase2-and-observability` (branched from `75ebfbd`)  
**Auditor Note:** Every finding below is verified against actual source files, Git state, executed tests, and installed SDK/tooling. No previous report was assumed accurate without inspection.

---

## 1. Git State & Uncommitted Changes

- `master` is **3 commits ahead** of `origin/master`:
  - `742324a` — `feat(A1): update DB models (sha256, confidence, shelf_qty, needs_review, llm_log FK); Alembic init; 24 model tests`
  - `7e1413d` — `feat(A2): lazy LLM client, confidence in ExtractedLine schema, retry+timeout, PII masking tests; 20 tests (G10-G12)`
  - `75ebfbd` — `feat(A3): extraction pipeline with ExtractionOutcome, vision fallback, needs_review; 26 tests (G13-G14)`
- **Uncommitted working-tree changes (preserved, not overwritten):**
  - Modified: `app/api/routes.py` (implements `POST /bills/upload` and `GET /bills/{bill_id}`)
  - Untracked: `app/db/crud.py` (async CRUD helpers for `Bill`, `BillLine`, `LLMLog`)
  - Untracked: `tests/test_upload.py` (API integration tests for upload/get/duplicate check)
  - Deleted: `evals/.gitkeep`, `tests/.gitkeep`
- Local author in Git config is placeholder `FDE Student <student@example.com>`.
- No `.env` file exists locally (only `.env.example`).

---

## 2. Existing Architecture

```text
[Streamlit UI: ui/app.py]  --(planned HTTP)-->  [FastAPI: app/main.py -> app/api/routes.py]
                                                        │
                         ┌──────────────────────────────┼──────────────────────────────┐
                         ▼                              ▼                              ▼
              [app/extraction/]                  [app/validation/]              [app/db/]
              - pdf_reader.py (pdfplumber)       - expiry_normaliser.py         - models.py (SQLAlchemy 2.0)
              - ocr.py (pytesseract)             - validator.py                 - session.py (asyncpg)
              - parser.py (orchestrator)                                        - crud.py (untracked)
                         │
                         ▼
                  [app/llm/]                     [app/security/masking.py]
                  - client.py (google-genai)     - GSTIN / phone / DL masking
                  - schemas.py (Pydantic)
                         │
                         ▼
          [app/expiry/checker.py]  ──►  [app/claims/drafter.py]
                (plain Python)             (Gemini prose + Python totals)

Infrastructure: Dockerfile, docker-compose.yml (db, api, ui), .github/workflows/ci.yml, alembic/
Evals: evals/baseline.py, evals/eval.py, results/baseline.json, results/baseline_failures.md
Dataset: data/bills/ (48 PDFs + 12 photo JPGs), data/bills_meta.csv (60), data/labels.csv (333 rows)
```

---

## 3. Existing Folder Structure

```text
.github/workflows/ci.yml
alembic/ (env.py, script.py.mako, versions/07bac256e735_initial_schema.py)
app/
  api/routes.py
  claims/drafter.py
  db/ (models.py, session.py, crud.py [untracked])
  expiry/checker.py
  extraction/ (ocr.py, parser.py, pdf_reader.py)
  llm/ (client.py, schemas.py)
  security/masking.py
  validation/ (expiry_normaliser.py, validator.py)
  config.py, main.py
data/
  bills/ (B001..B060: 48 .pdf, 12 .jpg)
  bills_meta.csv, labels.csv, DATA_README.md
docs/ (agreed_metric.md, cleaning_notes.md, discovery_notes_template.md, guardrail_checklist.md, problem_statement.md, scorecard.md)
evals/ (baseline.py, baseline_preds.csv, eval.py)
results/ (baseline.json, baseline_failures.md)
tests/ (test_baseline.py, test_eval.py, test_extraction.py, test_llm.py, test_models.py, test_upload.py [untracked])
ui/app.py
Root: .env.example, .gitignore, alembic.ini, docker-compose.yml, Dockerfile, pyproject.toml
```

Root-level ignored/legacy files present on disk (in `.gitignore`): `bills_meta.csv`, `labels.csv`, `DATA_README.md`, `generate_synthetic_bills.py`, `synthetic_bills.zip`, empty `synthetic_bills/`.  
**Missing:** Root `README.md`, `CHANGELOG.md`, `docs/monitoring/`, `docs/testing/`, `monitoring/` configs (Prometheus/Grafana).

---

## 4. Implemented Features (Verified)

| Feature | Files | Verification Status |
|---------|-------|---------------------|
| Problem statement & agreed metric docs | `docs/problem_statement.md`, `docs/agreed_metric.md`, `docs/cleaning_notes.md` | Present and consistent with dataset |
| Expiry normaliser (5 formats -> `YYYY-MM`) | `app/validation/expiry_normaliser.py` | Verified via `tests/test_eval.py` (passed) |
| Line validator (name, expiry, qty, rate) | `app/validation/validator.py` | Exists, clean, **not yet wired** into upload/CRUD pipeline |
| Baseline regex extractor (4 layouts) | `evals/baseline.py`, `evals/baseline_preds.csv` | PDF-only baseline verified: 84.3% full-row (226/268 aligned), 65 photo rows missing |
| Eval comparison script | `evals/eval.py` | Verified via `tests/test_eval.py` (passed) |
| SQLAlchemy ORM models (6 tables) | `app/db/models.py` | Verified via `tests/test_models.py` (24 passed on in-memory SQLite) |
| PII masking (GSTIN, phone, drug licence) | `app/security/masking.py` | Verified via `tests/test_llm.py` |
| Pydantic LLM schemas (`ExtractedLine`, `ExtractionResult`, `ClaimDraft`) | `app/llm/schemas.py` | Verified via `tests/test_llm.py` |
| Lazy Gemini client wrapper + retry | `app/llm/client.py` | Unit tests pass with mocks; **contains real-API bugs** (see §6) |
| PDF text reader & graceful OCR wrapper | `app/extraction/pdf_reader.py`, `app/extraction/ocr.py` | Verified via `tests/test_extraction.py` |
| Extraction orchestrator (`ExtractionOutcome`, vision fallback, `needs_review`) | `app/extraction/parser.py` | Verified via mocked `tests/test_extraction.py` |
| Expiry window arithmetic (plain Python) | `app/expiry/checker.py` | Exists; **no unit tests yet** and docstring/semantics need clarification |
| Claim prose drafter (Python totals + Gemini prose) | `app/claims/drafter.py` | Exists; **no unit tests yet**, not wired to API/DB |

---

## 5. Incomplete / Partially Completed Features

- **Bill upload & retrieval (`app/api/routes.py`, `app/db/crud.py`):** Uncommitted work exists, but lacks file-size limits, empty-file check, magic-byte validation, `raw_text` persistence, invoice number/date extraction, validation execution (`validator.py`), confidence threshold flagging, duplicate invoice-number detection, and proper async eager-loading.
- **Line review & correction API/UI:** No endpoints or UI to view extracted lines, edit typos/fields, confirm `shelf_qty`, or record human corrections.
- **Near-expiry endpoint:** `GET /api/v1/expiry/near` returns `501 Not Implemented`.
- **Claims workflow:** `POST /api/v1/claims/draft` and `POST /api/v1/claims/{claim_id}/approve` return `501 Not Implemented`. No reject, list, get, or export endpoints exist.
- **External integrations:** Zero external integrations exist (no Google Sheets export, no Gmail draft/notification).
- **Streamlit UI (`ui/app.py`):** Pure placeholder pages with hardcoded warnings; makes no HTTP calls to the FastAPI backend.
- **Discovery:** Only an unfilled `docs/discovery_notes_template.md` exists (no completed notes; will document workflow/problem requirements honestly without fabricating interviews).
- **Guardrail checklist:** `G15`–`G19` are still unchecked (`⬜`) in `docs/guardrail_checklist.md`.
- **Database models:** `Bill` lacks `invoice_number` and `invoice_total`/review metadata; `Claim` lacks `rejected_at`, `rejected_by`, `rejection_reason`, `sent_at`, `total_items`, `total_value`, export metadata, and linked `ReturnItem`/`BillLine` records (needed for duplicate-claim prevention); no `AuditLog` table exists; `Distributor` has no seed/CRUD endpoints.
- **AI Evaluation V1:** Only `baseline` (no-LLM, PDF-only) results exist (`results/baseline.json`). No V1 evaluation, no precision/recall, no invalid-date/failed-extraction/human-correction rates, no versioned CSV comparison report.
- **Observability:** No Prometheus `/metrics` endpoint, no structured JSON logging, no Grafana/Prometheus/cAdvisor/Node Exporter stack or dashboards.
- **Testing & Reports:** Missing `tests/unit/`, `integration/`, `api/`, `security/`, `ai/`, `evaluation/`, `e2e/` organization; missing `docs/testing/*` register and reports; missing Locust load test.
- **Handover docs:** Missing `README.md`, `CHANGELOG.md`, architecture diagram, case study, installation/user/deployment guides, runbook, demo instructions, monitoring guide.

---

## 6. Broken Features & Concrete Bugs Found

1. **CRITICAL — `gemini-1.5-flash` is deprecated and retired:** Verified via web search against Google Gemini API docs; `gemini-1.5-flash` returns `404 Not Found`. Currently configured in `app/config.py`, `.env.example`, and `.github/workflows/ci.yml`. Current stable Flash model is `gemini-3.8-flash` (with `gemini-3.5-flash-lite` as a lightweight option).
2. **CRITICAL — Invalid `google-genai` timeout config:** Both `app/llm/client.py` (`_call_once`) and `app/extraction/parser.py` (`_gemini_vision_call`) pass `config={"timeout": 30}`. Verified against installed `google-genai 3.5.0`: `GenerateContentConfig` has **no `timeout` field** — it uses `http_options` (`types.HttpOptions(timeout=...)`). Real API calls would fail config validation.
3. **CRITICAL — Failed LLM calls lose their audit log:** `app/llm/client.py::call_gemini` constructs `log_dict` inside `except Exception`, logs a warning, and **re-raises without returning or attaching `log_dict`**, so failed attempts are never persisted to `llm_logs`.
4. **HIGH — Async lazy-load crash on duplicate upload (`app/api/routes.py`):** `get_bill_by_sha256` does not eager-load `Bill.lines`, so `len(existing.lines)` triggers a SQLAlchemy async `MissingGreenlet` error against real async sessions.
5. **HIGH — Validation bypassed in `app/db/crud.py`:** `create_bill_lines` hardcodes `is_valid=True, flagged=False` and never calls `validator.py`, confidence threshold checks, `expiry >= bill_date`, or `qty * rate` checks. Also saves `raw_text=""` because `ExtractionOutcome` does not return `raw_text`.
6. **HIGH — `tests/test_upload.py` fails to collect:** `ModuleNotFoundError: No module named 'greenlet'` (and `aiosqlite`, `pytest-asyncio`, `pytest-cov`, `httpx` are missing locally). Also `pyproject.toml` does not list `aiosqlite` in `dev` dependencies or `psycopg2-binary` in runtime dependencies (needed by `alembic/env.py`).
7. **HIGH — Alembic migration PK/FK type mismatch:** `alembic/versions/07bac256e735_initial_schema.py` creates `bills.id`, `bill_lines.id`, `return_items.id`, `claims.id`, `llm_logs.id` as `BigInteger`, while `bill_lines.bill_id` FK and `llm_logs.bill_id` FK are `Integer`, and `app/db/models.py` declares all PKs as `Integer`.
8. **HIGH — CI workflow branch mismatch & broken artifact:** `.github/workflows/ci.yml` triggers on `[main, develop]` instead of `master`, uploads `htmlcov/` without passing `--cov-report=html`, has no Ruff/security/Docker jobs, and doesn't run JUnit XML output.
9. **MEDIUM — `pyproject.toml` metadata issues:** `requires-python = ">=3.12"` mismatches local Python `3.11.0`; `build-backend = "setuptools.backends.legacy:build"` is non-standard (should be `setuptools.build_meta`).
10. **MEDIUM — Deprecated Pydantic v1 & FastAPI hooks:** `app/api/routes.py` uses `class Config: from_attributes = True` (deprecated in Pydantic v2) and `app/main.py` uses `@app.on_event("startup")` (deprecated in FastAPI; use `lifespan`).
11. **MEDIUM — `app/claims/drafter.py` markdown-fence vulnerability:** Uses raw `json.loads(response_text)` without stripping markdown fences or using structured output (`response_schema`).
12. **MEDIUM — `app/expiry/checker.py` semantics:** `is_within_return_window` checks `0 <= days_until_expiry <= return_window_days` (expiring soon), while the docstring describes `today <= return_deadline` (`expiry - return_window_days`). Return-window logic must clearly distinguish *approaching return deadline*, *within return window*, and *expired / past deadline*.
13. **LOW — Unused code:** `b64` in `app/extraction/parser.py`, `normalise_expiry` import in `parser.py`, `datetime` import in `app/db/crud.py`, `RetryError` import and unused `_settings` in `app/llm/client.py`, `Path` import in `app/api/routes.py`.
14. **LOW — Missing `alembic` / `evals` / `tests` in Docker:** `Dockerfile` installs `.[dev]`, runs as root, has no `HEALTHCHECK`, and does not copy `alembic/` or `alembic.ini`.

---

## 7. Existing Tests & Actual Execution Results

Executed on 2026-12-29 with `C:\Users\mayan\AppData\Local\Programs\Python\Python311\python.exe` (`pytest 9.2.0`):

- **Full `pytest` run:** Failed during collection — `ERROR tests/test_upload.py` (`ModuleNotFoundError: No module named 'greenlet'`).
- **Remaining 5 test files (`test_baseline.py`, `test_eval.py`, `test_extraction.py`, `test_llm.py`, `test_models.py`):**
  - **141 passed, 2 skipped, 0 failed, 1 warning** (`1.49s`).
  - Skipped: `TestRunIntegration::test_run_produces_csv` and `test_pdf_bills_extracted` (no `tesseract` installed locally).
  - Warning: `PytestConfigWarning: Unknown config option: asyncio_mode` (`pytest-asyncio` not installed).
- **Local tools checked:**
  - `python` 3.11.0: installed
  - `pytest` 9.2.0: installed
  - `docker` 29.9.2 / Compose v5.6.1: CLI installed, **daemon not currently running**
  - `git`: installed
  - `ruff`, `gitleaks`, `trivy`, `locust`, `tesseract`, `streamlit`, `httpx`, `aiosqlite`, `greenlet`, `pytest-asyncio`, `pytest-cov`: **NOT installed** on local host

---

## 8. Existing Integrations

- **Google Gemini (`google-genai 3.5.0`):** Wrapped in `app/llm/client.py`, invoked by `app/extraction/parser.py` and `app/claims/drafter.py`. Currently unusable with live API due to retired `gemini-1.5-flash` and invalid `config={"timeout": 30}`. No `GEMINI_API_KEY` is configured locally.
- **Google Sheets / Gmail:** **Not implemented.**

---

## 9. Database & Migration Status

- **Engine:** PostgreSQL 16 (Docker Compose) via `asyncpg`; SQLite used in tests.
- **Migration:** Single initial migration `07bac256e735_initial_schema.py` exists. **Has never been run locally** (no live Postgres / Docker daemon off). Has PK/FK `BigInteger` vs `Integer` mismatch against `app/db/models.py`.
- **Missing schema support:** `invoice_number` on `bills`, rejection/export/totals on `claims`, `claim_items` join table (for duplicate-claim prevention), `audit_logs` table, and `bill_lines` correction/review tracking.
- **Dependency gap:** `alembic/env.py` converts `+asyncpg` → `+psycopg2`, but `psycopg2-binary` is missing from `pyproject.toml`.

---

## 10. DevOps Status

- `Dockerfile`: Installs `tesseract-ocr`, `poppler-utils`, and `.[dev]`; runs as **root**; no `HEALTHCHECK`; missing `alembic/` and `alembic.ini`.
- `docker-compose.yml`: Obsolete `version: "3.9"`; single dev-oriented compose file with hardcoded `pharmacy:pharmacy`, exposed `5432:5432`, `--reload`, missing `restart` policies, missing API/UI healthchecks, missing monitoring services, and hard dependency on `.env`.
- `.github/workflows/ci.yml`: Targets wrong branches (`main`, `develop` instead of `master`); missing `--cov-report=html`, JUnit XML, Gitleaks, Trivy, Docker build/scan, and separate manual eval workflow.
- **Monitoring stack:** Not implemented (no Prometheus, Grafana, cAdvisor, Node Exporter).

---

## 11. Security Issues

1. **No file-size limit or magic-byte check** on `POST /api/v1/bills/upload` (DoS / spoofed `Content-Type` risk).
2. **Hardcoded default DB credentials** (`pharmacy:pharmacy`) in `docker-compose.yml` and `app/config.py` (acceptable only in local dev defaults, must be overridden via env in production).
3. **Database port `5432` exposed** in `docker-compose.yml` (must not be exposed in production compose).
4. **API containers run as root** in `Dockerfile`.
5. **No authentication/authorization** on claim approval or distributor policy edits (acceptable only if clearly documented as single-owner local MVP, or protected via configurable owner API key / role check).
6. **Exception messages** returned verbatim in API responses (e.g. `UploadResponse.message` includes raw exception text `outcome.error`).
7. **PII masking gap:** `mask_pii` covers GSTIN, Indian phone, and drug licence, but should also cover email addresses and invoice-header shop/patient strings; Prometheus labels and structured logs must explicitly exclude sensitive fields.
8. **No secret scanning / container scanning** in CI (Gitleaks, Trivy missing).

---

## 12. Missing / Partial FDE Requirements Summary

| # | FDE Requirement | Current Status | Key Gaps |
|---|-----------------|----------------|----------|
| 1 | Discovery | Partially complete | Template only; needs structured customer workflow, manual process, pain points, requirements & acceptance criteria (no fabricated interviews) |
| 2 | Messy Data | Partially complete | Needs image preprocessing (rotate/blur/grayscale), invoice metadata extraction, empty/corrupt/oversized file handling, `validator.py` wiring, duplicate invoice detection |
| 3 | Integration | Not implemented | Needs Google Sheets export (with retries, timeout, dedup, approval gate, audit trail, mocked tests) + optional Gmail draft helper |
| 4 | AI Component | Partially complete | Fix retired model default, fix `http_options` timeout, use structured JSON output (`response_schema`), fix lost failure audit log, strip fences in drafter, inject mockable client |
| 5 | Evals | Partially complete | Baseline exists (PDF-only); needs expanded metrics (exact match, precision/recall, completeness, invalid-date/human-correction/failed rates), V1 deterministic/mocked eval runner, comparison report (synthetic disclaimer) |
| 6 | Guardrails | Partially complete | G01–G14 tested; G15–G19 missing; add file-size/magic-byte checks, safe errors, duplicate invoice & duplicate claim prevention, unapproved-send block, audit log, owner approval auth |
| 7 | Deployment | Partially complete | Non-root Dockerfile, prod/dev compose separation, no public DB in prod, API/UI/DB healthchecks, restart policies, Alembic migration execution, docs |
| 8 | Observability | Not implemented | Prometheus client instrumentation + business metrics (low-cardinality), `/metrics`, `/ready`, structured JSON logs, Prometheus + Grafana + cAdvisor + Node Exporter + provisioned dashboards + guide |
| 9 | Iteration | Not implemented | `CHANGELOG.md`, versioned eval reports, feedback log, known limitations, regression report |
| 10 | Impact & Handover | Not implemented | Root `README.md`, architecture diagram, case study, install/user/deploy guides, runbook, test report, monitoring guide, demo instructions |

---

## 13. Recommended Implementation Sequence

1. **Phase 1 — Foundation Fixes:**
   - Update `pyproject.toml` (Python `>=3.11`, standard `build-backend`, add `psycopg2-binary`, `prometheus-fastapi-instrumentator` / `prometheus-client`, `aiosqlite`, `greenlet`, `gspread` optional/lazy or clean HTTP Sheets client).
   - Install missing dev packages in local venv (or Python env) so all tests, lint, and coverage run locally.
   - Fix `app/config.py` (supported Gemini model default `gemini-3.8-flash`, file size limit, confidence threshold, Google Sheets config, owner approval token/flag, structured logging).
   - Fix `alembic/versions/07bac256e735_initial_schema.py` PK/FK types and add migration `0002` for new audit/claim/invoice columns.
   - Fix `.github/workflows/ci.yml` branch trigger (`master`), lint, tests, coverage HTML + JUnit XML, Gitleaks, Trivy, Docker build/scan, and separate manual eval workflow.
2. **Phase 2 — Complete Core Application:**
   - Fix `app/llm/client.py` (`http_options` timeout, structured output support, preserve error `log_dict` on failure, injectable client).
   - Enhance `app/extraction/` (image preprocessing for rotation/contrast/blur, invoice metadata extraction, return `raw_text` in `ExtractionOutcome`, wire `validator.py`).
   - Complete `app/db/models.py`, `app/db/crud.py`, and `app/expiry/checker.py` (consistent return-window semantics, duplicate invoice & claim prevention, `AuditLog`, human-correction tracking).
   - Complete `app/api/routes.py` (upload guardrails, line review/patch, confirm `shelf_qty`, bill list, distributors CRUD, near-expiry, claim draft/list/get/approve/reject/export, `/health`, `/ready`, `/metrics`).
   - Wire `ui/app.py` to the FastAPI backend with simple pharmacy-owner workflow.
3. **Phase 3 — AI & External Integrations:**
   - Fix `app/claims/drafter.py` (fence stripping, structured schema, Python totals).
   - Implement `app/integrations/google_sheets.py` (Sheets API v4 via HTTP/service account, timeouts, tenacity retries, idempotent duplicate-export guard, strict approval gate, audit record, mocked tests) + optional `app/integrations/gmail_draft.py`.
   - Upgrade `evals/eval.py` and add repeatable V0 vs V1 evaluation scripts and versioned JSON/CSV/MD reports.
4. **Phase 4 — DevOps & Observability:**
   - Upgrade `Dockerfile` (multi-stage, non-root, runtime-only deps, `HEALTHCHECK`, Alembic included) and split `docker-compose.yml` (dev) / `docker-compose.prod.yml` / `docker-compose.monitoring.yml`.
   - Add `app/observability/` (structured JSON logging + Prometheus metrics with zero sensitive/high-cardinality labels).
   - Provision Prometheus, Grafana (datasource + API/app/container/host dashboards), cAdvisor, Node Exporter under `monitoring/`.
5. **Phase 5 — Automated Testing, Security & Handover:**
   - Organize and expand `tests/` (`unit/`, `integration/`, `api/`, `security/`, `ai/`, `evaluation/`, `e2e/`), covering all 30 scenarios with unique test IDs.
   - Add Locust load test (`tests/performance/locustfile.py`).
   - Execute pytest with JUnit XML + coverage HTML, run Ruff (and Trivy/Gitleaks where available), generate `docs/testing/*`, `docs/monitoring/dashboard-guide.md`, `CHANGELOG.md`, `README.md`, architecture diagram, case study, guides, runbook, demo instructions.
   - Commit in small, logically grouped commits on `feature/fde-phase2-and-observability` (never touch `master`).
