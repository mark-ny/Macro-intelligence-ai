"""Published-rate divergence, unit-aligned liquidity and sourced surprises."""
from datetime import datetime,timedelta,timezone
from app.cache import ttl_cache,clear_cache
from app.database import get_supabase
from app.services.macro_indicators_service import get_indicators
from app.services.boe_service import BOE_SERIES

def rate_spread(fed,other):
    if not fed or not other or fed.get("state")!="recent" or other.get("state")!="recent":
        return None
    return round(float(fed["value"])-float(other["value"]),3)

def net_liquidity(assets,tga,rrp):
    # First two inputs in USD millions, RRP in USD billions.
    return round((float(assets)-float(tga))/1000-float(rrp),3)

def surprise(actual,expected):
    return round(float(actual)-float(expected),6) if actual is not None else None

@ttl_cache(seconds=300)
async def get_context():
    db=get_supabase()
    now=datetime.now(timezone.utc)
    indicators={r["series"]:r for r in (await get_indicators())["indicators"]}
    lower,upper=indicators.get("DFEDTARL"),indicators.get("DFEDTARU")
    fed=None
    if lower and upper and lower["state"]==upper["state"]=="recent" and lower["as_of"]==upper["as_of"]:
        fed={"value":(lower["value"]+upper["value"])/2,"as_of":lower["as_of"],"state":"recent"}
    policy=[{"name":"ECB deposit rate","observation":indicators.get("ECBDFR"),"fed_spread_pp":rate_spread(fed,indicators.get("ECBDFR"))},
            {"name":"BoE official Bank Rate","observation":indicators.get(BOE_SERIES),"fed_spread_pp":rate_spread(fed,indicators.get(BOE_SERIES))}]
    # Join all three actual dates; do not mix unrelated latest dates.
    series={}
    for code in ("WALCL","WDTGAL","RRPONTSYD"):
        rows=db.table("macro_observations").select("date,value").eq("series",code).order("date",desc=True).limit(200).execute().data
        series[code]={r["date"]:r["value"] for r in rows if r["date"]<=now.date().isoformat()}
    dates=sorted(set.intersection(*(set(v) for v in series.values())))
    liquidity=[{"date":d,"usd_billions":net_liquidity(*(series[c][d] for c in ("WALCL","WDTGAL","RRPONTSYD")))} for d in dates[-12:]]
    events=db.table("economic_expectations").select("*").order("release_at",desc=True).limit(30).execute().data
    return {"fed_target_midpoint":fed,"policy":policy,"liquidity":liquidity,"surprises":[{**e,"surprise":surprise(e["actual"],e["expected"])} for e in events],
            "methodology":"Policy levels use published FRED and Bank of England observation dates; liquidity is a same-date Fed assets minus TGA minus RRP proxy, not a tradable signal. Consensus is operator-sourced and frozen before release; missing expectations are never invented."}

def save_expectation(payload):
    now=datetime.now(timezone.utc)
    if payload["release_at"]<=now:
        raise ValueError("Expectation must be captured before release")
    row={**payload,"release_at":payload["release_at"].isoformat(),"captured_at":now.isoformat()}
    db=get_supabase()
    result=db.table("economic_expectations").insert(row).execute()
    clear_cache()
    return result.data[0]

def save_actual(event_id,payload):
    now=datetime.now(timezone.utc)
    db=get_supabase()
    result=db.table("economic_expectations").update({**payload,"actual_captured_at":now.isoformat()}).eq("id",event_id).lte("release_at",now.isoformat()).is_("actual","null").execute()
    if not result.data:
        raise ValueError("Unknown, unreleased or already recorded event")
    clear_cache()
    return result.data[0]
