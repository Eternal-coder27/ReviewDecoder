"""Temporary development session: disabled by default until real auth exists."""

from secrets import compare_digest

from fastapi import Depends, Header

from reviewpulse_api.core.config import Settings, get_settings
from reviewpulse_api.core.errors import ApiError


def get_ingest_tenant_id(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> int:
    """Resolve one configured tenant from a development bearer token."""
    configured = settings.ingest_dev_token
    tenant_id = settings.ingest_dev_tenant_id
    supplied = authorization.removeprefix("Bearer ") if authorization else ""
    valid = (
        settings.ingest_dev_mode
        and configured is not None
        and tenant_id is not None
        and len(configured.get_secret_value()) >= 32
        and authorization is not None
        and authorization.startswith("Bearer ")
        and compare_digest(supplied, configured.get_secret_value())
    )
    if not valid or tenant_id is None:
        raise ApiError(401, "UNAUTHORIZED", "A valid development session is required")
    return tenant_id
