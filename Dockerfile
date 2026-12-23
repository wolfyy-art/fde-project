# ── Build stage ───────────────────────────────────────────────────────────────
FROM python:3.12-slim AS base

# System deps: Tesseract for OCR, poppler for pdftoppm (photo generation)
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        poppler-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy dependency manifest first so this layer is cached when only code changes
COPY pyproject.toml ./

# Install the project and its runtime dependencies
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -e ".[dev]"

# Copy source code
COPY app/ ./app/
COPY ui/  ./ui/
COPY data/ ./data/

# ── Runtime ───────────────────────────────────────────────────────────────────
# Default command starts the FastAPI server.
# Override with "streamlit run ui/app.py" in docker-compose for the UI service.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
