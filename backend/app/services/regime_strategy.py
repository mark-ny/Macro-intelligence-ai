"""Bounded regime-specialized strategy refinement; research only.

The two volatility regimes use causal completed-frame states. Development
folds select rules; holdout and later forward windows never reselect them.
No trained challenger is automatically promoted into an alert policy.
"""
from app.services.continuous_learning_service import digest

VERSION="native-regime-strategy-v1"
REGIMES=("aligned_normal","aligned_volatile")

def regime(state,gate):
    if state is None or not gate:return None
    return REGIMES[int(bool(state[-1]))]

def groups(events,data):
    _,_,states,gates=data
    out={name:{} for name in REGIMES}
    for i,items in events.items():
        name=regime(states[i],gates[i])
        if name:out[name][i]=items
    return out

def fit(bars,events,data,split):
    from app.services import gold_broker_learning as engine
    by_regime=groups(events,data)
    selected={};development={};holdout={}
    for name,subset in by_regime.items():
        result=engine.evolve_rules(bars,subset,split)
        rule=result["selected"]
        development[name]={"state":result["state"],"leaders":result["leaders"]}
        if rule:
            selected[name]=rule
            holdout[name]=engine.simulate(bars,subset,rule,split,len(bars))
    artifact={"version":VERSION,"rules":selected,"development_end":split}
    artifact["rule_hash"]=digest(artifact)
    return artifact,{"state":"frozen_for_forward" if selected else "no_stable_regime_rule","rules":selected,"rule_hash":artifact["rule_hash"],"development":development,"holdout":holdout,"automatic_promotion":False}

def forward(artifact,bars,events,data,incumbent,start,end):
    from app.services import gold_broker_learning as engine
    raw={k:v for k,v in artifact.items() if k!="rule_hash"}
    if artifact.get("version")!=VERSION or digest(raw)!=artifact.get("rule_hash"):raise ValueError("Invalid regime strategy artifact")
    if set(artifact["rules"])-set(REGIMES):raise ValueError("Invalid regime")
    report={}
    for name,subset in groups(events,data).items():
        rule=artifact["rules"].get(name)
        if not rule:
            report[name]={"state":"no_frozen_rule"};continue
        if rule not in engine.GRID:raise ValueError("Invalid frozen rule")
        candidate=engine.simulate(bars,subset,rule,start,end)
        baseline=engine.simulate(bars,subset,incumbent,start,end) if incumbent else None
        passed=bool(baseline and candidate["trades"]>=10 and baseline["trades"]>=10 and not candidate["unresolved"] and not baseline["unresolved"] and candidate["net_sum_pct"]>max(0,baseline["net_sum_pct"]))
        report[name]={"state":"review_only" if passed else "no_demonstrated_improvement","rule":rule,"candidate":candidate,"incumbent":baseline}
    return {"state":"forward_evaluated","regimes":report,"rule_hash":artifact["rule_hash"],"automatic_promotion":False}
