"""Independent prospective daily-bar paper portfolios.

Entry uses the first completed daily bar strictly after the report date,
at its open, with adverse slippage. Stop-first if both boundaries hit.
Partial profit and break-even activation apply to the NEXT candle.
Persist each processed date and fill; do not reconstruct past fills.
"""
from datetime import datetime,timezone
from copy import deepcopy
import numpy as np
from app.cache import ttl_cache,clear_cache
from app.database import get_supabase
from app.services.market_data_service import ASSET_SYMBOLS,get_stored_bars
from app.services.ict_workspace_service import clean_bars
from app.services.research_desk_service import get_desk

STRATEGIES=("structure_target_v1","scaled_exit_v1","displacement_v1")
STARTING_CASH=10000.0
RISK_FRACTION=.005
MAX_ALLOCATION=.10
SLIP=.0005
FEE=.0005
HORIZON=10

def rows_for(db,strategy):
    rows=[];offset=0
    query=db.table("strategy_lab_positions").select("*").eq("strategy",strategy).order("generated_at").order("id")
    while True:
        batch=query.range(offset,offset+499).execute().data;rows.extend(batch)
        if len(batch)<500:break
        offset+=500
    return rows

def eligible_report(report,strategy):
    chief=report["chief_strategist"];bias=report["bias"]
    if bias not in ("long","short") or not chief["targets"] or chief["invalidation"] is None:return False
    if strategy=="displacement_v1" and not report["setup_checks"].get("displacement"):return False
    return True

def fill(position,bars,now,equity,reserved):
    """Return only state transitions supported by newly completed bars."""
    state=deepcopy(position.get("state") or {});side=1 if position["direction"]=="long" else -1
    stop=float(position["stop"]);target=float(position["target"]);status=position["status"]
    if status not in ("pending","open"):return None
    if status=="pending":
        candidates=[b for b in bars if b["datetime"]>position["generated_at"][:10]]
        if not candidates:return None
        b=candidates[0];entry=float(b["open"])*(1+side*SLIP)
        distance=side*(entry-stop)
        # Never enter beyond target/invalidation; cap exposure without leverage.
        available=max(0,equity-reserved)
        if distance<=0 or side*(target-entry)<=0 or available<=0:
            return {"status":"cancelled","state":{"reason":"invalid_open_or_cash","last_date":b["datetime"]},"net_pnl_usd":0,"closed_at":now.isoformat()}
        qty=min(equity*RISK_FRACTION/(distance+entry*(2*FEE+SLIP)),equity*MAX_ALLOCATION/entry,available/(entry*(1+FEE)))
        if qty<=0:return {"status":"cancelled","state":{"reason":"no_risk_capacity","last_date":b["datetime"]},"net_pnl_usd":0,"closed_at":now.isoformat()}
        state={"entry_date":b["datetime"],"entry_price":entry,"quantity":qty,"remaining":qty,"notional":qty*entry,
               "net":-qty*entry*FEE,"active_stop":stop,"risk_usd":qty*distance,"partial_done":False,"sessions":0,"fills":[],"last_date":None}
        status="open"
    else:
        candidates=[b for b in bars if b["datetime"]>state["last_date"]]
        if not candidates:return None
    def exit_fill(raw,quantity,reason,date):
        price=float(raw)*(1-side*SLIP)
        state["net"]+=side*(price-state["entry_price"])*quantity-price*quantity*FEE
        state["remaining"]=max(0,state["remaining"]-quantity)
        state["fills"].append({"date":date,"price":price,"quantity":quantity,"reason":reason})
    def close(reason):
        state["reason"]=reason
        return {"status":"closed","state":state,"net_pnl_usd":round(state["net"],2),"closed_at":now.isoformat()}
    for b in candidates:
        d=b["datetime"];state["last_date"]=d;state["sessions"]+=1
        op,hi,lo,cl=(float(b[k]) for k in ("open","high","low","close"))
        active=float(state["active_stop"]);remaining=float(state["remaining"])
        stop_hit=lo<=active if side==1 else hi>=active
        target_hit=hi>=target if side==1 else lo<=target
        if stop_hit:
            raw=min(op,active) if side==1 else max(op,active)
            exit_fill(raw,remaining,"stop_first" if target_hit else "stop",d)
            return close("stop_first" if target_hit else "stop")
        if target_hit:
            # A scaled strategy always takes its first half at the halfway
            # level, including when the final target is reached on that bar.
            if position["strategy"]=="scaled_exit_v1" and not state["partial_done"]:
                exit_fill((state["entry_price"]+target)/2,remaining*.5,"partial_target",d)
                state["partial_done"]=True
            exit_fill(target,state["remaining"],"target",d);return close("target")
        if position["strategy"]=="scaled_exit_v1" and not state["partial_done"]:
            half=(state["entry_price"]+target)/2
            hit=hi>=half if side==1 else lo<=half
            if hit:
                exit_fill(half,remaining*.5,"partial_target",d)
                state["partial_done"]=True
                state["active_stop"]=state["entry_price"]
        if state["sessions"]>=HORIZON:
            exit_fill(cl,state["remaining"],"time_exit",d);return close("time_exit")
    return {"status":"open","state":state}

