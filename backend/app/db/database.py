"""Async SQLite database engine configuration with WAL mode."""

from collections.abc import AsyncIterator
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from app.config import settings
import app.db.models  # noqa: F401 - Register models with SQLModel.metadata

engine = create_async_engine(
    settings.database_url,
    echo=False,
    connect_args={"check_same_thread": False} if "sqlite" in settings.database_url else {},
)


@event.listens_for(engine.sync_engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """Enforce WAL mode, timeout, and foreign key constraints on SQLite connections."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA busy_timeout=5000;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.close()


async_session_maker = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def init_db() -> None:
    """Initialize database tables and add newly introduced columns on existing SQLite DBs."""
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
        res = await conn.execute(text("PRAGMA table_info(todos)"))
        todo_cols = {row[1] for row in res.fetchall()}
        if "remind_at" not in todo_cols:
            await conn.execute(text("ALTER TABLE todos ADD COLUMN remind_at DATETIME"))
        if "reminded_at" not in todo_cols:
            await conn.execute(text("ALTER TABLE todos ADD COLUMN reminded_at DATETIME"))


async def get_session() -> AsyncIterator[AsyncSession]:
    """Dependency that provides an async database session."""
    async with async_session_maker() as session:
        yield session
