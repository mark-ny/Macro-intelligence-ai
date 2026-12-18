"""Gold-only completed-bar ICT research with fresh native bid/ask checks."""
from datetime import timedelta
from app.services import tickerall_service as feed,tickerall_stream as stream
from app.services import gold_broker_learning as learning
from app.services.intraday_models_service import patterns,contiguous_tail
from app.services.ict_workspace_service import structure_events,gap_zones,order_blocks,rank_liquidity

def close_time(bar,frame):return feed.parse(bar["datetime"])+timedelta(seconds=feed.FRAMES[frame])
def fresh(bar,frame,now,seconds):
    return 0<=(now-close_time(bar,frame)).total_seconds()<=seconds
def confirmation_reason(bars, side, now, setup_end):
    if now < setup_end + timedelta(minutes=5):
        return "awaiting_completed_m5_after_setup"
    if len(bars) < 3:
        return "insufficient_m5_bars"
    b = bars[-3:]
    close = close_time(b[-1], "M5")
    if close > now or close <= setup_end or now - close >= timedelta(minutes=5):
        return "stale_or_incomplete_m5"
    ts = [feed.parse(x["datetime"]) for x in b]
    if any(y-x != timedelta(minutes=5) for x, y in zip(ts, ts[1:])):
        return "missing_m5_coverage"
    breakout = (b[-1]["close"] > max(x["high"] for x in b[:-1]) if side == 1
                else b[-1]["close"] < min(x["low"] for x in b[:-1]))
    return None if breakout else "m5_breakout_unconfirmed"


def m5_confirm(bars, side, now, setup_end):
    return confirmation_reason(bars, side, now, setup_end) is None


