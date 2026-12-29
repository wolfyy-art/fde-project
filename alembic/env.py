"""
alembic/env.py

Connects Alembic to the SQLAlchemy models so `alembic revision --autogenerate`
can diff the current DB schema against our ORM and produce migration scripts.

We use the synchronous psycopg2-compatible URL for Alembic (it runs migrations
synchronously), even though the app uses asyncpg at runtime.
"""

import re
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Import Base so Alembic can inspect all table metadata.
from app.db.models import Base
from app.config import settings

# Standard Alembic logging setup from alembic.ini
config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)

# Point Alembic at our models' metadata for autogenerate support.
target_metadata = Base.metadata


def _sync_url(async_url: str) -> str:
    """
    Convert an asyncpg URL to a psycopg2 URL for Alembic's sync runner.
    e.g. postgresql+asyncpg://... → postgresql+psycopg2://...
    Falls back to the original string if the dialect is not asyncpg.
    """
    return re.sub(r"\+asyncpg\b", "+psycopg2", async_url)


def run_migrations_offline() -> None:
    """
    Run migrations in 'offline' mode (generate SQL without a live DB).
    Useful for reviewing what will change before applying.
    """
    url = _sync_url(settings.DATABASE_URL)
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """
    Run migrations against a live database connection.
    Called by `alembic upgrade head`.
    """
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = _sync_url(settings.DATABASE_URL)

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
