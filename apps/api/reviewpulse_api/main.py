"""FastAPI application entry point."""

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel

from reviewpulse_api.core.config import get_settings
from reviewpulse_api.core.errors import (
    ApiError,
    handle_api_error,
    handle_request_validation_error,
)
from reviewpulse_api.core.logging import configure_logging
from reviewpulse_api.routers.ingest import router as ingest_router


class HealthResponse(BaseModel):
    status: str


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    application = FastAPI(title=settings.app_name)
    application.add_exception_handler(ApiError, handle_api_error)
    application.add_exception_handler(RequestValidationError, handle_request_validation_error)
    application.include_router(ingest_router)

    @application.get("/health", response_model=HealthResponse, tags=["health"])
    def health() -> HealthResponse:
        return HealthResponse(status="ok")

    return application


app = create_app()