def uninvalidated(p,bars,now):
    # Require all completed M5 observations since confirmation; a target
    # or stop already crossed on the bid path invalidates the idea.
    start=feed.parse(p["confirmed_at"])
    end=now.replace(minute=now.minute//5*5,second=0,microsecond=0)
    after=[b for b in bars if feed.parse(b["datetime"])>=start and close_time(b,"M5")<=end]
    expected=int((end-start).total_seconds()//300)
    if expected<1 or len(after)!=expected:return False
    if any(feed.parse(b["datetime"])!=start+i*timedelta(minutes=5) for i,b in enumerate(after)):return False
    for b in after:
        if p["side"]==1 and (b["low"]<=p["stop"] or b["high"]>=p["target"]):return False
        if p["side"]==-1:
            # Bid bars alone cannot establish an unbreached ask stop.
            # A bar-level spread is a conservative approximation, not a
            # verified intrabar ask path.
            if b.get("spread") is None:return False
            if b["high"]+b["spread"]>=p["stop"] or b["low"]<=p["target"]:return False
    return True
def qualify(p,quote,now):
    if not quote or not quote.get("fresh"):return None
    if not 0<=(now-feed.parse(quote["timestamp"])).total_seconds()<=20:return None
    side=p["side"];bid=float(quote["bid"]);ask=float(quote["ask"])
    if not 0<bid<=ask:return None
    entry=ask if side==1 else bid
    stop=p["stop"];target=p["target"]
    # Bid-chart levels are not ask-path history. On a short, observe the
    # executable ask against both levels; require both sides inside.
    if not stop<bid<=ask<target if side==1 else not target<bid<=ask<stop:return None
    spread=ask-bid
    if spread>min(abs(entry-stop)*.15,entry*.001):return None
    allowance=entry*.00025+stop*.00025
    risk=abs(entry-stop)+allowance
    reward=side*(target-entry)-entry*.00025-target*.00025
    if reward/risk<1.5:return None
    return {**p,"reference_entry":p["entry"],"entry":entry,"bid":bid,"ask":ask,"spread":spread,"net_rr":round(reward/risk,3),
        "quote_at":quote["timestamp"],"expires_at":(feed.parse(quote["timestamp"])+timedelta(seconds=20)).isoformat(),
        "mode":"experimental_quote_checked_research"}
def native_structure(bars,frame):
    # Don't derive FVG or blocks across a discontinuity.
    clean=[]
    for b in reversed(bars[-150:]):
        if clean and feed.parse(clean[-1]["datetime"])-feed.parse(b["datetime"])!=timedelta(seconds=feed.FRAMES[frame]):break
        clean.append(b)
    clean.reverse()
    ev=structure_events(clean) if len(clean)>=10 else []
    zones=(gap_zones(clean)+order_blocks(clean,ev)) if len(clean)>=3 else []
    return {"structure":ev[-12:],"zones":[z for z in zones if z["status"] not in ("filled","invalidated")][-12:],
      "targets":rank_liquidity(clean,[]) if len(clean)>=10 else [],"coverage":len(clean)}
def calculate(frames,m5,quote,now):
    b=frames["M15"]
    overlays=native_structure(b,"M15") if b else {"structure":[],"zones":[],"targets":[],"coverage":0}
    result={"symbol":learning.symbol(),"as_of":close_time(b[-1],"M15").isoformat() if b else None,
       "state":"awaiting_fresh_completed_bars","bias":"neutral","candidates":[],"qualified":[],"overlays":overlays,
       "higher_timeframes":{f:native_structure(frames[f],f)["structure"][-1:] for f in ("H1","H4")},
       "methodology":"Native Gold only, closed M15/H1/H4 structure, M5 confirmation, fresh bid/ask; research-only, not broker orders."}
    if not b or not fresh(b[-1],"M15",now,1200):return result
    _,_,states,gates=learning.features(frames)
    if not states or states[-1] is None:result["state"]="insufficient_aligned_timeframes";return result
    from app.services.gold_paper_feedback import regime
    from app.services.gold_alignment_research import votes
    result["timeframe_votes"] = votes(states[-1])
    side=gates[-1];result["market_regime"]=regime(states[-1],side);result["bias"]="long" if side==1 else "short" if side==-1 else "neutral"
    result["candidates"]=patterns(b)
    if not side:result["state"]="timeframes_not_aligned";return result
    if not m5_confirm(m5,side,now,close_time(b[-1],"M15")):result["state"]="awaiting_m5_confirmation";return result
    if not quote or not quote.get("fresh"):result["state"]="awaiting_fresh_quote";return result
    qualified=[]
    for p in result["candidates"]:
        if p["side"]!=side or not uninvalidated(p,m5,now):continue
        q=qualify(p,quote,now)
        if q:qualified.append(q)
    result["qualified"]=sorted(qualified,key=lambda x:(-x["net_rr"],x["model"]))
    result["state"]="qualified_research" if qualified else "no_qualified_setup"
    return result
def scan():
    if not feed.configured() or not learning.symbol():return {"state":"disabled","qualified":[],"candidates":[]}
    frames=learning.load(160)
    five=learning.read("M5",24)
    quote=stream.snapshot()["quotes"].get(learning.symbol());now=feed.now()
    result=calculate(frames,five,quote,now)
    # The raw technical radar remains visible for research. Only a frozen,
    # forward-screened model can qualify an experimental paper entry.
    from app.services import gold_broker_paper as paper,gold_signal_validation as validation
    state=(paper.load_state(False) or {}).get("state",{})
    raw=result["qualified"]
    result["technical_qualified_count"]=len(raw)
    from app.services import gold_practice_diagnostics as diagnostics
    result["practice_candidates"],result["practice_decisions"]=diagnostics.explore(frames,five,quote,now)
    if raw:
        selected,evidence=validation.qualify_model(raw,learning.features(frames),state,validation.selected_policy(state))
        result["qualified"]=selected
        result["state"]="model_qualified_research" if selected else "model_abstained"
        result["validation"]=evidence
    else:
        result["validation"]={**validation.evidence(state.get("validation"),feed.now()),"model_state":"no_technical_setup"}
    return result
