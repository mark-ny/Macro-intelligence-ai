"""Research-only candidate decisions, independent of primary signal selection."""
from datetime import timedelta
from math import isfinite
from collections import Counter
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


def sampled_path_reason(p, now):
    """Recheck through the current quote, including the forming interval."""
    sample = radar.stream.ASK_HISTORY.sample(engine.symbol(), feed.parse(p["confirmed_at"]), now)
    if sample is None:
        return "missing_historical_ask_path"
    if (sample["high"] >= p["stop"] or sample["low"] <= p["target"]
            or p["completed_bid_high"] + sample["max_spread"] >= p["stop"]):
        return "prior_stop_or_target_touch"
    return None


def path_reason(p, bars, now, *, allow_sampled=False):
    start=feed.parse(p["confirmed_at"])
    end=now.replace(minute=now.minute//5*5,second=0,microsecond=0)
    expected=int((end-start).total_seconds()//300)
    if expected<1:
        return "awaiting_completed_m5_after_setup"
    after=[b for b in bars if start<=feed.parse(b["datetime"])<end]
    if len(after)!=expected or any(feed.parse(b["datetime"])!=start+i*timedelta(minutes=5) for i,b in enumerate(after)):
        return "missing_m5_coverage"
    if p["side"] == -1 and any(b.get("spread") is None for b in after):
        if not allow_sampled:
            return "missing_historical_ask_path"
        if any(b["low"] <= p["target"] or b["high"] + (b.get("spread") or 0) >= p["stop"]
               for b in after):
            return "prior_stop_or_target_touch"
        p["completed_bid_high"] = max(b["high"] for b in after)
        reason = sampled_path_reason(p, now)
        if reason:
            return reason
        p["path_basis"] = "sampled_native_ask"
        return None
    for b in after:
        if p["side"] == 1 and (b["low"]<=p["stop"] or b["high"]>=p["target"]):
            return "prior_stop_or_target_touch"
        if p["side"] == -1:
            if b["high"]+b["spread"]>=p["stop"] or b["low"]<=p["target"]:
                return "prior_stop_or_target_touch"
    return None


def identify(p, reason, lane="practice"):
    extra = {key: p[key] for key in ("timeframe_votes", "path_basis", "confirmation_bar") if key in p}
    return {**extra,"model":p.get("model"),"side":p.get("side"),"confirmed_at":p.get("confirmed_at"),
            "regime":p.get("entry_regime"),"reason":reason,"lane":lane}


def explore(frames, m5, quote, now):
    """Independent technical research even for mixed or ranging markets.
    No missing coverage, quote, risk or M5 confirmation bypass."""
    b=frames["M15"]
    if not b or not radar.fresh(b[-1],"M15",now,1200):
        return [],[identify({},"stale_m15")]
    _,_,states,gates=engine.features(frames)
    from app.services.gold_alignment_research import votes
    raw = radar.patterns(b)
    # At the next M15 close the third M5 confirmation becomes visible just
    # as the radar rolls to a new pattern. Test the original prefix once more.
    if len(b) >= 2 and radar.close_time(b[-2], "M15") + timedelta(minutes=15) == radar.close_time(b[-1], "M15"):
        if now < radar.close_time(b[-2], "M15") + timedelta(minutes=20) and len(states) >= 2 and states[-2] is not None:
            raw.extend(radar.patterns(b[:-1]))
    if not raw:
        return [],[identify({},"no_detected_pattern")]
    candidates, decisions=[],[]
    for raw_p in raw:
        setup = feed.parse(raw_p["confirmed_at"])
        # The third confirmation belongs to the original setup, even after
        # the M15 rollover. Keep its feature votes and regime fixed.
        index = -1 if setup == radar.close_time(b[-1], "M15") else -2
        state = states[index] if len(states) >= -index else None
        p = {**raw_p, "entry_regime": regime(state, gates[index]) if state is not None else "unavailable",
             "timeframe_votes": votes(state)}
        if now >= setup + timedelta(minutes=20):
            reason = "setup_expired"
        elif state is None or not states or states[-1] is None:
            reason = "missing_aligned_feature_coverage"
        else:
            reason = radar.confirmation_reason(m5, p["side"], now, setup)
            if not reason:
                p["confirmation_bar"] = int((radar.close_time(m5[-1], "M5") - setup).total_seconds() // 300)
                reason = path_reason(p, m5, now, allow_sampled=True) or quote_reason(p, quote, now)
        if not reason:
            checked=radar.qualify(p,quote,now)
            if checked:
                # Never carry a practice decision across the next M5 boundary.
                deadline = radar.close_time(m5[-1], "M5") + timedelta(minutes=5)
                checked["expires_at"] = min(feed.parse(checked["expires_at"]), deadline).isoformat()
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


def summarize(rows):
    samples = Counter()
    setups = {}
    for row in rows:
        for d in row["historical"]["decisions"]:
            key = (d["lane"], d["reason"])
            samples[key] += 1
            if d.get("confirmed_at") and d.get("model"):
                setups.setdefault(key, set()).add((d["confirmed_at"], d["model"], d["side"]))
    return [{"lane": k[0], "reason": k[1], "checks": n, "distinct_setups": len(setups.get(k, ()))}
            for k, n in samples.most_common()]


def report():
    rows=(engine.scoped("broker_learning_cohorts").select("frozen_at,historical")
          .eq("dataset",feed.dataset()).eq("symbol",engine.symbol())
          .like("version",VERSION+"-%").order("frozen_at",desc=True).limit(40).execute().data or [])
    from app.services import gold_rejection_review as rejection
    try:
        follow_up = rejection.report(VERSION)
    except Exception as exc:
        follow_up = {"state": "unavailable", "error": type(exc).__name__}
    return {"snapshots": rows, "summary": summarize(rows), "rejected_setups": follow_up,
            "note":"Sampled decision observations, not unique trade counts or fills."}


def confirmation_replay(bars, m5):
    """Study recovered candles without manufacturing quotes, fills or outcomes."""
    by_open = {feed.parse(b["datetime"]): i for i, b in enumerate(m5)}
    counts = Counter()
    events = []
    for i in range(max(23, len(bars)-97), len(bars)-1):
        start = radar.close_time(bars[i], "M15")
        for p in radar.patterns(bars[max(0, i-95):i+1]):
            reason = "m5_breakout_unconfirmed"
            for n in (1, 2, 3):
                end = start + timedelta(minutes=5*n)
                j = by_open.get(end - timedelta(minutes=5))
                if j is None or j < 2:
                    reason = "missing_m5_coverage"
                    break
                confirmation = radar.confirmation_reason(m5[j-2:j+1], p["side"], end, start)
                if confirmation == "m5_breakout_unconfirmed":
                    continue
                reason = confirmation or path_reason(p, m5[j-n+1:j+1], end) or f"breakout_bar_{n}"
                break
            counts[reason] += 1
            events.append(identify(p, reason, "historical_review"))
    return {"state": "candles_only", "counts": dict(counts), "recent": events[-24:],
            "real_orders": False, "automatic_promotion": False,
            "note": "First M5 breakout after each M15 setup. No assumed quotes, fills or profit."}
