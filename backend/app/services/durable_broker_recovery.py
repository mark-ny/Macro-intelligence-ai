"""Optional persisted reconnect cooldown, server-only, no secret values.
Use a reserved version namespace in the existing scoped cohort table.
A lease must be acquired BEFORE the external mutation; failures stop writes.
"""
from datetime import timedelta
from app.database import get_supabase
from app.services import tickerall_service as feed

VERSION="tickerall-recovery-lease-v1"
DAY="1970-01-01"

def scoped(q,dataset,symbol):
    return q.eq("dataset",dataset).eq("symbol",symbol).eq("version",VERSION).eq("observation_date",DAY)

def identity():
    symbols=feed.symbols()
    if not feed.configured() or not symbols:raise feed.FeedError("RecoveryPersistenceConfiguration")
    # Stable dataset scope; gold symbol is configured, not an account secret.
    return feed.dataset(),symbols[0]

def claim(now):
    dataset,symbol=identity()
    table=get_supabase().table("broker_learning_cohorts")
    rows=scoped(table.select("frozen_at,historical"),dataset,symbol).limit(1).execute().data
    token=now.isoformat()
    values={"frozen_at":token,"historical":{"state":"reconnecting","until":(now+timedelta(minutes=5)).isoformat()},"artifact":{"kind":"recovery_lease"}}
    if rows:
        row=rows[0];until=feed.parse(row["historical"]["until"])
        if until>now:return {"claimed":False,"retry":min(3600,max(1,int((until-now).total_seconds()))),"state":row["historical"].get("state","retry_wait")}
        saved=scoped(table.update(values),dataset,symbol).eq("frozen_at",row["frozen_at"]).execute().data
    else:
        saved=table.upsert({"dataset":dataset,"symbol":symbol,"version":VERSION,"observation_date":DAY,**values},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute().data
    return {"claimed":True,"token":token} if saved else {"claimed":False,"retry":60,"state":"retry_wait"}

def finish(token,state,seconds,now):
    dataset,symbol=identity()
    allowed={"connected","retry_wait","operator_action_required","reconnecting"}
    state=state if state in allowed else "retry_wait"
    values={"historical":{"state":state,"until":(now+timedelta(seconds=max(0,min(3600,int(seconds))))).isoformat()}}
    saved=scoped(get_supabase().table("broker_learning_cohorts").update(values),dataset,symbol).eq("frozen_at",token).execute().data
    if not saved:raise feed.FeedError("RecoveryLeaseLost")
