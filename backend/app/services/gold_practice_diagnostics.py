"""Research-only candidate decisions, independent of primary signal selection."""
from datetime import timedelta
from math import isfinite
from hashlib import sha256
from app.services import tickerall_service as feed, gold_broker_radar as radar
from app.services import gold_broker_learning as engine
from app.services.gold_paper_feedback import regime
from app.services.continuous_learning_service import digest

VERSION = "gold-practice-diagnostics-v1"
LAST = None


def quote_reason(p, quote, now):
    if not quote or not quote.get("fresh"):
        return "missing_or_stale_quote"
    try:
        if not 0 <= (now-feed.parse(quote["timestamp"])).total_seconds() <= 20:
            return "quote_age_outside_20_seconds"
        bid, ask = float(quote["bid"]), float(quote["ask"])
        if not all(isfinite(v) for v in (bid,ask)) or not 0 < bid <= ask:
            return "invalid_bid_ask"
        side, stop, target = p["side"], p["stop"], p["target"]
        entry = ask if side == 1 else bid
        if not (stop < bid <= ask < target if side == 1 else target < bid <= ask < stop):
            return "price_outside_stop_target"
        if ask-bid > min(abs(entry-stop)*.15,entry*.001):
            return "spread_too_wide"
        risk=abs(entry-stop)+(entry+stop)*.00025
        reward=side*(target-entry)-(entry+target)*.00025
        if risk<=0 or reward/risk<1.5:
            return "net_reward_risk_below_1_5"
    except (KeyError,TypeError,ValueError,feed.FeedError):
        return "invalid_quote_or_levels"
    return None


def path_reason(p, bars, now):
    start=feed.parse(p["confirmed_at"])
    end=now.replace(minute=now.minute//5*5,second=0,microsecond=0)
    expected=int((end-start).total_seconds()//300)
    if expected<1:
        return "awaiting_completed_m5_after_setup"
    after=[b for b in bars if start<=feed.parse(b["datetime"])<end]
    if len(after)!=expected or any(feed.parse(b["datetime"])!=start+i*timedelta(minutes=5) for i,b in enumerate(after)):
        return "missing_m5_coverage"
    for b in after:
        if p["side"] == 1 and (b["low"]<=p["stop"] or b["high"]>=p["target"]):
            return "prior_stop_or_target_touch"
        if p["side"] == -1:
            if b.get("spread") is None:
                return "missing_historical_ask_path"
            if b["high"]+b["spread"]>=p["stop"] or b["low"]<=p["target"]:
                return "prior_stop_or_target_touch"
    return None


def identify(p, reason, lane="practice"):
    return {"model":p.get("model"),"side":p.get("side"),"confirmed_at":p.get("confirmed_at"),
            "regime":p.get("entry_regime"),"reason":reason,"lane":lane}


def explore(frames, m5, quote, now):
    """Independent technical research even for mixed or ranging markets.
    No missing coverage, quote, risk or M5 confirmation bypass."""
    b=frames["M15"]
    if not b or not radar.fresh(b[-1],"M15",now,1200):
        return [],[identify({},"stale_m15")]
    _,_,states,gates=engine.features(frames)
    raw=radar.patterns(b)
    if not raw:
        return [],[identify({},"no_detected_pattern")]
    candidates, decisions=[],[]
    for raw_p in raw:
        p={**raw_p,"entry_regime":regime(states[-1],gates[-1]) if states else "unavailable"}
        reason=None
        if not states or states[-1] is None:
            reason="missing_aligned_feature_coverage"
        elif len(m5)<3:
            reason="insufficient_m5_bars"
        elif not radar.m5_confirm(m5,p["side"],now,radar.close_time(b[-1],"M15")):
            reason="m5_direction_or_freshness_unconfirmed"
        else:
            reason=path_reason(p,m5,now) or quote_reason(p,quote,now)
        if not reason:
            checked=radar.qualify(p,quote,now)
            if checked:
                candidates.append(checked)
            else:
                reason="quote_revalidation_failed"
        decisions.append(identify(p,reason or "technical_candidate_ready"))
    return candidates,decisions


def persist(decisions, now):
    """Persist each distinct decision snapshot per five-minute bucket.
    Rows are bounded by state changes, duplicate retries are immutable."""
    global LAST
    if not decisions:
        return
    stamp=now.strftime("%H%M")
    slot=int(now.timestamp())//300
    fingerprint=digest(decisions)
    token=(slot,fingerprint)
    if token==LAST:
        return
    version=VERSION+"-"+str(slot)+"-"+fingerprint[:16]
    engine.scoped("broker_learning_cohorts").upsert({
        "dataset":feed.dataset(),"symbol":engine.symbol(),"version":version,
        "observation_date":now.date().isoformat(),"frozen_at":feed.iso(now),
        "artifact":{"fingerprint":fingerprint},"historical":{"decisions":decisions,
            "state":"sampled_decisions","automatic_promotion":False,"real_orders":False}
    },on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute()
    LAST=token


def report():
    rows=(engine.scoped("broker_learning_cohorts").select("frozen_at,historical")
          .eq("dataset",feed.dataset()).eq("symbol",engine.symbol())
          .like("version",VERSION+"-%").order("frozen_at",desc=True).limit(40).execute().data or [])
    return {"snapshots":rows,"note":"Sampled decision observations, not unique trade counts or fills."}
