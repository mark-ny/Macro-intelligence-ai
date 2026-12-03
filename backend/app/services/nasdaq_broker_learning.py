"""Optional broker-mapped Nasdaq research. Never mixes QQQ or Gold data."""
import asyncio
from datetime import timedelta
from app.config import get_settings
from app.services import tickerall_service as feed,gold_broker_learning as engine

VERSION="broker-nasdaq-index-research-v1"
LOCK=engine.LOCK  # serialize native training on the free backend

def symbol():
    s=get_settings()
    value=s.tickerall_nasdaq_symbol.strip()
    return value if not getattr(s,"marginpad_enabled",False) and s.tickerall_nasdaq_research_enabled and value and value!=s.tickerall_gold_symbol.strip() else ""

def cohorts(instrument,fields="*"):
    return engine.scoped("broker_learning_cohorts").select(fields).eq("dataset",feed.dataset()).eq("symbol",instrument).eq("version",VERSION).order("observation_date",desc=True)

def load(instrument):
    return {f:engine.read(f,n,instrument=instrument) for f,n in (("M15",engine.MAX),("H1",1500),("H4",600))}

async def refresh():
    instrument=symbol()
    if not feed.configured() or not instrument:return {"state":"disabled","asset_errors":{}}
    async with LOCK:
        try:
            frames=await asyncio.to_thread(load,instrument);bars=frames["M15"]
            counts={k:len(v) for k,v in frames.items()}
            if len(bars)<engine.MIN or counts["H1"]<24 or counts["H4"]<12:return {"state":"collecting_history","counts":counts,"asset_errors":{}}
            if feed.now()-feed.parse(bars[-1]["datetime"])>timedelta(days=4):return {"state":"stale_history","asset_errors":{}}
            rows=await asyncio.to_thread(lambda:cohorts(instrument).limit(1).execute().data)
            latest=rows[0] if rows else None
            if latest and latest["forward"] is None:
                result=await asyncio.to_thread(engine.forward,latest["artifact"],latest["frozen_at"],instrument)
                if result is None:return {"state":"collecting_forward","asset_errors":{}}
                await asyncio.to_thread(lambda:engine.scoped("broker_learning_cohorts").update({"forward":result,"evaluated_at":feed.iso(feed.now())}).eq("id",latest["id"]).eq("dataset",feed.dataset()).eq("symbol",instrument).eq("version",VERSION).is_("evaluated_at","null").execute())
            if latest and (sum(b["datetime"]>latest["artifact"]["trained_through"] for b in bars)<engine.RETRAIN or latest["observation_date"]==bars[-1]["datetime"][:10]):return {"state":"awaiting_new_bars","asset_errors":{}}
            artifact,historical=await asyncio.to_thread(engine.fit,frames)
            if historical["valid_feature_bars"]<200 or historical["valid_steps"]<50:return {"state":"insufficient_aligned_coverage","asset_errors":{}}
            row={"dataset":feed.dataset(),"symbol":instrument,"version":VERSION,"observation_date":bars[-1]["datetime"][:10],"frozen_at":feed.iso(feed.now()),"artifact":artifact,"historical":historical}
            await asyncio.to_thread(lambda:engine.scoped("broker_learning_cohorts").upsert(row,on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
            return {"state":"frozen","asset_errors":{}}
        except Exception as exc:return {"state":"failed","asset_errors":{"broker_nasdaq":type(exc).__name__}}

def report():
    instrument=symbol()
    if not feed.configured() or not instrument:return {"state":"disabled","symbol":None,"history":[],"counts":{}}
    counts={f:engine.scoped("broker_candles").select("bar_start",count="exact").eq("dataset",feed.dataset()).eq("symbol",instrument).eq("timeframe",f).limit(1).execute().count or 0 for f in ("M15","H1","H4")}
    rows=cohorts(instrument,"id,observation_date,frozen_at,historical,forward").limit(3).execute().data
    return {"state":"ready" if rows else "collecting_history","symbol":instrument,"history":rows,"counts":counts,"required_m15":engine.MIN,
        "methodology":"Explicit broker Nasdaq-index mapping; may be a CFD, not verified exchange-traded NQ futures. Separate native observations and frozen models, estimated percentage costs only. No alerts or orders."}
