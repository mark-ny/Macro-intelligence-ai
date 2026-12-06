"""Optional autonomous selection between independently qualified policies.

No live orders. Existing per-policy attempt ledgers remain immutable.
The control row is scoped to exact MarginPad dataset/symbol and is updated
with compare-and-set. Never copy outcomes or promote on historical metrics.
"""
from app.services import marginpad_service as mp,marginpad_learning as learning
from app.services.continuous_learning_service import digest
from app.database import get_supabase
from app.config import get_settings
import numpy as np
from app.services.intraday_learning_service import SHAPE

VERSION="marginpad-policy-control-v1"
DAY="1970-01-01"

def enabled():return bool(getattr(get_settings(),"marginpad_autonomous_policy_enabled",False))

def query(q):return q.eq("dataset",mp.dataset()).eq("symbol",mp.symbol()).eq("version",VERSION).eq("observation_date",DAY)

def control():
    rows=query(get_supabase().table("broker_learning_cohorts").select("frozen_at,artifact")).limit(1).execute().data
    return rows[0] if rows else None

def valid_model(version):
    from app.services import marginpad_validation as v
    if not isinstance(version,str) or not version.startswith(v.PREFIX):return False
    rows=learning.cohorts("id,artifact,historical,forward").eq("id",version[len(v.PREFIX):]).limit(1).execute().data
    if not rows:return False
    row=rows[0];a=row["artifact"];raw=a.get("q")
    try:
        q=np.asarray(raw,dtype=float)
        return bool((row.get("forward") or {}).get("status")=="review_required" and a.get("rule") and q.shape==SHAPE and np.isfinite(q).all() and (row.get("historical") or {}).get("learning_audit",{}).get("incumbent_weight_hash")==digest(raw))
    except (TypeError,ValueError):return False

def shadow(active,retired):
    from app.services import marginpad_validation as v
    prior=v.attempts("version").order("frozen_at").limit(366).execute().data
    for item in prior:
        version=item["version"]
        if version!=active and version not in retired and valid_model(version):return version
    rows=learning.cohorts("id").limit(8).execute().data
    for row in rows:
        version=v.PREFIX+str(row["id"])
        if version!=active and version not in retired and valid_model(version):return version
    return None

def qualified(report):
    # Existing overall and recent gates must pass, PLUS both named contexts.
    regimes=report.get("regimes") or {}
    return bool(report.get("eligible") is True and report.get("pending")==0 and all(regimes.get(k,{}).get("eligible") is True for k in ("aligned_normal","aligned_volatile")))

def choose(active,challenger,previous,current_report,challenger_report,previous_report):
    if current_report.get("pending")!=0:return None
    # No churn on immature active policies. Mature failures remain blocked by
    # the existing alert gate until an independently qualified alternative.
    mature=current_report.get("attempts",0)>=100 and current_report.get("distinct_days",0)>=20
    if not mature or current_report.get("eligible") is True:return None
    if previous and previous!=active and qualified(previous_report or {}):return (previous,"rollback")
    if challenger and challenger!=active and qualified(challenger_report or {}):return (challenger,"promote_after_deterioration")
    return None

def commit(row,active,new,reason,now):
    if not valid_model(new):return False
    artifact=(row or {}).get("artifact",{})
    retired=[v for v in artifact.get("retired",[]) if v!=new and v!=active][-31:]+[active]
    values={"frozen_at":now.isoformat(),"artifact":{"active":new,"previous":active,"retired":retired,"reason":reason},"historical":{"research_only":True,"decision_at":now.isoformat()}}
    table=get_supabase().table("broker_learning_cohorts")
    if row:
        if artifact.get("active")!=active:return False
        saved=query(table.update(values)).eq("frozen_at",row["frozen_at"]).execute().data
    else:
        saved=table.upsert({"dataset":mp.dataset(),"symbol":mp.symbol(),"version":VERSION,"observation_date":DAY,**values},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute().data
    return bool(saved)
