"""Causal historical intermarket research, frozen independently of the price-only curriculum."""
from math import isfinite
from statistics import mean
from datetime import date
from app.services.continuous_learning_service import digest

VERSION="academy-intermarket-v1"
MIN_MATCHED=120
def fit(primary,peer):
    # Same-day joins are used only for return alignment. Predict at the
    # next primary close using information at least one calendar day old.
    # Never fill a missing historical observation with today's peer data.
    def dates(rows,key):
        out={}
        for r in rows:
            d=date.fromisoformat(r[key][:10]);p=float(r["close"])
            if not isfinite(p) or p<=0:raise ValueError("InvalidIntermarketPrice")
            if d in out and out[d]!=p:raise ValueError("ConflictingIntermarketPrice")
            out[d]=p
        return out
    a,b=dates(primary,"datetime"),dates(peer,"date")
    common=sorted(a.keys()&b.keys());examples=[]
    for i in range(2,len(common)-1):
        d0,d1,d2,d3=common[i-2:i+2]
        if max((d1-d0).days,(d2-d1).days,(d3-d2).days)>4:continue
        primary_move=a[d1]/a[d0]-1;peer_move=b[d1]/b[d0]-1
        regime=("aligned_up" if primary_move>0 and peer_move>0 else "aligned_down" if primary_move<0 and peer_move<0 else "divergent")
        examples.append({"feature_date":d1.isoformat(),"decision_date":d2.isoformat(),"outcome_date":d3.isoformat(),"regime":regime,"return_pct":(a[d3]/a[d2]-1)*100})
    cut=int(len(examples)*.7)
    if len(examples)<MIN_MATCHED or cut<60:return {"state":"collecting_history","matched":len(common),"examples":len(examples),"minimum":MIN_MATCHED}
    train=examples[:cut];test=[e for e in examples[cut:] if e["decision_date"]>train[-1]["outcome_date"]]
    tables={}
    for e in train:tables.setdefault(e["regime"],[]).append(e["return_pct"])
    policy={k:(1 if mean(v)>.1 else -1 if mean(v)<-.1 else 0) for k,v in tables.items() if len(v)>=10}
    returns=[];exposed=0
    for e in test:
        side=policy.get(e["regime"],0);exposed+=int(side!=0)
        returns.append(side*e["return_pct"]-(.1 if side else 0))
    return {"state":"evaluated" if len(test)>=30 else "collecting_history","matched":len(common),"examples":len(examples),"training_examples":len(train),"holdout_examples":len(test),"exposed":exposed,"mean_net_pct":mean(returns) if returns else None,"policy":policy,"training_hash":digest(train),"holdout_hash":digest(test),"train_end":train[-1]["outcome_date"],"holdout_start":test[0]["decision_date"] if test else None,"minimum":MIN_MATCHED,"methodology":"Actual historical common dates; lagged peer and primary returns, frozen development policy, purged later holdout, 10bps modeled cost. Evaluated capability is not proof of a profitable strategy."}
