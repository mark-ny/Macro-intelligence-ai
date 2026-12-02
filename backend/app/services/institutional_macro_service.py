"""Institutional macro research from public FRED observations.

Current-release observations only: never use today's revised macro history
as a vintage backtest. Central-bank assets are local-currency levels, not
fungible liquidity. Missing sources are explicit; no estimates invented.
"""
from datetime import datetime,timezone,timedelta
from math import isfinite
import numpy as np
from app.cache import clear_cache,ttl_cache
from app.database import get_supabase
from app.services.treasury_service import _fetch_fred_series
from app.services.data_status_service import classify_freshness
from app.services.macro_indicators_service import get_indicators
from app.services.market_data_service import get_stored_bars
from app.services.macro_context_service import get_context

# name, unit, cadence, max observation age in days
SERIES={
 "ECBASSETSW":("ECB total assets","EUR millions","weekly",21),
 "JPNASSETS":("BoJ total assets","100 million JPY","monthly",75),
 "DEXUSEU":("USD per EUR","USD/EUR","daily",7),
 "DEXJPUS":("JPY per USD","JPY/USD","daily",7),
 "DEXCHUS":("CNY per USD","CNY/USD","daily",7),
 "DEXUSUK":("USD per GBP","USD/GBP","daily",7),
 "T10YIE":("10-year breakeven inflation","%","daily",7),
 "T5YIFR":("5y5y forward inflation compensation","%","daily",7),
 "THREEFYTP10":("10-year zero-coupon term premium estimate","%","daily",21),
 "NFCI":("Chicago Fed financial conditions","index","weekly",21),
 "RECPROUSM156N":("Smoothed US recession probability","%","monthly",120),
 "CPIAUCSL":("US consumer price index","index","monthly",75),
 "INDPRO":("US industrial production","index","monthly",75),
 "M2SL":("US M2 money stock","USD billions","monthly",75),
 "DTWEXBGS":("Broad trade-weighted US dollar","index","daily",10),
 "DGS10":("10-year Treasury yield","%","daily",7),
 "SP500":("S&P 500 cash index","index","daily",7),
 "SAHMREALTIME":("Real-time Sahm recession indicator","percentage points","monthly",75),
 "FORTREASNET69995":("Foreign net purchases of US Treasuries, all countries","USD millions","monthly",120),
 "FORLTTOTALNET69995":("Foreign net purchases of all US long-term securities, all countries","USD millions","monthly",120),
}
# Legacy data reused, not fetched again.
REUSE={"WALCL","DFII10","VIXCLS","BAMLH0A0HYM2","PCEPILFE","UNRATE","PAYEMS","GDPC1"}
def observations(rows,now):
    out={}
    for r in rows:
        d=str(r["date"])[:10];v=float(r["value"])
        if d<=now.date().isoformat() and isfinite(v):out[d]=v
    return out

def relative_change(values,days):
    dates=sorted(values)
    if not dates:return None
    end=dates[-1];target=(datetime.fromisoformat(end)-timedelta(days=days)).date().isoformat()
    prior=[d for d in dates if d<=target]
    if not prior or values[prior[-1]]<=0 or (datetime.fromisoformat(target)-datetime.fromisoformat(prior[-1])).days>10:return None
    return round((values[end]/values[prior[-1]]-1)*100,4)

def monthly_yoy(values):
    if not values:return None
    end=max(values);year=int(end[:4])-1;prior=f"{year:04d}"+end[4:]
    if prior not in values or values[prior]<=0:return None
    return round((values[end]/values[prior]-1)*100,3)

def summarize(code,values,now):
    name,unit,cadence,age=SERIES[code]
    dates=sorted(values);latest=dates[-1] if dates else None
    return {"code":code,"name":name,"unit":unit,"cadence":cadence,"value":values[latest] if latest else None,
            "change":round(values[latest]-values[dates[-2]],6) if len(dates)>1 else None,
            "yoy_pct":monthly_yoy(values) if cadence=="monthly" and code in {"CPIAUCSL","INDPRO","M2SL","JPNASSETS"} else None,
            "source_url":"https://fred.stlouisfed.org/series/"+code,**classify_freshness(latest,age,now)}

