from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.staticfiles import StaticFiles

from app.access import install_write_access, write_access_mode
from app.config import Settings
from app.db.session import build_engine
from app.routes.auth import install_auth, router as auth_router
from app.routes.health import router as health_router
from app.routes.chats import router as chats_router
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
    router = APIRouter()

    @router.get('/workspace-config', tags=['workspace'])
    def workspace_config() -> dict[str, str | None]:
        """Public UI configuration; never includes credentials."""
        return {
            'write_access': write_access_mode(settings),
            'demo_snapshot_id': str(settings.demo_snapshot_id) if settings.demo_snapshot_id else None,
        }

    for routes in (auth_router, health_router, repositories_router, snapshots_router, jobs_router,
                   investigations_router, retrieval_router, chats_router):
        router.include_router(routes)
    app.include_router(router)
    app.include_router(router, prefix='/api', include_in_schema=False)
    install_auth(app, settings)
    install_write_access(app, settings)
    if settings.frontend_dir is not None:
        if not (settings.frontend_dir / 'index.html').is_file():
            raise ValueError('CODETRAIL_FRONTEND_DIR must contain a built index.html')
        app.mount('/', StaticFiles(directory=settings.frontend_dir, html=True), name='frontend')
    return app


app = create_app()
