from fastapi import FastAPI

from app.config import Settings
from app.routes.health import router as health_router


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create an application; tests can supply isolated settings."""
    settings = settings if settings is not None else Settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        description="CodeTrail repository investigation API.",
    )
    app.state.settings = settings
    app.include_router(health_router)
    return app


app = create_app()
