"""Account-pinned MT5 demo execution. Never copy historical or paper fills."""
import asyncio
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5

import httpx

from app.database import get_supabase
from app.services import (broker_session_calendar as calendar, gold_broker_paper as paper,
                          gold_practice_diagnostics as diagnostics, gold_practice_lane as practice,
                          tickerall_service as feed, tickerall_stream as stream)

VERSION = "gold-fbs-demo-v1"
SYMBOL = "XAUUSD"
MAX_DEMO_LOTS = Decimal("0.10")
STATUS = {}
LOCK = asyncio.Lock()


class Blocked(Exception):
    """Only internal, fixed reason codes."""


def selected():
    return bool(getattr(feed.get_settings(), "tickerall_demo_dataset", ""))


def check_pin():
    if (not selected() or not feed.configured() or feed.dataset() != feed.get_settings().tickerall_demo_dataset
            or paper.learning.symbol() != SYMBOL):
        raise Blocked("demo_account_mismatch")


def scope():
    check_pin()
    return {"symbol": SYMBOL, "dataset": sha256((feed.dataset()+"|"+VERSION).encode()).hexdigest()}


def load():
    # Separate ledger and independent pause control. A revision claim commits
    # before any order can leave the server, including during rolling deploys.
    return practice.load(get_supabase(), scope(), create=True, initial=dict)


def save(row, state, event=None, paused=None):
    event_id, kind, payload = event or (None, None, None)
    key = scope()
    result = get_supabase().rpc("commit_broker_paper", {
        "p_dataset": key["dataset"], "p_symbol": key["symbol"], "p_revision": row["revision"],
        "p_state": state, "p_paused": row["paused"] if paused is None else paused,
        "p_event_id": event_id, "p_kind": kind, "p_payload": payload
    }).execute()
    if result.data is not True:
        raise Blocked("state_changed")


def check_demo(record):
    check_pin()
    if (record.get("id") != feed.get_settings().tickerall_account_id or record.get("isDemo") is not True
            or record.get("broker") != "mt5" or not str(record.get("server")).upper().startswith("FBS")):
        raise Blocked("verified_fbs_demo_required")


async def account():
    roster = await feed.roster_account()
    check_demo(roster)
    if roster.get("hot") is not True:
        raise Blocked("session_offline")
    raw = await feed.get("/v1/accounts/"+feed.get_settings().tickerall_account_id)
    check_demo(raw)
    a = raw.get("account") or {}
    if (raw.get("server") != roster["server"] or raw.get("status") != "online"
            or a.get("accountType") != "demo" or not isinstance(raw.get("positions"), list)):
        raise Blocked("online_demo_required")
    if a.get("currency") != "USD" or a.get("isCent") is not False:
        raise Blocked("usd_demo_required")
    return roster, raw


def tradable(roster, raw):
    if roster.get("readOnly") is not False or raw.get("readOnly") is True:
        raise Blocked("investor_login" if roster.get("readOnly") is True or raw.get("readOnly") is True
                      else "trading_permission_unknown")
    if (raw["positions"] or raw.get("orders") != [] or raw.get("ordersCount") != 0
            or raw.get("ordersTruncated") is not False):
        raise Blocked("account_in_use")
    a = raw["account"]
    if min(feed.finite(a[x]) for x in ("equity","balance","freeMargin")) <= 0:
        raise Blocked("no_free_margin")


def number(v):
    if not isinstance(v, (float,int)) or isinstance(v, bool) or feed.finite(v) <= 0:
        raise Blocked("invalid_spec")
    return Decimal(str(v))


def contract(spec):
    if (spec.get("name") != SYMBOL or spec.get("specSource") != "broker"
            or spec.get("profitCurrency") != "USD" or (spec.get("tickValueCurrency") or {}).get("code") != "USD"):
        raise Blocked("broker_specs_required")
    # MT5 volumes use up to eight decimals. Strip wire float noise before
    # checking the increment. Never round up past the configured lot cap.
    unit = Decimal("0.00000001")
    volume = number(spec["volumeMin"]).quantize(unit)
    step = number(spec["volumeStep"]).quantize(unit)
    maximum = number(spec["volumeMax"]).quantize(unit)
    if min(volume,step)<=0 or volume>maximum:
        raise Blocked("invalid_volume_range")
    if volume > MAX_DEMO_LOTS:
        raise Blocked("minimum_lot_above_limit")
    if volume % step:
        raise Blocked("volume_step_mismatch")
    point, tick = number(spec["point"]), number(spec["tickSize"])
    per_price = number(spec["tickValueAccount"])/point
    if abs(per_price / number(spec["contractSize"])-1) > Decimal("0.01"):
        raise Blocked("unexpected_contract")
    if feed.finite(spec["stopLevel"]) < 0:
        raise Blocked("invalid_spec")
    return volume, per_price, point, tick


