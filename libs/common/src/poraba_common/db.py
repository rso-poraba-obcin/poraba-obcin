"""Database access helpers (requirement 3: each service owns its own database).

Each service gets its own Postgres database and user; DATABASE_URL points only there.
Schema changes go through Alembic migrations in `services/<svc>/migrations`, run by the
container entrypoint when RUN_MIGRATIONS=true (a pre-install Helm hook Job on Kubernetes).
"""

from __future__ import annotations

import asyncio

from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base with deterministic constraint names (stable Alembic diffs)."""

    metadata = MetaData(naming_convention=NAMING)


class Database:
    def __init__(self, url: str, pool_size: int = 5) -> None:
        self.engine: AsyncEngine = create_async_engine(url, pool_size=pool_size, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    def session(self) -> AsyncSession:
        return self.sessions()

    async def check(self) -> None:
        """Readiness check."""
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def close(self) -> None:
        await self.engine.dispose()


def run_alembic_online(url: str, target_metadata: MetaData) -> None:
    """Body of `run_migrations_online()` for a service's alembic env.py."""
    from alembic import context as alembic_context

    def do_run(connection) -> None:
        alembic_context.configure(connection=connection, target_metadata=target_metadata)
        with alembic_context.begin_transaction():
            alembic_context.run_migrations()

    async def run() -> None:
        engine = create_async_engine(url)
        async with engine.connect() as conn:
            await conn.run_sync(do_run)
        await engine.dispose()

    asyncio.run(run())
