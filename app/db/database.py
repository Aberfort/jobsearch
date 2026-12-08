from __future__ import annotations

import logging
from pathlib import Path
from typing import AsyncGenerator, Optional
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import settings
from app.db.models import Base

logger = logging.getLogger(__name__)


def _try_load_sqlite_vec(dbapi_connection, _connection_record) -> None:
    """Attempt to load sqlite-vec extension on raw SQLite connection if installed."""
    try:
        import sqlite_vec  # type: ignore

        raw_conn = getattr(dbapi_connection, "_connection", dbapi_connection)
        if hasattr(raw_conn, "enable_load_extension"):
            raw_conn.enable_load_extension(True)
            sqlite_vec.load(raw_conn)
            raw_conn.enable_load_extension(False)
    except Exception:
        # Graceful fallback: pure-Python cosine similarity remains available
        pass


class DatabaseManager:
    def __init__(self, database_url: Optional[str] = None) -> None:
        self.database_url = database_url or settings.database_url
        self._ensure_sqlite_parent_dir()
        self.engine: AsyncEngine = create_async_engine(
            self.database_url,
            echo=False,
            future=True,
        )
        event.listen(self.engine.sync_engine, "connect", _try_load_sqlite_vec)
        self.session_factory = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        self.sqlite_vec_enabled: bool = False

    def _ensure_sqlite_parent_dir(self) -> None:
        prefix = "sqlite+aiosqlite:///"
        if self.database_url.startswith(prefix):
            raw_path = self.database_url[len(prefix) :]
            if raw_path and raw_path != ":memory:":
                Path(raw_path).parent.mkdir(parents=True, exist_ok=True)

    async def init_db(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            # Check whether sqlite-vec loaded and initialize vec0 table if available
            try:
                res = await conn.execute(text("SELECT vec_version()"))
                version = res.scalar_one_or_none()
                if version:
                    await conn.execute(
                        text(
                            "CREATE VIRTUAL TABLE IF NOT EXISTS job_embeddings "
                            "USING vec0(job_id TEXT PRIMARY KEY, embedding float[1024])"
                        )
                    )
                    self.sqlite_vec_enabled = True
                    logger.info("sqlite-vec enabled (version=%s)", version)
            except Exception:
                self.sqlite_vec_enabled = False

    async def close(self) -> None:
        await self.engine.dispose()

    async def get_session(self) -> AsyncGenerator[AsyncSession, None]:
        async with self.session_factory() as session:
            yield session


db_manager = DatabaseManager()
