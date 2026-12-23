"""
app/db/session.py

Creates and exposes the async SQLAlchemy engine and session factory.
Everything that needs a database connection imports `get_session` from here.
"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

# Engine is module-level so it is reused across requests (connection pooling).
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.ENVIRONMENT == "development",
    pool_pre_ping=True,  # drop stale connections silently
)

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that yields one session per request and closes it."""
    async with AsyncSessionLocal() as session:
        yield session
