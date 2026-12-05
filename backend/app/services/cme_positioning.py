"""Official weekly futures-only position reports, not live exchange quotes."""
import json
from datetime import date,datetime,timezone
import httpx
from app.cache import ttl_cache

URL="https://publicreporting.cftc.gov/resource/6dca-aqww.json"
CONTRACTS={"209742":"NQ","209747":"MNQ"}
FIELDS="cftc_contract_market_code,market_and_exchange_names,report_date_as_yyyy_mm_dd,open_interest_all,noncomm_positions_long_all,noncomm_positions_short_all"

def normalize(rows,as_of):
    if not isinstance(rows,list) or len(rows)>100:raise ValueError("InvalidCFTCResponse")
    found={}
    for row in rows:
        code=row["cftc_contract_market_code"]
        if code not in CONTRACTS or "CHICAGO MERCANTILE EXCHANGE" not in row["market_and_exchange_names"].upper():raise ValueError("CFTCContractMismatch")
        day=date.fromisoformat(row["report_date_as_yyyy_mm_dd"][:10])
        if day>as_of:raise ValueError("FutureCFTCReport")
        counts=[]
        for field in ("open_interest_all","noncomm_positions_long_all","noncomm_positions_short_all"):
            raw=str(row[field])
            if not raw.isascii() or not raw.isdecimal() or len(raw)>12:raise ValueError("InvalidCFTCCount")
            counts.append(int(raw))
        oi,long,short=counts
        if oi<=0 or max(long,short)>oi:raise ValueError("InvalidCFTCPosition")
        item={"contract":CONTRACTS[code],"code":code,"report_date":day.isoformat(),"open_interest_contracts":oi,"noncommercial_long":long,"noncommercial_short":short,"noncommercial_net":long-short}
        key=(code,day)
        if key in found and found[key]!=item:raise ValueError("ConflictingCFTCReport")
        found[key]=item
    result={}
    for code,symbol in CONTRACTS.items():
        history=[v for (c,d),v in sorted(found.items(),reverse=True) if c==code]
        if history:
            latest=history[0]
            age=(as_of-date.fromisoformat(latest["report_date"])).days
            result[symbol]={"state":"stale" if age>14 else "reported","latest":latest,"weekly_open_interest_change":latest["open_interest_contracts"]-history[1]["open_interest_contracts"] if len(history)>1 else None,"history":history[:12]}
        else:result[symbol]={"state":"unavailable","history":[]}
    return {"state":"reported" if any(v["state"]=="reported" for v in result.values()) else "unavailable","contracts":result,"provider":"CFTC","frequency":"weekly","live":False,"intraday_volume_available":False,"release_vintage_verified":False,"training_eligible":False}

@ttl_cache(seconds=3600)
async def report():
    params={"$select":FIELDS,"$where":"cftc_contract_market_code in ('209742','209747')","$order":"report_date_as_yyyy_mm_dd DESC","$limit":"52"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15,connect=5),follow_redirects=False) as client:
            async with client.stream("GET",URL,params=params) as response:
                response.raise_for_status()
                body=bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body)+len(chunk)>200000:raise ValueError("CFTCResponseTooLarge")
                    body.extend(chunk)
        return normalize(json.loads(body),datetime.now(timezone.utc).date())
    except (httpx.HTTPError,ValueError,TypeError,KeyError,OverflowError):
        return {"state":"unavailable","contracts":{},"provider":"CFTC","frequency":"weekly","live":False,"intraday_volume_available":False,"training_eligible":False}