def size(spec, candidate, quote, equity, allowance):
    volume, per_price, point, tick = contract(spec)
    def price(key):
        return float((number(candidate[key])/tick).to_integral_value(rounding=ROUND_HALF_UP)*tick)
    levels = {**candidate, "stop":price("stop"), "target":price("target")}
    validate(levels, quote, feed.now())
    level = feed.finite(spec["stopLevel"])
    trigger = quote["bid" if candidate["side"] == 1 else "ask"]
    if level < 0 or min(abs(trigger-levels[k]) for k in ("stop","target")) < level*float(point):
        raise Blocked("stops_too_close")
    entry = quote["ask" if candidate["side"] == 1 else "bid"]
    units = float(volume*per_price)
    risk = units*(abs(entry-levels["stop"])+paper.FEE*(entry+levels["stop"]))
    if not 0 < risk <= min(equity*paper.RISK, allowance):
        raise Blocked("minimum_lot_exceeds_risk")
    return levels, float(volume), risk


def validate(c, quote, now):
    if (c.get("side") not in (-1, 1) or not practice.context_key(c["model"],c["side"],c.get("entry_regime"))
            or not timedelta(0) <= now-feed.parse(c["confirmed_at"]) < timedelta(minutes=20)
            or now >= feed.parse(c["expires_at"]) or not paper.quote_valid(quote,now)
            or diagnostics.quote_reason(c,quote,now)):
        raise Blocked("signal_or_quote_invalid")
    if c.get("path_basis") == "sampled_native_ask" and diagnostics.sampled_path_reason(c,now):
        raise Blocked("ask_path_invalid")
    if calendar.status(SYMBOL,now)["state"] in ("reviewed_closed","review_required"):
        raise Blocked("session_unavailable")


def live_quote():
    return stream.snapshot()["quotes"].get(SYMBOL)


def budget(state, equity, now):
    if state.get("day") != now.date().isoformat():
        state.update(day=now.date().isoformat(), start=equity, attempts=0)
    if state["attempts"] >= 3:
        raise Blocked("daily_attempt_limit")
    allowance = budget_remaining(state,equity)
    if allowance <= 0:
        raise Blocked("daily_loss_limit")
    return allowance


async def submit(intent, raw, roster, quote):
    check_demo(raw)
    check_demo(roster)
    tradable(roster,raw)
    validate(intent,quote,feed.now())
    payload = {"type":"market","symbol":SYMBOL,"volume":intent["lots"],
               "side":"BUY" if intent["side"] == 1 else "SELL",
               "stopLoss":intent["stop"],"takeProfit":intent["target"]}
    headers = {"Authorization":"Bearer "+feed.get_settings().tickerall_api_key,
               "Idempotency-Key":str(uuid5(NAMESPACE_URL, scope()["dataset"]+intent["id"]))}
    # This is the only order write. No automatic retries or redirected POSTs.
    async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
        r = await client.post(feed.BASE+feed.path("orders"), headers=headers, json=payload)
    data = r.json()
    if r.status_code in (401,403) or data.get("error") == "BROKER_READ_ONLY":
        return "permission_denied", None
    if r.status_code == 422 and data.get("outcome") != "unknown":
        return "broker_rejected", None
    ticket = str(data.get("ticket",""))
    if (r.status_code == 201 and data.get("status") == "open" and ticket.isdigit()
            and int(ticket) > 0 and all(data.get(k)==v for k,v in payload.items())):
        return "accepted", ticket
    return "confirmation_required", None


