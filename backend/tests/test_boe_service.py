from datetime import datetime,timezone,timedelta
import httpx
import pytest
import respx
from app.services.boe_service import parse_boe_csv,fetch_bank_rate,BOE_CSV_URL,BOE_SERIES,BOE_SOURCE_URL
from app.services.macro_indicators_service import SERIES,summarize

def test_parse_official_series():
    rows=parse_boe_csv("\ufeffDATE,IUDBEDR\n02 Dec 2026,3.75\n01 Dec 2026,3.75\n30 Nov 2026,..\n","2026-11-01","2026-12-02")
    assert rows==[{"date":"2026-12-01","value":3.75},{"date":"2026-12-02","value":3.75}]
    assert "BOERUKM" not in SERIES
    result=summarize(BOE_SERIES,rows,datetime(2026,12,2,tzinfo=timezone.utc))
    assert result["source_url"]==BOE_SOURCE_URL and result["state"]=="recent"

@pytest.mark.parametrize("bad",["<html>unavailable</html>","DATE,WRONG\n02 Dec 2026,3.75","DATE,IUDBEDR\n03 Dec 2026,3.75","DATE,IUDBEDR\n02 Dec 2026,NaN","DATE,IUDBEDR\n02 Dec 2026,3.75\n02 Dec 2026,4"])
def test_reject_bad_data(bad):
    with pytest.raises(ValueError):
        parse_boe_csv(bad,"2026-11-01","2026-12-02")

@pytest.mark.asyncio
@respx.mock
async def test_fetch_uses_official_endpoint():
    today=datetime.now(timezone.utc).date().isoformat()
    route=respx.get(BOE_CSV_URL).mock(return_value=httpx.Response(200,text=f"DATE,IUDBEDR\n{today},3.75"))
    assert await fetch_bank_rate()==[{"date":today,"value":3.75}]
    assert route.calls.last.request.url.params["SeriesCodes"]==BOE_SERIES

@pytest.mark.asyncio
@respx.mock
async def test_stale_rate_is_not_success():
    day=(datetime.now(timezone.utc).date()-timedelta(days=30)).isoformat()
    respx.get(BOE_CSV_URL).mock(return_value=httpx.Response(200,text=f"DATE,IUDBEDR\n{day},3.75"))
    with pytest.raises(ValueError,match="Stale"):
        await fetch_bank_rate()