def metrics(rows):
    closed=sorted((r for r in rows if r["status"]=="closed"),key=lambda r:((r.get("state") or {}).get("last_date",""),r["id"]))
    pnl=np.asarray([float(r["net_pnl_usd"]) for r in closed],dtype=float)
    equity=STARTING_CASH+float(pnl.sum());curve=np.r_[STARTING_CASH,STARTING_CASH+np.cumsum(pnl)]
    peaks=np.maximum.accumulate(curve);dd=float(np.max((peaks-curve)/np.maximum(peaks,1e-9))*100)
    wins=float(pnl[pnl>0].sum());losses=float(-pnl[pnl<0].sum())
    returns=[];capital=STARTING_CASH
    for x in pnl:
        returns.append(float(x)/max(capital,1e-9));capital+=x
    v=np.array(returns)
    downside=float(np.sqrt(np.mean(np.minimum(v,0)**2))) if len(v) else 0
    sharpe=float(v.mean()/v.std(ddof=1)) if len(v)>=10 and v.std(ddof=1)>0 else None
    sortino=float(v.mean()/downside) if len(v)>=10 and downside>0 else None
    stress=None
    if len(pnl)>=20:
        # Bounded fixed-seed resampling of observed closed-position P&L,
        # not independent daily returns or a forward probability.
        rng=np.random.default_rng(42);sample=rng.choice(pnl,size=(500,min(50,len(pnl))),replace=True)
        terminal=equity+sample.sum(axis=1)
        stress={"paths":500,"positions_per_path":int(sample.shape[1]),"p05_terminal":round(float(np.percentile(terminal,5)),2),"median_terminal":round(float(np.median(terminal)),2),
                "adverse_cost_terminal":round(equity+float(pnl.mean()*sample.shape[1])-sample.shape[1]*2,2)}
    mistakes={}
    for r in closed:
        if float(r["net_pnl_usd"])>=0:continue
        reason=(r.get("state") or {}).get("reason","unknown");mistakes[reason]=mistakes.get(reason,0)+1
    return {"starting_cash":STARTING_CASH,"realized_equity":round(equity,2),"closed":len(closed),"wins":int((pnl>0).sum()),"losses":int((pnl<0).sum()),
            "profit_factor":round(wins/losses,3) if losses>0 else None,"realized_drawdown_pct":round(dd,3),"trade_sharpe_unannualized":round(sharpe,4) if sharpe is not None else None,
            "trade_sortino_unannualized":round(sortino,4) if sortino is not None else None,"bootstrap":stress,"loss_reasons":mistakes,
            "open":sum(r["status"]=="open" for r in rows),"pending":sum(r["status"]=="pending" for r in rows),
            "cancelled":sum(r["status"]=="cancelled" for r in rows),"reserved_notional":round(sum(float(r.get("state",{}).get("notional",0)) for r in rows if r["status"]=="open"),2)}

