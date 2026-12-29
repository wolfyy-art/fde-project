# Case Study, Runbook & Handover — Pharmacy Expiry Rescue

## One-Page Case Study

- **Problem:** Small retail pharmacies manually track expiry dates across inconsistent distributor invoices, risking missed 21–60 day return windows.
- **Solution:** Full-stack FastAPI + Streamlit + PostgreSQL application combining deterministic PDF/validation rules, optional Gemini AI assistance, explicit physical-stock confirmation (`shelf_qty`), mandatory human claim approval, Google Sheets export, and Prometheus/Grafana observability.
- **Measured Evidence (no fabricated business savings):**
  - Baseline synthetic extraction (48 PDF bills, 268 aligned rows, no LLM): **84.33% full-row accuracy**, **100%** on batch/expiry/qty/rate; all 42 mismatches are medicine typos. 12 photo bills (65 rows) missing locally because Tesseract is absent.
  - Automated tests: **193 passed, 2 skipped, 0 failed** (`75%` coverage across `app/`).
  - Lint: `ruff check` — **0 errors**.
  - Business savings / customer adoption: **Not yet measured** (requires live pharmacy pilot).

## Installation & Deployment Runbook

- **Start dev:** `docker compose up -d --build`
- **Start monitoring:** `docker compose -f docker-compose.monitoring.yml up -d`
- **Start prod:** `docker compose -f docker-compose.prod.yml up -d --build` (requires `POSTGRES_USER`, `POSTGRES_PASSWORD`, `OWNER_API_KEY`)
- **Stop:** `docker compose down` / `docker compose -f docker-compose.monitoring.yml down`
- **Inspect logs:** `docker compose logs -f api`
- **Run migrations manually:** `alembic upgrade head`

## Demo Flow (5 Minutes)

1. Open Streamlit UI (`http://localhost:8501`) → **1. Upload Bill** → upload `data/bills/B001.pdf` (`Metro Drug House`).
2. **2. Review & Confirm Stock** → fix any typo and enter actual remaining `shelf_qty`.
3. **3. Near-Expiry & Draft Claim** → select confirmed item → **Create Draft Claim**.
4. **4. Approve & Export Claim** → review letter, enter `OWNER_API_KEY` (if set), click **Approve Claim** (or **Reject**), then **Export to Google Sheets**.
5. **5. Distributors & Audit** → adjust return-window days and verify traceable `audit_logs`.

## Known Limitations

- Live Gemini model verification (`gemini-3.8-flash`) requires a valid `GEMINI_API_KEY`.
- Local Windows host lacks `tesseract`, `gitleaks`, `trivy`, and a running Docker daemon.
- Real-world pharmacy accuracy has **not** been evaluated yet (synthetic dataset only).
- Single-owner `OWNER_API_KEY` model (no multi-user RBAC / OAuth login yet).

## 10-Requirement FDE Status Matrix

| # | Requirement | Status | Evidence |
|---|-------------|--------|----------|
| 1 | Discovery | Partially complete | `docs/discovery/discovery-and-requirements.md`, `docs/problem_statement.md` (no live interviews fabricated) |
| 2 | Messy Data | Complete and verified (synthetic/PDF) | `app/extraction/`, `app/validation/`, `tests/unit/`, `tests/test_extraction.py` (photo OCR skipped locally without Tesseract) |
| 3 | Integration | Complete and verified (mocked) | `app/integrations/google_sheets.py`, `app/integrations/gmail_draft.py`, `tests/ai/test_ai_and_integrations.py` (live Google creds blocked) |
| 4 | AI Component | Partially complete | Fixed `http_options` timeout, `exc.llm_log`, `gemini-3.8-flash` default, mocked tests pass; live API call **Blocked** (no `GEMINI_API_KEY`) |
| 5 | Evals | Partially complete | `evals/run_v1.py`, `results/comparison_v0_vs_v1.md` (offline verified; live Gemini V1 **Blocked**) |
| 6 | Guardrails | Complete and verified | `G01`–`G19` tested (`app/security/auth.py`, `app/validation/validator.py`, `tests/security/`, `tests/e2e/`) |
| 7 | Deployment | Partially complete | Hardened non-root `Dockerfile`, `docker-compose.yml`, `.prod.yml`, `config --quiet` OK; live container boot **Blocked** (Docker daemon stopped) |
| 8 | Observability | Partially complete | `/metrics`, `/ready`, JSON logs, `docker-compose.monitoring.yml`, Prometheus/Grafana/cAdvisor/Node Exporter provisioned & validated; live UI **Blocked** (Docker daemon stopped) |
| 9 | Iteration | Complete and verified | `CHANGELOG.md`, `docs/testing/regression-report.md`, versioned eval reports |
| 10 | Impact & Handover | Complete and verified | `README.md`, `docs/handover/case-study-and-runbook.md`, `docs/monitoring/dashboard-guide.md`, `docs/testing/*` |
