"""Scheduled deterministic specialist research; one immutable report per asset/bar.
No language-model calls, autonomous orders, or news-derived directional votes.
"""
from datetime import datetime,timezone
from app.cache import ttl_cache,clear_cache
from app.database import get_supabase
from app.services.market_data_service import ASSET_SYMBOLS
from app.services.ict_workspace_service import get_workspace
from app.services.ai_decision_service import get_latest_decision
from app.services.model_evidence_service import get_evidence

VERSION="research-desk-v1"

def synthesize(workspace,primary,evidence):
    detail=primary.get("contributing_factors") or {}
    fresh=bool(workspace.get("as_of") and detail.get("model_version")=="price-action-first-v1" and detail.get("observation_date")==workspace["as_of"] and workspace.get("primary_bias")==primary.get("decision"))
    bias=primary.get("decision","neutral") if fresh else "neutral"
    side={"long":1,"short":-1}.get(bias,0)
    setup=workspace["setup"];structure=detail.get("structure") if fresh else None
    targets=[t for t in workspace["targets"] if side and t["side"]==("buy_side" if side==1 else "sell_side")]
    targets=sorted(targets,key=lambda t:t["distance_pct"])[:3]
    checks=setup["checks"]
    conflicts=[k.replace("_"," ") for k,v in checks.items() if not v]
    if not fresh:conflicts.append("Primary policy unavailable or date mismatch")
    eligible=bool(fresh and side and setup["eligible"] and setup["direction"]==bias and structure and targets)
    # A specialist may restrict the actionable thesis, never create/reverse it.
    thesis=bias if eligible else "neutral"
    specialists=[
        {"name":"Market Structure Analyst","role":"direction","assessment":bias,"evidence":structure},
        {"name":"Liquidity Analyst","role":"price evidence","assessment":"mapped" if targets else "no directional target","evidence":targets},
        {"name":"ICT Specialist","role":"confirmation","assessment":setup["grade"],"evidence":checks},
        {"name":"Intermarket Analyst","role":"contextual price evidence","assessment":workspace["smt"]["state"],"evidence":workspace["smt"]},
        {"name":"Quantitative Analyst","role":"validation","assessment":evidence.get("status","unavailable"),"evidence":{k:evidence.get(k) for k in ("non_overlapping","minimum_windows","candidate_mean_net_pct","baseline_mean_net_pct")}},
        {"name":"Macro Economist","role":"context only","assessment":"no directional vote","evidence":detail.get("macro_context",{})},
        {"name":"Risk Manager","role":"guard","assessment":"eligible for simulation" if eligible else "abstain","evidence":{"invalidation":structure.get("invalidation") if structure else None,"event_risk":detail.get("event_risk"),"conflicts":conflicts}},
        {"name":"Historical Learning Analyst","role":"validation","assessment":detail.get("learning",{}).get("status","unavailable"),"evidence":detail.get("learning",{})}
    ]
    return {"asset":workspace["asset"],"observation_date":workspace["as_of"],"version":VERSION,"primary_bias":bias,"bias":thesis,
            "setup_grade":setup["grade"],"setup_score":setup["score"],"setup_checks":checks,"specialists":specialists,
            "chief_strategist":{"assessment":thesis,"support":[k.replace("_"," ") for k,v in checks.items() if v],"conflicts":conflicts,
                               "targets":targets,"invalidation":structure.get("invalidation") if structure else None,
                               "scenario":"Continuation toward mapped liquidity if price remains beyond the protective swing; invalidation or missing confirmation means abstain.",
                               "model_status":evidence.get("status","unavailable")},
            "mode":"deterministic coordinated agents; scheduled research, not autonomous execution"}

async def refresh_desk():
    db=get_supabase();now=datetime.now(timezone.utc);written=0;errors={}
    for asset in ASSET_SYMBOLS:
        try:
            w=await get_workspace(asset);p=await get_latest_decision(asset) or {}
            if not w["as_of"] or (now.date()-datetime.fromisoformat(w["as_of"]).date()).days>7:raise ValueError("Missing fresh daily price")
            if (p.get("contributing_factors") or {}).get("observation_date")!=w["as_of"]:raise ValueError("Primary date mismatch")
            if db.table("research_desk_reports").select("asset").eq("asset",asset).eq("observation_date",w["as_of"]).eq("version",VERSION).limit(1).execute().data:continue
            evidence=await get_evidence(asset)
            report=synthesize(w,p,evidence)
            result=db.table("research_desk_reports").upsert({"asset":asset,"observation_date":w["as_of"],"version":VERSION,"generated_at":now.isoformat(),"report":report},on_conflict="asset,observation_date,version",ignore_duplicates=True).execute()
            written+=len(result.data or [])
        except Exception as exc:errors[asset]=type(exc).__name__
    clear_cache()
    return {"reports_written":written,"asset_errors":errors}

@ttl_cache(seconds=120)
async def get_desk(asset):
    rows=get_supabase().table("research_desk_reports").select("observation_date,generated_at,report").eq("asset",asset).eq("version",VERSION).order("observation_date",desc=True).limit(10).execute().data
    return {"latest":rows[0] if rows else None,"history":[{"date":r["observation_date"],"generated_at":r["generated_at"],"bias":r["report"]["bias"],"grade":r["report"]["setup_grade"]} for r in rows]}
