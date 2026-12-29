# Changelog

All notable changes to **Pharmacy Expiry Rescue** are documented here.

## [0.2.0] - 2026-12-29 (branch: `feature/fde-phase2-and-observability`)

### Added
- Initial repository audit report (`docs/audit/initial-project-audit.md`).
- Optional `OWNER_API_KEY` authentication (`app/security/auth.py`) with fail-closed production behavior and explicit dev-only override.
- Alembic migration `a1b2c3d4e5f6` adding `invoice_number`, human-correction tracking, claim rejection/export columns, `claim_items` (duplicate-claim prevention), and `audit_logs`.
- Full REST API workflow: bill listing, line review/patch & `shelf_qty` confirmation, distributor policy CRUD, near-expiry discovery, claim draft/list/get/approve/reject/export, `/api/v1/ready`, `/api/v1/audit`, and `/metrics`.
- Google Sheets export integration (`app/integrations/google_sheets.py`) and optional Gmail draft helper (`app/integrations/gmail_draft.py`) with retries, timeouts, idempotent dedup, and mandatory approval gate.
- Structured JSON logging (`app/observability/logging_config.py`) and low-cardinality Prometheus business metrics (`app/observability/metrics.py`).
- Separate observability stack (`docker-compose.monitoring.yml`): Prometheus, Grafana (provisioned datasource & dashboard), cAdvisor, and Node Exporter.
- Production Docker Compose separation (`docker-compose.prod.yml`) without exposed DB port.
- Repeatable V0 vs V1 evaluation runner (`evals/run_v1.py`) with extended metrics and comparison report (`results/comparison_v0_vs_v1.md`).
- Categorized automated test suites (`tests/unit/`, `tests/security/`, `tests/ai/`, `tests/evaluation/`, `tests/e2e/`) plus Locust load test (`tests/performance/locustfile.py`).
- Manual GitHub Actions evaluation workflow (`.github/workflows/eval.yml`).
- Full handover, discovery, testing, and monitoring documentation.

### Fixed
- Retired `gemini-1.5-flash` default updated to configurable provisional default `gemini-3.8-flash`.
- Invalid `google-genai` top-level `timeout` config replaced with `http_options={"timeout": ms}`.
- Failed LLM calls now attach `exc.llm_log` for audit persistence.
- Async SQLAlchemy `MissingGreenlet` crash on duplicate upload resolved via `selectinload(Bill.lines)`.
- Multipart form `distributor` parameter fixed (`Form("Unknown")`).
- `expiry_normaliser.py` now rejects invalid calendar months (e.g., `13/27`, `00/2027`).
- `crud.py` now persists masked `raw_text` and runs deterministic validation guardrails (`G16`–`G18`).
- Alembic initial migration PK/FK integer type alignment.
- `pyproject.toml` Python version (`>=3.11`), standard build backend, `psycopg2-binary`, `prometheus-*`, `aiosqlite`, and `greenlet`.
- CI workflow branch trigger fixed from `main`/`develop` to `master` with Ruff, JUnit XML, HTML coverage, Gitleaks, Docker build, and Trivy scan.
- Hardened multi-stage non-root `Dockerfile` with `HEALTHCHECK`.

## [0.1.0] - 2026-12-23
- Initial scaffold, synthetic dataset (60 bills, 333 lines), baseline regex extractor, eval script, DB models, lazy LLM client, and extraction pipeline (`master` commits `c057c66`–`75ebfbd`).
