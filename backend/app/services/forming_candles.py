"""Process-local display-only candles from real observations, never training data."""
from datetime import datetime,timezone,timedelta
from math import isfinite

FRAMES={"M1":60,"M5":300,"M15":900,"M30":1800,"H1":3600}
class FormingCandles:
    def __init__(self):
        self.bars={}
        self.hourly={}
    def clear(self):
        self.bars.clear()
        self.hourly.clear()

    def observe_hour(self, symbol, frame, candles, now):
        """Seed the current hour after reconnect from validated MT5 OHLC only.

        No quote is published here. Only a fresh bid can supply the live close.
        A native H1 open takes precedence over the first lower-timeframe open.
        """
        if frame not in FRAMES:
            return
        start = now.astimezone(timezone.utc).replace(minute=0,second=0,microsecond=0)
        stamp = int(start.timestamp())
        rows = [c for c in candles if stamp <= c["timestamp"] <= now.timestamp()
                and (c["timestamp"]-stamp) % FRAMES[frame] == 0]
        if not rows:
            return
        old = self.hourly.get(symbol)
        if not old or old["start"] != start:
            old = {"start":start, "high":rows[0]["high"], "low":rows[0]["low"], "source":0}
            self.hourly[symbol] = old
        for c in rows:
            if c["timestamp"] == stamp and FRAMES[frame] >= old["source"]:
                old.update(open=float(c["open"]),source=FRAMES[frame])
            old.update(high=max(float(old["high"]),float(c["high"])),
                       low=min(float(old["low"]),float(c["low"])))
    def ingest(self,symbol,stamp,price,received):
        if stamp.tzinfo is None or received.tzinfo is None or not isfinite(price) or price<=0 or not -5<=(received-stamp).total_seconds()<=30:return False
        for frame,seconds in FRAMES.items():
            start=datetime.fromtimestamp(int(stamp.timestamp())//seconds*seconds,timezone.utc)
            key=(symbol,frame);old=self.bars.get(key)
            if old and stamp<old["last"]:continue
            if not old or old["start"]!=start:
                self.bars[key]={"start":start,"last":stamp,"open":price,"high":price,"low":price,"close":price,"samples":1}
            elif stamp>old["last"] or price!=old["close"]:
                old.update(last=stamp,high=max(old["high"],price),low=min(old["low"],price),close=price,samples=old["samples"]+1)
        return True
    def snapshot(self,now,max_age=30):
        result={}
        for (symbol,frame),r in self.bars.items():
            if not r["start"]<=now<r["start"]+timedelta(seconds=FRAMES[frame]) or not -5<=(now-r["last"]).total_seconds()<=max_age:continue
            result.setdefault(symbol,{})[frame]={"datetime":r["start"].isoformat(),**{k:r[k] for k in ("open","high","low","close","samples")},"as_of":r["last"].isoformat(),"provisional":True}
            seed = self.hourly.get(symbol)
            if frame=="H1" and seed and seed["start"]==r["start"]:
                result[symbol][frame].update(open=seed.get("open",r["open"]),
                    high=max(seed["high"],r["high"]),low=min(seed["low"],r["low"]))
        return result