async def enter(row, candidate, state, equity, raw, roster, spec):
    now = feed.now()
    sid = paper.setup_key(candidate)
    if sid in state.get("attempted",[]):
        return "already_attempted"
    quote = live_quote()
    c, lots, risk = size(spec, candidate, quote, equity, budget(state,equity,now))
    order = {k:c[k] for k in ("side","model","stop","target","confirmed_at","expires_at","entry_regime")}
    order.update(id=sid, policy_id=VERSION, lots=lots, risk_usd=risk, requested_at=feed.iso(now),
                 execution="mt5_demo", status="confirmation_required")
    # Persist the intent before transmission. A lost acknowledgement or crash
    # leaves it locked; nobody may infer a fill or retry a missing ticket.
    state.update(active=order, attempts=state["attempts"]+1,
                 attempted=[*state.get("attempted",[]), sid][-32:])
    await asyncio.to_thread(save,row,state)
    claimed = await asyncio.to_thread(load)
    if claimed["revision"] != row["revision"]+1 or claimed["paused"] or claimed["state"]["active"] != order:
        raise Blocked("state_changed")
    try:
        fresh = live_quote()
        validate(c,fresh,feed.now())
        if abs(fresh["ask" if c["side"]==1 else "bid"]-c["entry"]) > abs(c["entry"]-c["stop"])*0.1:
            raise Blocked("price_moved")
        _, _, order["risk_usd"] = size(spec,c,fresh,equity,budget_remaining(state,equity))
        status, ticket = await submit(order,raw,roster,fresh)
    except Blocked as exc:
        state["active"] = None
        await asyncio.to_thread(save,claimed,state)
        return str(exc)
    except Exception:
        return "confirmation_required"
    if status == "confirmation_required":
        return status
    if ticket:
        order.update(ticket=ticket,status=status)
    else:
        state.update(active=None,last_rejection=status)
    await asyncio.to_thread(save,claimed,state,None,status=="permission_denied")
    return status


def budget_remaining(state,equity):
    return equity-state["start"]*(1-paper.DAILY_LOSS)


def outcome(order, trade, now):
    if (not trade or trade.get("complete") is not True or trade.get("partial")
            or trade.get("remainingVolume") or str(trade.get("ticket")) != order["ticket"]
            or trade.get("symbol") != SYMBOL or trade.get("volume") != order["lots"]
            or trade.get("side") != ("BUY" if order["side"] == 1 else "SELL")):
        return None
    opened,closed = feed.parse(trade["openTime"]),feed.parse(trade["closeTime"])
    if not (feed.parse(order["requested_at"])-timedelta(seconds=5) <= opened < closed
            and closed <= now-timedelta(seconds=60)):
        return None
    pnl = sum(feed.finite(trade[k]) for k in ("profit","swap","commission"))
    entry,exit_price = feed.finite(trade["openPrice"]),feed.finite(trade["closePrice"])
    if min(entry,exit_price) <= 0:
        return None
    reason = ("target" if order["side"]*(exit_price-order["target"])>=0 else
              "stop" if order["side"]*(exit_price-order["stop"])<=0 else "broker_close")
    return {**order,"status":"closed","entry":entry,"exit":exit_price,"reason":reason,
            "opened_at":feed.iso(opened),"closed_at":feed.iso(closed),"pnl":round(pnl,6)}


async def reconcile(row, raw):
    state = row["state"]
    order = state["active"]
    if not order.get("ticket"):
        return "confirmation_required"
    position = next((p for p in raw["positions"] if str(p.get("ticket"))==order["ticket"]),None)
    if position:
        if (position.get("symbol")!=SYMBOL or position.get("volume")!=order["lots"]
                or position.get("side") != ("BUY" if order["side"]==1 else "SELL")
                or position.get("stopLoss")!=order["stop"] or position.get("takeProfit")!=order["target"]):
            return "check_position_protection"
        if order["status"]!="open":
            order.update(status="open",entry=feed.finite(position["entryPrice"]),opened_at=position["openTime"])
            await asyncio.to_thread(save,row,state,(order["id"]+":open","opened",order))
        return "open"
    history = await feed.get(feed.path("history"),{"symbol":SYMBOL,"limit":100,"waitMs":0})
    trades = [t for t in history["trades"] if str(t.get("ticket"))==order["ticket"]]
    if len(trades)!=1:
        return "awaiting_broker_close"
    closed = outcome(order,trades[0],feed.now())
    if not closed:
        return "awaiting_broker_close"
    eid = order["id"]+":close"
    rows = await asyncio.to_thread(practice.outcome_rows,get_supabase(),scope(),feed.now())
    now = feed.now()
    learned = practice.fit_practice([{"event_id":eid,"event_at":feed.iso(now),"kind":"closed",
                                     "payload":closed},*rows],now,version=VERSION)
    state.update(active=None,feedback=learned,last_close=closed,closed=state.get("closed",0)+1)
    await asyncio.to_thread(save,row,state,(eid,"closed",closed))
    return "closed"


