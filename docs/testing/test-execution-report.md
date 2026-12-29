# Test Execution Report

**Execution Date:** 2026-12-29  
**Branch:** `feature/fde-phase2-and-observability`  
**Environment:** Windows 11, Python 3.11.0, pytest 9.2.0, Ruff 0.17.8

## Automated Test Results

```text
pytest --junitxml=reports/junit.xml --cov=app --cov-report=term-missing --cov-report=html -q
193 passed, 2 skipped, 0 failed in 7.30s
Total app/ coverage: 75% (1340 statements, 334 missed)
Artifacts generated locally (gitignored): reports/junit.xml, htmlcov/
```

## Lint Results

```text
ruff check app/ ui/ evals/ tests/conftest.py tests/unit tests/security tests/ai tests/evaluation tests/e2e
All checks passed!
```

## Skipped / Blocked / Not Executed Items

| Item | Type | Status | Reason |
|------|------|--------|--------|
| `TestRunIntegration` (2 tests) | Automated | SKIPPED | `tesseract` binary not installed on Windows host |
| Live Gemini connectivity (`gemini-3.8-flash`) | AI / Integration | BLOCKED | `GEMINI_API_KEY` not configured locally |
| Live Docker / Grafana / Prometheus container run | Deployment / Manual | BLOCKED | Docker Desktop daemon not running |
| Locust load test | Performance | NOT EXECUTED | Requires live API server |
| Gitleaks & Trivy scans | Security | NOT EXECUTED (locally) | Binaries not installed locally; configured in `.github/workflows/ci.yml` |
| Manual Streamlit UI walkthrough | Manual / UAT | NOT EXECUTED | Requires live backend + browser |
