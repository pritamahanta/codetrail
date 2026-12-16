from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import Settings
from app.db.session import build_engine
from app.routes.health import router as health_router
from app.routes.repositories import router as repositories_router
from app.routes.snapshots import router as snapshots_router
from app.routes.jobs import router as jobs_router
from app.routes.investigations import router as investigations_router
from app.routes.retrieval import router as retrieval_router


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create an application; tests can supply isolated settings."""
    settings = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = build_engine(settings.database_url.get_secret_value())
        app.state.db_engine = engine
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        description="CodeTrail repository investigation API.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.include_router(health_router)
    app.include_router(repositories_router)
    app.include_router(snapshots_router)
    app.include_router(jobs_router)
    app.include_router(investigations_router)
    app.include_router(retrieval_router)
    return app


app = create_app()