def matched_correlation(series,limit=60):
    """Pair successive common dates; no forward-fill or mismatched windows."""
    dates=sorted(set.intersection(*(set(v) for v in series.values()))) if series else []
    dates=dates[-(limit+1):]
    arrays={}
    for name,values in series.items():
        p=np.asarray([values[d] for d in dates],dtype=float)
        if len(p)<21 or not np.isfinite(p).all():continue
        if name in {"Treasury 10Y","Real yield 10Y"}:x=np.diff(p)
        elif (p>0).all():x=np.diff(np.log(p))
        else:continue
        if np.std(x)>1e-12:arrays[name]=x
    names=list(series)
    matrix=[]
    for a in names:
        matrix.append([round(float(np.corrcoef(arrays[a],arrays[b])[0,1]),3) if a in arrays and b in arrays else None for b in names])
    return {"assets":names,"matrix":matrix,"samples":max(0,len(dates)-1),"as_of":dates[-1] if dates else None,
            "methodology":"Pearson correlation of close-to-close log returns on common dates; yields use percentage-point changes. No forward fill. Nasdaq is QQQ; USD is the broad index."}

def balance_row(name,values,unit,now,age,source):
    d=max(values) if values else None
    return {"bank":name,"value":values[d] if d else None,"unit":unit,"yoy_pct":relative_change(values,365),
            "source_url":source,**classify_freshness(d,age,now)}

async def refresh_institutional():
    db=get_supabase();now=datetime.now(timezone.utc);errors={};written=0
    # The hourly workflow uses the existing FRED key. Only changed/new
    # observations are upserted; bounded history avoids database bloat.
    for code in SERIES:
        try:
            raw=await _fetch_fred_series(code,days_back=800)
            vals=observations(raw,now)
            if not vals:raise ValueError("Empty series")
            previous=db.table("macro_observations").select("date,value").eq("series",code).order("date",desc=True).limit(1000).execute().data
            old=observations(previous,now)
            changed=[{"series":code,"date":d,"value":v} for d,v in vals.items() if old.get(d)!=v]
            for start in range(0,len(changed),500):
                db.table("macro_observations").upsert(changed[start:start+500],on_conflict="series,date").execute()
            written+=len(changed)
        except Exception as exc:errors[code]=type(exc).__name__
    clear_cache()
    return {"rows_upserted":written,"series_errors":errors}

def load_series(db,code,now):
    raw=db.table("macro_observations").select("date,value").eq("series",code).order("date",desc=True).limit(850).execute().data
    return observations(raw,now)

