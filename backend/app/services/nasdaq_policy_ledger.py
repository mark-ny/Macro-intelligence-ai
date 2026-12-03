"""Long-duration prospective evidence for the exact hourly Nasdaq price-first policy.
Uses service-role-only price_learning_cohorts under a distinct version.
One immutable attempt per observation date, never relabel historical alerts.
No broker fills: conservative 15m price-zone simulation with modeled costs.
"""
from datetime import datetime,timezone,timedelta
from math import isfinite,sqrt
from app.database import get_supabase
from app.services.advanced_ict_service import utc_time,INTERVAL
from app.services import telegram_alert_service as alerts
from app.config import get_settings
import asyncio

VERSION="nasdaq-price-first-hourly-v1"
COST=.001
HORIZON=timedelta(hours=24)
GRACE=timedelta(hours=1)
LOCK=asyncio.Lock()

def outcome(signal,frozen,rows,now):
    start=utc_time(frozen)
    cursor=start.replace(minute=start.minute//15*15,second=0,microsecond=0)
    if cursor<start:cursor+=INTERVAL
    expiry=utc_time(signal["expires_at"]);deadline=start+HORIZON
    side=1 if signal["direction"]=="long" else -1
    entry=float(signal["entry_limit"]);stop=float(signal["stop"]);target=float(signal["targets"][0]["price"])
    risk=abs(entry-stop)+COST*entry
    entered=False;last_close=None
    def finish(reason,at,exit_price=None):
        net_r=(side*(exit_price-entry)-COST*entry)/risk if exit_price is not None else None
        return {"reason":reason,"ended_at":at.isoformat(),"target_win":reason=="target" and net_r is not None and net_r>0,"net_r":net_r,"unknown":reason=="coverage_unknown"}
    for row in sorted(rows,key=lambda r:utc_time(r["bar_start"])):
        t=utc_time(row["bar_start"]);end=t+INTERVAL
        if t<cursor or end>now:continue
        horizon=deadline if entered else expiry
        if end>horizon:break
        if t!=cursor:
            if now<cursor+INTERVAL+GRACE:return None
            return finish("coverage_unknown",cursor)
        try:o,h,l,c=(float(row[k]) for k in ("open","high","low","close"))
        except (KeyError,ValueError,TypeError):return finish("coverage_unknown",end)
        if not all(isfinite(x) and x>0 for x in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:return finish("coverage_unknown",end)
        cursor=end;last_close=c
        hit_stop=l<=stop if side==1 else h>=stop
        hit_target=h>=target if side==1 else l<=target
        if not entered:
            a,b=sorted((float(signal["entry"]),entry))
            in_zone=l<=b and h>=a
            if hit_stop or hit_target:
                return finish("ambiguous_or_invalidated",end)
            # Credit entry only if worst permitted entry level is observed.
            if in_zone and l<=entry<=h:entered=True
            continue
        if hit_stop:return finish("stop_or_ambiguous",end,min(o,stop) if side==1 else max(o,stop))
        if hit_target:return finish("target",end,target)
    horizon=deadline if entered else expiry
    if now<horizon+GRACE:return None
    if cursor+INTERVAL<=horizon:return finish("coverage_unknown",cursor)
    return finish("timeout" if entered else "unfilled",horizon,last_close if entered else None)

def evidence(rows,now):
    # Latest 365 days of one fixed policy; chronological, no best-cohort selection.
    data=[r for r in rows if r.get("forward") and utc_time(r["frozen_at"])>=now-timedelta(days=365)]
    data.sort(key=lambda r:r["frozen_at"])
    n=len(data);w=sum(r["forward"]["target_win"] is True for r in data);u=sum(r["forward"]["unknown"] is True for r in data)
    days=len({utc_time(r["frozen_at"]).date() for r in data})
    net=sum(r["forward"]["net_r"] or 0 for r in data)
    p=w/n if n else None;z=1.96
    lower=max(0,(p+z*z/(2*n)-z*sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)) if n else None
    recent=data[-30:]
    recent_ok=len(recent)==30 and sum(r["forward"]["target_win"] for r in recent)>=24 and sum(r["forward"]["unknown"] for r in recent)<=1 and sum(r["forward"]["net_r"] or 0 for r in recent)>0
    passed=bool(n>=100 and days>=20 and lower is not None and lower>=.8 and u/n<=.05 and net>0 and recent_ok)
    return {"policy":VERSION,"attempts":n,"target_wins":w,"unknown":u,"distinct_days":days,"target_rate":p,"wilson_lower":lower,"known_net_r":net,"recent_pass":recent_ok,"eligible":passed,"state":"threshold_met_research_only" if passed else "collecting_or_below_threshold"}

def query(fields="*"):
    return get_supabase().table("price_learning_cohorts").select(fields).eq("asset","NQ").eq("version",VERSION)

def report():
    rows=query("id,frozen_at,observation_date,forward").order("frozen_at",desc=True).limit(366).execute().data
    return {**evidence(rows,datetime.now(timezone.utc)),"pending":sum(r["forward"] is None for r in rows),"outbound_enabled":get_settings().nasdaq_validated_alerts_enabled and not get_settings().marginpad_enabled}

async def refresh():
    async with LOCK:
        now=datetime.now(timezone.utc);db=get_supabase();updated=0
        try:
            pending=query().is_("evaluated_at","null").order("frozen_at").limit(5).execute().data
            for row in pending:
                bars=db.table("intraday_prices").select("bar_start,open,high,low,close").eq("asset","NQ").gte("bar_start",row["frozen_at"]).order("bar_start").limit(120).execute().data
                result=outcome(row["artifact"]["signal"],row["frozen_at"],bars,now)
                if result is not None:
                    saved=db.table("price_learning_cohorts").update({"forward":result,"evaluated_at":now.isoformat()}).eq("id",row["id"]).eq("asset","NQ").eq("version",VERSION).is_("evaluated_at","null").execute()
                    updated+=len(saved.data)
            before=report()
            if before["pending"]:return {"state":"awaiting_prior_outcome","updated":updated,"asset_errors":{}}
            desk=(await alerts.get_desk("NQ"))["latest"];primary=await alerts.get_latest_decision("NQ")
            daily=await alerts.get_stored_bars("NQ",days_back=14)
            dates=[b["datetime"][:10] for b in daily if b["datetime"][:10]<now.date().isoformat()]
            bars=db.table("intraday_prices").select("bar_start,open,high,low,close").eq("asset","NQ").order("bar_start",desc=True).limit(96).execute().data
            now=datetime.now(timezone.utc)
            signal=alerts.opportunity("NQ",desk,primary,max(dates) if dates else None,bars,now)
            if not signal:return {"state":"no_fresh_setup","updated":updated,"asset_errors":{}}
            # One immutable daily observation; insertion before any delivery.
            saved=db.table("price_learning_cohorts").upsert({"asset":"NQ","version":VERSION,"observation_date":signal["observation_date"],"frozen_at":now.isoformat(),"artifact":{"signal":signal},"historical":{"policy":VERSION,"prospective_only":True}},on_conflict="asset,version,observation_date",ignore_duplicates=True).execute()
            if not saved.data:return {"state":"already_recorded","updated":updated,"asset_errors":{}}
            enabled,token,chat=alerts.configuration()
            if not (before["eligible"] and not get_settings().marginpad_enabled and get_settings().nasdaq_validated_alerts_enabled and enabled and alerts.valid_config(token,chat)):return {"state":"recorded_research_only","updated":updated,"asset_errors":{}}
            send_now=datetime.now(timezone.utc)
            if send_now>=utc_time(signal["expires_at"]) or send_now.replace(minute=send_now.minute//15*15,second=0,microsecond=0)!=now.replace(minute=now.minute//15*15,second=0,microsecond=0):return {"state":"recorded_expired","asset_errors":{}}
            from app.services.signal_lifecycle_service import destination_hash,register_signal
            key="setup:v1:NQ:"+signal["observation_date"]
            signal={**signal,"validation_policy":VERSION}
            status,error=await alerts.deliver(key,"NQ",{**signal,"destination_hash":destination_hash(token,chat)},alerts.message(signal)+"\nProspective price-level research gate met; not a verified fill.",token,chat)
            if status in ("sent","duplicate"):await register_signal(key,signal,token,chat)
            return {"state":status,"updated":updated,"asset_errors":{} if status in ("sent","duplicate") else {"NQ":error or "DeliveryFailed"}}
        except Exception as exc:return {"state":"failed","asset_errors":{"NQ":type(exc).__name__}}
