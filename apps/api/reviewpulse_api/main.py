"""FastAPI application entry point."""

from fastapi import FastAPI
from pydantic import BaseModel

from reviewpulse_api.core.config import get_settings
from reviewpulse_api.core.logging import configure_logging


class HealthResponse(BaseModel):
    status: str


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    application = FastAPI(title=settings.app_name)

    @application.get("/health", response_model=HealthResponse, tags=["health"])
    def health() -> HealthResponse:
        return HealthResponse(status="ok")

    return application


app = create_app()
