"""
app/observability/metrics.py

Custom Prometheus business metrics for Pharmacy Expiry Rescue.

CARDINALITY & PRIVACY RULES:
  - Never use medicine names, batch numbers, invoice IDs, customer names,
    file paths, or API keys as Prometheus labels.
  - Keep label sets small and bounded (enum-like values only).
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

UPLOADS_TOTAL = Counter(
    "pharmacy_uploads_total",
    "Total bill upload attempts by file type and outcome.",
    labelnames=("file_type", "outcome"),
)

EXTRACTIONS_TOTAL = Counter(
    "pharmacy_extractions_total",
    "Total extraction pipeline outcomes.",
    labelnames=("path", "outcome"),
)

EXTRACTION_DURATION_SECONDS = Histogram(
    "pharmacy_extraction_duration_seconds",
    "Duration of bill extraction pipeline in seconds.",
    labelnames=("file_type",),
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)

PENDING_REVIEWS_GAUGE = Gauge(
    "pharmacy_pending_reviews",
    "Number of uploaded bills currently flagged for human review.",
)

CLAIMS_CREATED_TOTAL = Counter(
    "pharmacy_claims_created_total",
    "Total return-claim drafts created.",
    labelnames=("source",),
)

CLAIMS_ACTIONS_TOTAL = Counter(
    "pharmacy_claims_actions_total",
    "Total human-review actions performed on return claims.",
    labelnames=("action",),
)

EXTERNAL_EXPORTS_TOTAL = Counter(
    "pharmacy_external_exports_total",
    "Total external export attempts by target and outcome.",
    labelnames=("target", "outcome"),
)

DB_UP_GAUGE = Gauge(
    "pharmacy_db_up",
    "Whether the database responded to the last readiness check (1=up, 0=down).",
)
