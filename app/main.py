"""
app/main.py

FastAPI application entry point.
Configures structured logging, security startup check, Prometheus metrics,
and mounts API routes.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator

from app.api.routes import router
from app.config import settings
from app.observability.logging_config import configure_logging


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Run startup validation before accepting requests."""
    configure_logging(level=settings.LOG_LEVEL, log_format=settings.LOG_FORMAT)
    settings.validate_security_config()
    yield


app = FastAPI(
    title="Pharmacy Expiry Rescue",
    description="Extract medicine expiry data from distributor bills and draft return claims.",
    version="0.2.0",
    lifespan=lifespan,
)

# Expose low-cardinality HTTP metrics at /metrics
Instrumentator(
    should_group_status_codes=True,
    should_ignore_untemplated=True,
    excluded_handlers=["/metrics"],
).instrument(app).expose(app, endpoint="/metrics", include_in_schema=True)

app.include_router(router, prefix="/api/v1")
