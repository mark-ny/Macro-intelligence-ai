"""Observed price-level lifecycle, not broker orders, fills or actual P&L.

Track only intervals strictly after confirmed Telegram delivery. Ambiguous
entry/exit ordering and missing intervals are not silently resolved as wins.
Persist event state before attempting delivery; reuse unique delivery claims.
"""
import asyncio
import httpx
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from hashlib import sha256
from math import isfinite
from app.database import get_supabase
from app.services.advanced_ict_service import utc_time,INTERVAL
from app.services.telegram_alert_service import configuration,valid_config,deliver

TERMINAL={"completed","invalidated","expired","coverage_unknown"}
MAX_TRACK=timedelta(hours=24)

async def read_rows(query_factory):
    """Retry only idempotent database reads after a transient transport failure.

    Never retry mutations or Telegram sends: their outcome may be unknown.
    Rebuild the query for each attempt; HTTPX discards the failed connection.
    """
    for attempt in range(2):
        try:
            return query_factory().execute().data
        except httpx.TransportError:
            if attempt:
                raise
            await asyncio.sleep(1)


def destination_hash(token,chat):
    return sha256((token+"\x00"+chat).encode()).hexdigest()

def initial_state(signal,sent_at):
    sent=utc_time(sent_at);start=sent.replace(minute=sent.minute//15*15,second=0,microsecond=0)
    if start<sent:start+=INTERVAL
    return {"signal":signal,"sent_at":sent.isoformat(),"cursor":start.isoformat(),"entry_seen":False,
            "targets_hit":0,"events":[],"stop_reference":signal["stop"],"last_observed":None}

def advance(state,rows,now):
    st=deepcopy(state);signal=st["signal"];side=1 if signal["direction"]=="long" else -1
    expiry=utc_time(signal["expires_at"]);deadline=utc_time(st["sent_at"])+MAX_TRACK
    cursor=utc_time(st["cursor"]);entry=float(signal["entry"]);limit=float(signal["entry_limit"])
    zone_low,zone_high=sorted((entry,limit));stop=float(signal["stop"])
    targets=[float(t["price"]) for t in signal["targets"]]
    status="tracking" if st["entry_seen"] else "waiting"
    def event(code,at,price=None):
        st["events"].append({"code":code,"at":at.isoformat(),"price":price})
    for row in sorted(rows,key=lambda b:utc_time(b["bar_start"])):
        t=utc_time(row["bar_start"]);end=t+INTERVAL
        if t<cursor or end>now:continue
        horizon=deadline if st["entry_seen"] else expiry
        # Do not interpret candles that straddle the time limit.
        if end>horizon:break
        if t!=cursor:
            event("coverage_gap",cursor);return "coverage_unknown",st
        try:
            o,h,l,c=[float(row[k]) for k in ("open","high","low","close")]
        except (KeyError,ValueError,TypeError):
            event("invalid_bar",t);return "coverage_unknown",st
        if not all(isfinite(v) and v>0 for v in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:
            event("invalid_bar",t);return "coverage_unknown",st
        st["cursor"]=end.isoformat();cursor=end;st["last_observed"]=end.isoformat()
        stopped=l<=stop if side==1 else h>=stop
        touched=[i for i,p in enumerate(targets) if h>=p] if side==1 else [i for i,p in enumerate(targets) if l<=p]
        if not st["entry_seen"]:
            in_zone=l<=zone_high and h>=zone_low
            if stopped or touched:
                # No ordering assumption or claim of a filled trade.
                event("entry_exit_order_unknown" if in_zone else "setup_invalidated_before_entry",end)
                return "invalidated",st
            if in_zone:
                st["entry_seen"]=True;status="tracking";event("entry_zone_touched",end,entry)
            continue
        if stopped:
            event("stop_and_target_order_unknown" if any(i>=st["targets_hit"] for i in touched) else "stop_level_reached",end,stop)
            return "invalidated",st
        # A break-even observation can only occur on a later candle than TP1.
        if st["targets_hit"] and not st.get("break_even_seen") and l<=entry<=h:
            st["break_even_seen"]=True;event("entry_reference_revisited",end,entry)
        for i in touched:
            if i>=st["targets_hit"]:
                st["targets_hit"]=i+1;event("tp"+str(i+1)+"_reached",end,targets[i])
                if i==0:event("break_even_review",end,entry)
        if st["targets_hit"]==len(targets):return "completed",st
    horizon=deadline if st["entry_seen"] else expiry
    if now>=horizon:
        # A missing full candle before expiry is not proof of no entry.
        if cursor+INTERVAL<=horizon:
            event("coverage_gap",cursor);return "coverage_unknown",st
        event("tracking_window_ended" if st["entry_seen"] else "entry_window_expired",horizon)
        return "expired",st
    return status,st

def event_message(signal,event):
    title=event["code"].replace("_"," ").upper()
    text=f"MACRO INTELLIGENCE AI\nOpportunity lifecycle update\n────────────────────\n\n{title}\n{signal['instrument']} | {signal['direction'].upper()}\n\n• Observed interval end: {event['at']}"
    if event["price"] is not None:text+=f"\nReference level: {event['price']:.2f}"
    if event["code"]=="break_even_review":text+="\nReview protective stop near entry after TP1; costs/spread may make this a loss. No order was changed."
    return text+"\nPrice-level observation only. No broker fill or realized profit is confirmed. Check your own position and current price."

async def register_signal(key,signal,token,chat):
    db=get_supabase()
    records=await read_rows(lambda: db.table("telegram_alert_deliveries").select("finished_at,status,payload").eq("alert_key",key).limit(1))
    if not records or records[0]["status"]!="sent" or not records[0]["finished_at"]:return
    d=destination_hash(token,chat)
    if records[0]["payload"].get("destination_hash")!=d:return
    original={k:v for k,v in records[0]["payload"].items() if k!="destination_hash"}
    db.table("signal_lifecycles").upsert({"signal_key":key,"asset":original["asset"],"destination_hash":d,"status":"waiting",
        "state":initial_state(original,records[0]["finished_at"])},on_conflict="signal_key",ignore_duplicates=True).execute()

async def refresh_lifecycles():
    enabled,token,chat=configuration()
    if not enabled:return {"state":"disabled","asset_errors":{}}
    if not valid_config(token,chat):return {"state":"configuration_required","asset_errors":{"telegram":"InvalidConfiguration"}}
    db=get_supabase();now=datetime.now(timezone.utc);fingerprint=destination_hash(token,chat);errors={};sent=0;updated=0
    # Recover registration if a process stopped after the original send.
    try:
        originals=await read_rows(lambda: db.table("telegram_alert_deliveries").select("alert_key,payload").eq("status","sent").like("alert_key","setup:v1:%").gte("created_at",(now-timedelta(days=2)).isoformat()).limit(20))
    except httpx.TransportError as exc:
        return {"state":"degraded","updated":0,"sent":0,"asset_errors":{"telegram_lifecycle":type(exc).__name__}}
    for r in originals:
        if r["payload"].get("destination_hash")==fingerprint:
            try:await register_signal(r["alert_key"],{k:v for k,v in r["payload"].items() if k!="destination_hash"},token,chat)
            except Exception as exc:errors[r["payload"]["asset"]]=type(exc).__name__
    try:
        rows=await read_rows(lambda: db.table("signal_lifecycles").select("*").eq("destination_hash",fingerprint).gte("created_at",(now-timedelta(days=3)).isoformat()).order("created_at").limit(40))
    except httpx.TransportError as exc:
        errors["telegram_lifecycle"]=type(exc).__name__
        return {"state":"degraded","updated":updated,"sent":sent,"asset_errors":errors}
    for r in rows:
        try:
            st=r["state"];status=r["status"]
            if status not in TERMINAL:
                bars=await read_rows(lambda: db.table("intraday_prices").select("bar_start,open,high,low,close").eq("asset",r["asset"]).gte("bar_start",st["cursor"]).order("bar_start").limit(200))
                status,new=advance(st,bars,now)
                if new!=st or status!=r["status"]:
                    saved=db.table("signal_lifecycles").update({"state":new,"status":status,"revision":r["revision"]+1,"updated_at":now.isoformat()}).eq("signal_key",r["signal_key"]).eq("revision",r["revision"]).execute()
                    if not saved.data:continue
                    st=new;updated+=1
            # Events are persisted even if delivery fails. Do not send old
            # events as though live after a prolonged outage.
            for ev in st["events"]:
                if now-utc_time(ev["at"])>timedelta(hours=6):continue
                key=r["signal_key"]+":"+ev["code"]
                result,error=await deliver(key,r["asset"],{"kind":"lifecycle","signal_key":r["signal_key"],"event":ev},event_message(st["signal"],ev),token,chat)
                if result=="sent":sent+=1
                elif result not in ("duplicate","previous_attempt"):errors[r["asset"]]=error or "DeliveryFailed"
        except Exception as exc:errors[r["asset"]]=type(exc).__name__
    return {"state":"enabled","updated":updated,"sent":sent,"asset_errors":errors}

async def get_lifecycles():
    enabled,token,chat=configuration()
    if not valid_config(token,chat):return {"configured":False,"enabled":enabled,"signals":[]}
    rows=await read_rows(lambda: get_supabase().table("signal_lifecycles").select("signal_key,asset,status,state,created_at,updated_at").eq("destination_hash",destination_hash(token,chat)).order("created_at",desc=True).limit(40))
    return {"configured":True,"enabled":enabled,"signals":rows}