async def cycle(row, candidates):
    state = row["state"]
    if row["paused"] and not state.get("active"):
        return "paused"
    roster,raw = await account()
    a = raw["account"]
    equity = feed.finite(a["equity"])
    STATUS.update(equity=equity, balance=feed.finite(a["balance"]), checked_at=feed.iso(feed.now()))
    if state.get("active"):
        return await reconcile(row,raw)
    tradable(roster,raw)
    spec = (await feed.get(feed.path("symbols/XAUUSD/spec")))["spec"]
    STATUS["lot_rules"] = {k:feed.finite(spec[k]) for k in
                           ("volumeMin","volumeStep","volumeMax","contractSize") if k in spec}
    contract(spec)
    now = feed.now()
    budget(state,equity,now)
    if not candidates:
        return "waiting_for_signal"
    eligible = [c for c in candidates if feed.parse(c["expires_at"])>now]
    chosen = practice.select(eligible,state.get("feedback",{}),now)
    if not chosen:
        return "waiting_for_signal"
    return await enter(row,chosen,state,equity,raw,roster,spec)


async def tick(candidates):
    async with LOCK:
        try:
            check_pin()
            row = await asyncio.to_thread(load)
            reason = await cycle(row,candidates)
        except Blocked as exc:
            reason = str(exc)
        except feed.FeedError as exc:
            reason = {"HTTPStatus401":"key_denied","HTTPStatus403":"key_denied",
                      "HTTPStatus429":"rate_limited","VerifiedMT5DemoRequired":"verified_fbs_demo_required",
                      "ProviderRateCooldown":"rate_limited"}.get(str(exc),"provider_check_failed")
        except KeyError:
            reason = "broker_data_incomplete"
        except Exception:
            reason = "demo_check_failed"
        STATUS.update(state=reason, updated_at=feed.iso(feed.now()))
        return reason


async def loop():
    from app.services import gold_broker_runtime as runtime
    next_check = feed.now()
    while True:
        snapshot = runtime.RADAR
        candidates = snapshot.get("practice_candidates",[]) if snapshot.get("symbol")==SYMBOL else []
        if candidates or feed.now() >= next_check:
            state = await tick(candidates)
            try:
                # Keep only decision codes in diagnostics. No credentials or broker data.
                decisions = list(snapshot.get("practice_decisions",[]))
                decisions.append({**diagnostics.identify({}, "mt5_demo_"+state),
                                  "lot_rules":STATUS.get("lot_rules")})
                await asyncio.to_thread(diagnostics.persist,decisions,feed.now())
            except Exception:
                # The order ledger and pause controls are independent of reporting.
                STATUS["diagnostics"] = "unavailable"
            interval = 30 if state in ("open","accepted","awaiting_broker_close","check_position_protection") else 180
            next_check = feed.now()+timedelta(seconds=interval)
        await asyncio.sleep(10)


def report():
    if not selected():
        return {"mode":"paper"}
    result = {"mode":"mt5_demo","state":"checking",**STATUS,"max_lots":float(MAX_DEMO_LOTS)}
    try:
        row = load()
        s = row["state"]
        active = s.get("active") or {}
        result.update(paused=row["paused"],revision=row["revision"],closed=s.get("closed",0),
                      examples=s.get("feedback",{}).get("examples",0),
                      position=active.get("status"), last_pnl=(s.get("last_close") or {}).get("pnl"))
        if active and not active.get("ticket"):
            result["state"]="confirmation_required"
        elif row["paused"] and not active:
            result["state"]=s.get("last_rejection") or "paused"
    except Blocked as exc:
        result["state"] = str(exc)
    except Exception:
        result["state"] = "ledger_unavailable"
    return result


async def control(paused, revision):
    async with LOCK:
        row = await asyncio.to_thread(load)
        if row["revision"] != revision:
            raise Blocked("state_changed")
        state = row["state"]
        if not paused:
            state.pop("last_rejection",None)
        await asyncio.to_thread(save,row,state,None,paused)
        STATUS["state"] = "paused" if paused else "checking"
    if not paused:
        await tick([])
    return await asyncio.to_thread(report)
