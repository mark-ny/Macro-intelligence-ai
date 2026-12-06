"""Read-only bounded learning diagnostics; no weights, credentials or orders."""
from app.services import gold_broker_learning as gold,marginpad_learning as nasdaq
from app.services import tickerall_service as feed,marginpad_service as mp

def summarize(rows,validation,identity):
    history=[]
    for row in rows[:5]:
        h=row.get("historical") or {};f=row.get("forward");audit=h.get("learning_audit",{})
        strategy=h.get("regime_strategy",{})
        memory=h.get("retention_challenger",{}).get("training",{})
        history.append({"id":row["id"],"frozen_at":row.get("frozen_at"),"trained_through":audit.get("trained_through"),
            "trained_bars":audit.get("trained_bars"),"updates":audit.get("replay_training_updates"),
            "nonzero_weights":audit.get("replay_nonzero_weights"),"training_hash":audit.get("training_hash"),
            "weights_hash":audit.get("replay_weight_hash"),"new_data":audit.get("new_training_data"),
            "weights_changed":audit.get("replay_weights_changed"),
            "retained_cells":memory.get("unvisited_prior_cells_preserved"),"regime_retention":memory.get("regime_audit",{}),
            "forward_state":(f or {}).get("status","collecting_forward"),
            "forward_steps":(f or {}).get("valid_steps"),
            "forward_mean_pct":(f or {}).get("candidate_mean_pct"),
            "forward_losses":(f or {}).get("loss_reasons",{}),
            "regime_strategy":{"state":strategy.get("state","not_yet_trained"),"rules":strategy.get("rules",{}),
                "forward":(f or {}).get("regime_strategy",{}).get("regimes",{})}})
    n=validation.get("outcomes",validation.get("attempts",0))
    return {"identity":identity,"state":"collecting_history" if not history else "learning_records_available",
            "history":history,"validation":{"state":validation.get("state","unavailable"),
            "policy":validation.get("policy_id",validation.get("policy")),"outcomes":n,
            "minimum_outcomes":100,"days":validation.get("distinct_days",0),"minimum_days":20,
            "target_rate":validation.get("observed_win_rate",validation.get("target_rate")),
            "wilson_lower":validation.get("wilson_lower"),"unknown":validation.get("unknown",0),
            "global_gate":bool(validation.get("alert_eligible",validation.get("eligible",False))),
            "regimes":validation.get("regimes",{}),"loss_reasons":validation.get("loss_reasons",(validation.get("monitor") or {}).get("recent_loss_reasons",{})),
            "calibration_samples":(validation.get("calibration") or {}).get("samples",0),
            "brier":(validation.get("calibration") or {}).get("brier"),"contextual_calibration":validation.get("contextual_calibration")},
            "automatic_promotion":False,"methodology":"Persisted cohort audit, not proof of profitability. Global and regime gates are separate. No pooling across instruments."}

def report(provider):
    from app.services import gold_broker_paper as paper,gold_signal_validation as gv,marginpad_validation as nv
    if provider=="tickerall":
        identity="TickerAll MT5 demo Gold"
        if not feed.configured() or not gold.symbol():return summarize([],{},identity)
        row=paper.load_state(False)
        val=gv.evidence((row or {}).get("state",{}).get("validation"),feed.now())
        rows=gold.cohorts("id,frozen_at,historical,forward").limit(5).execute().data
        return summarize(rows,val,identity)
    if provider=="marginpad":
        identity="MarginPad NAS100 index (not CME NQ/MNQ)"
        if not mp.enabled():return summarize([],{},identity)
        rows=nasdaq.cohorts("id,frozen_at,historical,forward").limit(5).execute().data
        result=summarize(rows,nv.report(),identity)
        from app.services import nasdaq_policy_governance as governance
        control=(governance.control() or {}).get("artifact",{})
        result["governance"]={"enabled":governance.enabled(),"active":result["validation"]["policy"],"previous":control.get("previous"),"last_decision":control.get("reason"),"retired_count":len(control.get("retired",[]))}
        return result
    raise ValueError("Unknown provider")
