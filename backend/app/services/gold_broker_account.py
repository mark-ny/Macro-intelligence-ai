"""Read-only broker demo account details; never send broker mutations."""
from app.services import tickerall_service as feed,gold_broker_learning as learning
def number(v):
    if v is None:return None
    return feed.finite(v)
async def summary():
    await feed.account()
    s=feed.get_settings();raw=await feed.get("/v1/accounts/"+s.tickerall_account_id)
    if raw.get("id")!=s.tickerall_account_id or raw.get("isDemo") is not True or raw.get("broker")!="mt5" or raw.get("status")!="online":raise feed.FeedError("VerifiedOnlineDemoRequired")
    a=raw.get("account") or {};symbol=learning.symbol()
    history=await feed.get(feed.path("history"),{"symbol":symbol,"limit":100,"waitMs":0})
    rows=[]
    for item in history.get("trades",[])[:100]:
        if item.get("symbol")!=symbol:continue
        complete=item.get("complete") is True
        rows.append({"side":item.get("side") if item.get("side") in ("BUY","SELL") else None,
            "open_price":number(item.get("openPrice")),"close_price":number(item.get("closePrice")),"lots":number(item.get("volume")),
            "open_time":item.get("openTime"),"close_time":item.get("closeTime"),"complete":complete,"profit":number(item.get("profit")) if complete else None})
    return {"symbol":symbol,"account":{**{k:number(a.get(k)) for k in ("balance","equity","margin","freeMargin","leverage")},"currency":str(a.get("currency",""))[:8]},
      "gold_positions":[{k:number(p.get(k)) for k in ("volume","entryPrice","currentPrice","profit","stopLoss","takeProfit")} | {"side":p.get("side")} for p in raw.get("positions",[])[:100] if p.get("symbol")==symbol],
      "recent_gold_trades":rows,"checked_at":feed.now().isoformat(),"methodology":"Broker-reported demo results only. History is a recent session window; commission and swap are not reliably carried. Not linked to AI simulations."}
