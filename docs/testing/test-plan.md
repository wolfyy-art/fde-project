# Test Plan — Pharmacy Expiry Rescue

## Scope & Strategy

Primary framework: `pytest` with `pytest-asyncio`, `pytest-cov`, FastAPI `TestClient` (`httpx`), `ruff` linting, and `locust` for controlled load testing. Security scanning (`gitleaks`, `trivy`) runs in GitHub Actions CI.

## Test Categories

| Category | Path | Purpose |
|----------|------|---------|
| Unit | `tests/unit/`, `tests/test_eval.py`, `tests/test_baseline.py` | Pure Python logic: expiry, validation, metadata, baseline layout parsers, Python totals |
| Integration | `tests/test_models.py`, `tests/test_upload.py` | ORM schema, SQLite async round-trips, duplicate SHA-256, upload persistence |
| API / E2E | `tests/e2e/test_pharmacy_workflow.py` | Complete bill-to-claim lifecycle, upload errors, review, shelf_qty, approve/reject/export, metrics, readiness |
| Security | `tests/security/test_guardrails_and_auth.py` | `OWNER_API_KEY`, production fail-closed, PII masking, metrics label privacy |
| AI & Integrations | `tests/ai/test_ai_and_integrations.py`, `tests/test_llm.py`, `tests/test_extraction.py` | Mocked Gemini client, `http_options` timeout, error audit logs, Google Sheets retry/dedup/approval gate, Gmail draft |
| Evaluation | `tests/evaluation/test_eval_runner.py`, `evals/run_v1.py` | Repeatable V0 vs V1 metrics and synthetic disclaimer |
| Performance | `tests/performance/locustfile.py` | Controlled HTTP load test (manual run against running API) |

## Execution Commands

```bash
pytest --junitxml=reports/junit.xml --cov=app --cov-report=term-missing --cov-report=html -q
ruff check app/ ui/ evals/ tests/conftest.py tests/unit tests/security tests/ai tests/evaluation tests/e2e
```
