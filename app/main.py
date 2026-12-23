"""
app/main.py

FastAPI application entry point.
Mounts routers and configures startup / shutdown events.
"""

from fastapi import FastAPI

from app.api.routes import router

app = FastAPI(
    title="Pharmacy Expiry Rescue",
    description="Extract medicine expiry data from distributor bills and draft return claims.",
    version="0.1.0",
)

app.include_router(router, prefix="/api/v1")


@app.on_event("startup")
async def startup():
    """Run any initialisation needed before the app starts serving requests."""
    # Database table creation is handled by Alembic migrations, not here.
    pass