def capital_before(rows,date):
    # A catch-up refresh cannot size an old entry with a later exit.
    realized=sum(float(r["net_pnl_usd"]) for r in rows if r["status"]=="closed" and (r.get("state") or {}).get("last_date","9999")<date)
    reserved=0.0
    for r in rows:
        st=r.get("state") or {}
        if st.get("entry_date") and st["entry_date"]<=date and (r["status"]=="open" or (r["status"]=="closed" and st.get("last_date","")>=date)):
            reserved+=float(st.get("notional",0))
    return STARTING_CASH+realized,reserved

async def refresh_strategies():
    now=datetime.now(timezone.utc);db=get_supabase();errors={};written=updated=0
    for strategy in STRATEGIES:
        try:
            rows=rows_for(db,strategy)
            by_asset={asset:clean_bars(await get_stored_bars(asset,days_back=180),now) for asset in ASSET_SYMBOLS}
            active_by_asset={r["asset"]:r for r in rows if r["status"] in ("pending","open")}
            # Process all assets in date order. Closed trades from a later
            # date never contribute capital to an earlier pending entry.
            timeline=[]
            for asset,active in active_by_asset.items():
                bars=by_asset[asset]
                anchor=active.get("state",{}).get("last_date") or active["generated_at"][:10]
                if not bars or bars[0]["datetime"]>anchor:continue
                timeline.extend((b["datetime"],asset,b) for b in bars if b["datetime"]>anchor)
            for date,asset,bar in sorted(timeline,key=lambda item:(item[0],item[1])):
                active=active_by_asset[asset]
                if active["status"] not in ("pending","open"):continue
                equity,reserved=capital_before(rows,date)
                change=fill(active,[bar],now,equity,reserved)
                if change:
                    saved=db.table("strategy_lab_positions").update({**change,"revision":active["revision"]+1}).eq("id",active["id"]).eq("revision",active["revision"]).execute()
                    if not saved.data:raise RuntimeError("Concurrent state change")
                    active.update(saved.data[0]);updated+=1
            for asset in ASSET_SYMBOLS:
                bars=by_asset[asset]
                if any(r["asset"]==asset and r["status"] in ("pending","open") for r in rows):continue
                desk=(await get_desk(asset))["latest"]
                if not desk or desk["generated_at"][:10]!=now.date().isoformat() or not bars or desk["observation_date"]!=bars[-1]["datetime"]:continue
                report=desk["report"]
                if not eligible_report(report,strategy):continue
                if any(r["asset"]==asset and r["observation_date"]==desk["observation_date"] for r in rows):continue
                chief=report["chief_strategist"];target=chief["targets"][0]["level"]
                row={"strategy":strategy,"asset":asset,"observation_date":desk["observation_date"],"generated_at":desk["generated_at"],"direction":report["bias"],
                     "stop":chief["invalidation"],"target":target,"thesis":{"grade":report["setup_grade"],"support":chief["support"],"conflicts":chief["conflicts"],"desk_version":report["version"]}}
                result=db.table("strategy_lab_positions").upsert(row,on_conflict="strategy,asset,observation_date",ignore_duplicates=True).execute()
                written+=len(result.data or [])
        except Exception as exc:errors[strategy]=type(exc).__name__
    clear_cache();return {"positions_created":written,"positions_updated":updated,"strategy_errors":errors}

@ttl_cache(seconds=120)
async def get_strategies():
    db=get_supabase();portfolios=[]
    for strategy in STRATEGIES:
        rows=rows_for(db,strategy)
        portfolios.append({"strategy":strategy,"metrics":metrics(rows),"journal":list(reversed(rows))[:25]})
    return {"portfolios":portfolios,"methodology":"Independent $10,000 simulated accounts, 0.5% planned risk, 10% allocation cap, next completed daily open, adverse 5 bps slippage and 5 bps fee per fill. Stop-first ambiguous candles, gap losses may exceed planned risk. Scaled exits use half target and next-bar break-even stop. Ten-session maximum hold. Realized-only drawdown; nonannualized per-trade ratios and descriptive bootstrap, not live performance."}
