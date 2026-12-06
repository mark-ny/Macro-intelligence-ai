from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from app import deps

@pytest.mark.asyncio
async def test_admin_rejects_user_editable_metadata(monkeypatch):
    user=SimpleNamespace(app_metadata={},user_metadata={"macro_admin":True})
    db=SimpleNamespace(auth=SimpleNamespace(get_user=lambda token:SimpleNamespace(user=user)))
    monkeypatch.setattr(deps,"get_supabase",lambda:db)
    with pytest.raises(HTTPException) as e:
        assert await deps.verify_admin("Bearer example")==user.id
    assert e.value.status_code==403

@pytest.mark.asyncio
async def test_admin_requires_server_role(monkeypatch):
    user=SimpleNamespace(id="11111111-1111-4111-8111-111111111111",app_metadata={"macro_admin":True})
    db=SimpleNamespace(auth=SimpleNamespace(get_user=lambda token:SimpleNamespace(user=user)))
    monkeypatch.setattr(deps,"get_supabase",lambda:db)
    await deps.verify_admin("Bearer example")
    with pytest.raises(HTTPException) as e:
        await deps.verify_admin("")
    assert e.value.status_code==401
