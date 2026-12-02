from datetime import datetime, timezone
import pytest
from app.services.data_status_service import classify_freshness
NOW = datetime(2026,12,2,tzinfo=timezone.utc)
@pytest.mark.parametrize("value,state", [(None,"missing"),("2026-11-13","stale"),("2026-11-30","recent"),("2026-12-03","invalid")])
def test_freshness(value,state):
    assert classify_freshness(value,7,NOW)["state"] == state
