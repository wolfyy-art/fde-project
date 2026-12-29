# Pharmacy Expiry Rescue

A full-stack FastAPI + Streamlit + PostgreSQL application that helps small retail pharmacy owners extract medicine expiry details from distributor bills (PDF or image), validate them deterministically, confirm remaining physical shelf stock, and draft/approve return claims before any external export.

## Key Business & Safety Rules

- **Human-in-the-loop mandatory:** AI assists with extraction and drafting only. It **never** autonomously approves or sends return claims.
- **Physical stock confirmation:** Invoice quantity is never assumed to equal remaining shelf stock — the owner explicitly confirms `shelf_qty`.
- **Deterministic math:** Expiry normalisation, return-window checks, and claim totals are computed in plain Python, never by an LLM.
- **Configurable return windows:** Per-distributor policies stored in PostgreSQL and editable by the owner.
- **Privacy & auditability:** PII is masked before LLM calls and structured logs; Prometheus metrics use low-cardinality non-sensitive labels; every claim/action is recorded in `audit_logs`.

## Architecture

```mermaid
flowchart LR
    UI["Streamlit UI (:8501)"] --> API["FastAPI Backend (:8000)"]
    API --> DB[("PostgreSQL 16")]
    API --> EXT["pdfplumber + Tesseract OCR"]
    EXT --> LLM["Gemini API (configurable model)"]
    API --> VAL["Deterministic Python Validator & Expiry Checker"]
    API --> SHEETS["Google Sheets Export (approved only)"]
    PROM["Prometheus (:9090)"] --> API
    PROM --> CAD["cAdvisor (:8080)"]
    PROM --> NODE["Node Exporter (:9100)"]
    GRAF["Grafana (:3000)"] --> PROM
```

## Quick Start (Local Development with Docker)

1. Copy `.env.example` to `.env` and adjust values as needed.
2. Start the application stack (PostgreSQL + Alembic migrations + FastAPI + Streamlit):
   ```bash
   docker compose up -d --build
   ```
3. Start the observability stack (Prometheus + Grafana + cAdvisor + Node Exporter):
   ```bash
   docker compose -f docker-compose.monitoring.yml up -d
   ```
4. Access services:
   - **Streamlit UI:** http://localhost:8501
   - **FastAPI Docs:** http://localhost:8000/docs
   - **Health / Readiness:** http://localhost:8000/api/v1/health | http://localhost:8000/api/v1/ready
   - **Metrics:** http://localhost:8000/metrics
   - **Prometheus:** http://localhost:9090
   - **Grafana:** http://localhost:3000 (default local login from `.env`, fallback `admin`/`admin`)

## Production Commands

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml logs -f api
docker compose -f docker-compose.prod.yml down
```

Note: `docker-compose.prod.yml` does **not** expose PostgreSQL port `5432` and requires `OWNER_API_KEY` and `POSTGRES_PASSWORD`.

## Running Tests & Linting Locally

```bash
pip install -e ".[dev]"
ruff check app/ ui/ evals/ tests/conftest.py tests/unit tests/security tests/ai tests/evaluation tests/e2e
pytest --junitxml=reports/junit.xml --cov=app --cov-report=term-missing --cov-report=html -q
```

## Evaluation (Synthetic Dataset Only)

```bash
python evals/run_v1.py --mode deterministic --version v1_deterministic
```

All evaluation results in `results/` are measured on synthetic bills (`data/labels.csv`) and must not be reported as proven real-world accuracy. See [comparison_v0_vs_v1.md](results/comparison_v0_vs_v1.md).

## Documentation Index

- [Initial Project Audit](docs/audit/initial-project-audit.md)
- [Discovery & Requirements](docs/discovery/discovery-and-requirements.md)
- [Monitoring & Dashboard Guide](docs/monitoring/dashboard-guide.md)
- [Test Plan](docs/testing/test-plan.md)
- [Test Execution Report](docs/testing/test-execution-report.md)
- [Regression Report](docs/testing/regression-report.md)
- [Test Case Register (CSV)](docs/testing/test-case-register.csv)
- [Case Study, Runbook & Handover](docs/handover/case-study-and-runbook.md)
- [Changelog](CHANGELOG.md)