@ttl_cache(seconds=300)
async def get_institutional():
    now=datetime.now(timezone.utc);db=get_supabase()
    values={code:load_series(db,code,now) for code in sorted(set(SERIES)|REUSE)}
    indicators={code:summarize(code,values[code],now) for code in SERIES}
    legacy={r["series"]:r for r in (await get_indicators())["indicators"]}
    banks=[balance_row("Federal Reserve",values["WALCL"],"USD millions",now,21,"https://fred.stlouisfed.org/series/WALCL"),
           balance_row("European Central Bank",values["ECBASSETSW"],"EUR millions",now,21,"https://fred.stlouisfed.org/series/ECBASSETSW"),
           balance_row("Bank of Japan",values["JPNASSETS"],"100 million JPY",now,75,"https://fred.stlouisfed.org/series/JPNASSETS")]
    for bank,source in [("Bank of England","https://www.bankofengland.co.uk/weekly-report/balance-sheet-and-weekly-report"),("People's Bank of China","https://data.bis.org/topics/CBTA")]:
        banks.append({"bank":bank,"value":None,"unit":None,"yoy_pct":None,"source_url":source,"state":"not_connected","as_of":None,"age_days":None})
    # Compare growth rates rather than add incompatible currencies/periods.
    growth=[b["yoy_pct"] for b in banks if b["state"]=="recent" and b["yoy_pct"] is not None]
    breadth={"expanding":sum(v>0 for v in growth),"contracting":sum(v<0 for v in growth),"flat":sum(v==0 for v in growth),"covered":len(growth),"total":len(banks)}
    gold=await get_stored_bars("XAUUSD",days_back=180);nq=await get_stored_bars("NQ",days_back=180)
    market=lambda bars:{b["datetime"][:10]:float(b["close"]) for b in bars if b["datetime"][:10]<now.date().isoformat()}
    before_today=lambda code:{d:v for d,v in values[code].items() if d<now.date().isoformat()}
    corr=matched_correlation({"Gold":market(gold),"QQQ":market(nq),"S&P 500":before_today("SP500"),"USD broad":before_today("DTWEXBGS"),
                              "Treasury 10Y":before_today("DGS10"),"Real yield 10Y":before_today("DFII10"),"VIX":before_today("VIXCLS")})
    context=await get_context()
    def recent_value(code):
        item=indicators.get(code) or legacy.get(code) or {}
        return item.get("value") if item.get("state")=="recent" else None
    def recent_yoy(code):
        item=indicators.get(code) or legacy.get(code) or {}
        return item.get("yoy_pct") if item.get("state")=="recent" else None
    cpi=recent_yoy("CPIAUCSL");core=recent_yoy("PCEPILFE");nfci=recent_value("NFCI");vix=recent_value("VIXCLS")
    rec=recent_value("RECPROUSM156N")
    sahm=recent_value("SAHMREALTIME")
    cpi_values=values["CPIAUCSL"]
    cpi_dates=sorted(cpi_values)
    cpi_runrate=None
    if cpi is not None and len(cpi_dates)>=4:
        end=datetime.fromisoformat(cpi_dates[-1]);year=end.year;month=end.month-3
        if month<=0:year-=1;month+=12
        start=f"{year:04d}-{month:02d}-01"
        if start in cpi_values and cpi_values[start]>0:
            cpi_runrate=round(((cpi_values[cpi_dates[-1]]/cpi_values[start])**4-1)*100,3)
    # Financial conditions are diagnostics, not causal predictions.
    risk="unknown" if nfci is None or vix is None else "risk_off" if nfci>0.25 or vix>=25 else "risk_on" if nfci<0 and vix<20 else "mixed"
    prior_core=None
    pce=values["PCEPILFE"]
    if pce:
        previous={d:v for d,v in pce.items() if d<max(pce)}
        prior_core=monthly_yoy(previous)
    inflation="unknown" if core is None or prior_core is None else "accelerating" if core-prior_core>0.1 else "disinflating" if prior_core-core>0.1 else "stable"
    # Forward inflation compensation includes risk/liquidity premia, not a forecast.
    return {"checked_at":now.isoformat(),"indicators":list(indicators.values()),"balance_sheets":banks,"liquidity_breadth":breadth,
            "financial_regime":risk,"inflation_regime":inflation,"cpi_yoy":cpi,"core_pce_yoy":core,
            "recession_smoothed_pct":rec,"sahm_rule_pp":sahm,"sahm_signal":None if sahm is None else sahm>=.5,"cpi_3m_annualized_pct":cpi_runrate,"industrial_production_yoy":recent_yoy("INDPRO"),"m2_yoy":recent_yoy("M2SL"),
            "correlation":corr,"us_liquidity":context["liquidity"],"policy":context["policy"],"fed_target_midpoint":context["fed_target_midpoint"],
            "methodology":"Published macro observations, not point-in-time vintage data. Balance-sheet breadth uses local-currency year-over-year growth and is not total world liquidity. Smoothed recession probability is a lagged coincident measure, not a forward forecast. Inflation compensation includes risk and liquidity premia. CPI three-month annualized growth is a mechanical run-rate, not a forecast. Capital flow data are reported TIC net purchases, not changes in holdings or price-based estimates."}
