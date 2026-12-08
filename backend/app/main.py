"""Main FastAPI application entry point."""

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import router as api_router
from app.config import settings
from app.db.database import init_db
from app.deps import build_container


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan handler to wire dependencies, initialize SQLite/memory, and run the scheduler."""
    await init_db()
    container = build_container(settings)
    container.memory_store.ensure_files()
    container.scheduler.start()
    app.state.container = container
    yield
    await container.scheduler.stop()
    await container.llm_client.close()


app = FastAPI(
    title="Autarch Backend",
    version="0.1.0",
    lifespan=lifespan,
)

# Configure CORS for local development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount API router
app.include_router(api_router)


@app.get("/health")
async def health_check():
    """Service health check with active provider and model info."""
    return {
        "status": "ok",
        "model": settings.model,
    }
