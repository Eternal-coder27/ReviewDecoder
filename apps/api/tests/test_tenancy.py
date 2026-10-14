"""Development ingestion session must never accept a tenant from the request."""

import pytest
from pydantic import SecretStr

from reviewpulse_api.core.config import Settings
from reviewpulse_api.core.errors import ApiError
from reviewpulse_api.core.tenancy import get_ingest_tenant_id

TOKEN = "fixture-token-123456789012345678901234567890"


@pytest.mark.unit
def test_dev_tenant_requires_explicit_enablement_and_valid_token() -> None:
    disabled = Settings(ingest_dev_mode=False, ingest_dev_token=SecretStr(TOKEN),
                        ingest_dev_tenant_id=7)
    with pytest.raises(ApiError):
        get_ingest_tenant_id(f"Bearer {TOKEN}", disabled)
    enabled = Settings(ingest_dev_mode=True, ingest_dev_token=SecretStr(TOKEN),
                       ingest_dev_tenant_id=7)
    assert get_ingest_tenant_id(f"Bearer {TOKEN}", enabled) == 7
    for authorization in (None, "Bearer wrong", f"Basic {TOKEN}"):
        with pytest.raises(ApiError):
            get_ingest_tenant_id(authorization, enabled)
