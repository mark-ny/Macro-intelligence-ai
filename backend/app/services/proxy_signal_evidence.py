"""Strict price-only forward signal evidence for the separate proxy feed.

One attempt at a time. Unfilled, timed-out, coverage-unknown and ambiguous
attempts are failures for target-success. No actual fill or profitability claim.
"""
from math import sqrt,isfinite
from app.services.advanced_ict_service import utc_time,INTERVAL

VERSION="proxy-signal-evidence-v1"
MIN_ATTEMPTS=100
MIN_DAYS=20
COST=.05

def measure(bars,events,rule,data,q,start,end):
    from app.services.intraday_learning_service import action
    _,_,states,gates=data
    counts={};attempts=wins=filled=unknown=0;net=0.;days=set();i=start
    while i+12<end:
        vote=action(q,states[i],0,gates[i])
        candidate=next((p for p in events.get(i,[]) if p["model"]==rule["model"] and p["side"]==vote),None)
        if not candidate:
            i+=1;continue
        side=candidate["side"];reference=candidate["entry"]
        risk=abs(reference-candidate["stop"])*rule["stop_factor"]
        if not isfinite(risk) or risk<=0:
            i+=1;continue
        stop=reference-side*risk;target=reference+side*risk*rule["target_r"]
        if side*(target-candidate["target"])>0:
            i+=1;continue
        attempts+=1;days.add(utc_time(bars[i]["datetime"]).date().isoformat())
        entry=None;exit_=None;reason="unfilled";last=i
        for j in range(i+1,i+13):
            x=bars[j];last=j
            if utc_time(x["datetime"])-utc_time(bars[j-1]["datetime"])!=INTERVAL:
                reason="coverage_unknown";unknown+=1;break
            if entry is None:
                if j>i+3:break
                o=x["open"]
                if side*(o-stop)<=0 or side*(target-o)<=0:reason="opening_gap";break
                if rule["entry"]=="retrace":
                    level=reference-side*.25*risk
                    if not x["low"]<=level<=x["high"]:
                        if (x["low"]<=stop or x["high"]>=target) if side==1 else (x["high"]>=stop or x["low"]<=target):
                            reason="invalidated_before_entry";break
                        continue
                    entry=level;filled+=1
                    # On a limit entry candle do not assume the target followed entry.
                    if (x["low"]<=stop if side==1 else x["high"]>=stop):
                        exit_=stop;reason="stop_or_ambiguous";break
                    continue
                entry=o;filled+=1
            hit_stop=x["low"]<=stop if side==1 else x["high"]>=stop
            hit_target=x["high"]>=target if side==1 else x["low"]<=target
            if hit_stop:
                exit_=min(x["open"],stop) if side==1 else max(x["open"],stop);reason="stop_or_ambiguous";break
            if hit_target:exit_=target;reason="target";break
            if j==i+12:exit_=x["close"];reason="time_exit"
        if entry is not None and exit_ is not None:
            pnl=side*(exit_/entry-1)*100-2*COST
            net+=pnl;wins+=int(reason=="target" and pnl>0)
        counts[reason]=counts.get(reason,0)+1;i=max(i+1,last+1)
    rate=wins/attempts if attempts else None
    lower=None
    if attempts:
        z=1.96;n=attempts
        lower=max(0,(rate+z*z/(2*n)-z*sqrt(rate*(1-rate)/n+z*z/(4*n*n)))/(1+z*z/n))
    return {"version":VERSION,"attempts":attempts,"filled_simulations":filled,"target_wins":wins,"unknown":unknown,
        "distinct_days":len(days),"observed_target_rate":rate,"wilson_lower":lower,"known_net_sum_pct":round(net,6),
        "reasons":counts,"state":"collecting_evidence" if attempts<MIN_ATTEMPTS or len(days)<MIN_DAYS else "threshold_met_research_only" if lower>=.8 and unknown/attempts<=.05 and net>0 else "threshold_not_met",
        "minimum_attempts":MIN_ATTEMPTS,"minimum_days":MIN_DAYS,"automatic_promotion":False}
