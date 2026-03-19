"""
Async and sync SQLAlchemy session management for JobHunter Pro.

Async engine  → used by the application at runtime (asyncpg driver).
Sync engine   → used by Alembic for migrations (psycopg2 driver).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from config.settings import DATABASE_URL, DATABASE_URL_SYNC
from db.models import Base

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Async engine  (asyncpg)
# ---------------------------------------------------------------------------

async_engine: AsyncEngine = create_async_engine(
    DATABASE_URL,
    echo=False,           # set True for SQL debug output
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,   # detect stale connections
    pool_recycle=1800,    # recycle after 30 min
    connect_args={
        "server_settings": {
            "application_name": "jobhunter_pro",
        }
    },
)

AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)

# ---------------------------------------------------------------------------
# Sync engine  (psycopg2 — for Alembic)
# ---------------------------------------------------------------------------

sync_engine = create_engine(
    DATABASE_URL_SYNC,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=1800,
)

SyncSessionLocal: sessionmaker[Session] = sessionmaker(
    bind=sync_engine,
    autoflush=False,
    autocommit=False,
)


# ---------------------------------------------------------------------------
# Dependency / context-manager helpers
# ---------------------------------------------------------------------------

@asynccontextmanager
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Async context manager that yields a database session.

    Usage::

        async with get_db() as db:
            result = await db.execute(select(Vaga))

    The session is committed on clean exit and rolled back on exception.
    It is always closed in the finally block.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def get_db_dependency() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency version of get_db.

    Usage::

        @app.get("/vagas")
        async def list_vagas(db: AsyncSession = Depends(get_db_dependency)):
            ...
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ---------------------------------------------------------------------------
# Database initialisation
# ---------------------------------------------------------------------------

async def init_db() -> None:
    """
    Create all tables defined in the ORM metadata.

    Also ensures the pgvector extension is enabled.
    Should be called once at application startup.
    """
    logger.info("Initialising database tables…")
    async with async_engine.begin() as conn:
        # Enable pgvector extension (idempotent)
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        logger.info("pgvector extension ensured.")

        # Create all tables that do not yet exist
        await conn.run_sync(Base.metadata.create_all)
        logger.info("All ORM tables created / verified.")


async def drop_db() -> None:
    """
    Drop ALL tables.  Use only in tests / development.
    """
    logger.warning("Dropping ALL database tables — this is irreversible!")
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    logger.warning("All tables dropped.")


async def check_db_connection() -> bool:
    """
    Verify that the database is reachable.

    Returns True on success, False on failure.
    """
    try:
        async with async_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info("Database connection OK.")
        return True
    except Exception as exc:
        logger.error("Database connection failed: %s", exc)
        return False
