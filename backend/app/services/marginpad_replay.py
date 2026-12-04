"""Prefix-only NAS100 historical replay. Never reads beyond selected replay timestamp."""
from app.services import marginpad_service as mp,marginpad_learning as learning,gold_broker_learning as engine
from app.services.tickerall_service import parse

def replay(index):
    if not mp.enabled():return {"state":"disabled","bars":[]}
    frames=learning.load();all_bars=frames["M15"];n=len(all_bars)
    if n<96:return {"state":"collecting_history","bars":[],"available":n}
    i=max(95,min(n-1,index));bars=all_bars[:i+1]
    cutoff=parse(bars[-1]["datetime"])
    from datetime import timedelta
    as_of=cutoff+timedelta(minutes=15)
    d=learning.features({"M15":bars,"H1":[b for b in frames["H1"] if parse(b["datetime"])+timedelta(hours=1)<=as_of],"H4":[b for b in frames["H4"] if parse(b["datetime"])+timedelta(hours=4)<=as_of]})
    events=engine.event_map(bars[-96:],d[3][-96:]).get(95,[])
    return {"state":"historical_replay","index":i,"minimum_index":95,"maximum_index":n-1,"as_of":as_of.isoformat(),"bars":bars[-180:],"bias":{1:"long",0:"neutral",-1:"short"}[d[3][-1]],"patterns":events,"methodology":"Stored NAS100 completed candles, causal prefix only. No future candles, trained-on-future weights, or simulated fills."}
