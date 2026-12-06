"""Fixed historical comparisons, not prospective qualification or model promotion."""
import asyncio
from datetime import datetime,timezone
from app.cache import ttl_cache
from app.services import assistant_research as research,gold_broker_learning as engine,marginpad_learning as nasdaq
from app.services.continuous_learning_service import digest

def compare(asset,frames):
    bars=frames["M15"]
    if len(bars)<300 or len(frames["H1"])<20 or len(frames["H4"])<12:return {"state":"insufficient_history","source":research.LABELS[asset]}
    features=(engine.features if asset=="XAUUSD" else nasdaq.features)(frames)
    events=engine.event_map(bars,features[3]);start=max(96,len(bars)-360);end=len(bars)
    # Deterministic predeclared grid representatives; no winner selection.
    rules=[];seen=set()
    for rule in engine.GRID:
        if rule["model"] in seen:continue
        seen.add(rule["model"]);rules.append(rule)
        if len(rules)>=4:break
    rows=[]
    for rule in rules:
        base=engine.simulate(bars,events,rule,start,end)
        trailing=engine.simulate(bars,events,{**rule,"trailing_research":True},start,end)
        rows.append({"rule":rule,"fixed_exit":base,"trailing_exit":trailing,"comparison":"exploratory; no independent prospective edge established"})
    return {"state":"historical_comparison","source":research.LABELS[asset],"start":bars[start]["datetime"],"end":bars[-1]["datetime"],"data_hash":digest(frames),"bars":end-start,"comparisons":rows,"research_only":True,"automatic_promotion":False,"methodology":"Same native observations, fixed representative rule per model, next-open entry, adverse stop-first ambiguity, engine costs and unresolved gaps. Trailing activates after +1R close, uses prior three completed bars, and applies only to next candle. Historical exploration, no prospective qualification or trade recommendation."}

@ttl_cache(seconds=300)
async def run(asset):
    if asset not in research.ASSETS:raise ValueError("Invalid asset")
    now=datetime.now(timezone.utc)
    def load():
        frames={}
        for f,n,m in (("M15",1000,15),("H1",500,60),("H4",240,240)):
            raw=research.native_rows(asset,f,n)
            # Preserve native spread cost metadata after completed OHLC validation.
            checked=research.completed(raw,now,m)
            from app.services.tickerall_service import parse
            original={parse(x["datetime"]).isoformat():x for x in raw}
            frames[f]=[{**x,"spread":original[x["datetime"]].get("spread")} for x in checked]
        return compare(asset,frames)
    async with engine.LOCK:
        return await asyncio.to_thread(load)
