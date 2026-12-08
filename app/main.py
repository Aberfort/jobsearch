from __future__ import annotations

from contextlib import asynccontextmanager
from fastapi import FastAPI

from app.config import settings
from app.db.database import db_manager
from app.web.routes import router as web_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.ensure_directories()
    await db_manager.init_db()
    yield
    await db_manager.close()


app = FastAPI(
    title="Local Job Hunter & Auto-Responder",
    version="0.2.0",
    lifespan=lifespan,
)
app.include_router(web_router)
