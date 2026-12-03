import pytest
from unittest.mock import AsyncMock
from app.routers import top_down as route

@pytest.mark.asyncio
async def test_topdown_partial_stage_errors_do_not_hide_failure(monkeypatch):
    modules=[(route.big_picture_service,"refresh_cpi_data"),(route.big_picture_service,"refresh_commodity_index"),
        (route.big_picture_service,"compute_macro_regime"),(route.big_picture_service,"refresh_seasonality"),
        (route.intermediate_service,"refresh_topdown_bias"),(route.intermediate_service,"refresh_cot_data"),
        (route.short_term_service,"compute_correlations"),(route.short_term_service,"refresh_ipda_ranges")]
    mocks={}
    for module,name in modules:
        mock=AsyncMock(return_value={"rows_written":1})
        monkeypatch.setattr(module,name,mock);mocks[name]=mock
    mocks["refresh_cpi_data"].side_effect=RuntimeError("sensitive upstream text")
    r=await route.refresh()
    assert r["state"]=="partial" and r["stage_errors"]=={"cpi":"RuntimeError"}
    assert r["macro_regime"]["state"]=="skipped_dependency_failure"
    mocks["compute_macro_regime"].assert_not_awaited()
    mocks["refresh_ipda_ranges"].assert_awaited_once()
    assert "sensitive upstream text" not in str(r)
