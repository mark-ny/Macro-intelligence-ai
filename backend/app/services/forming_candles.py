"""Process-local display-only candles from real observations, never training data."""
from datetime import datetime,timezone,timedelta
from math import isfinite

FRAMES={"M1":60,"M5":300,"M15":900,"M30":1800}
class FormingCandles:
    def __init__(self):self.bars={}
    def clear(self):self.bars.clear()
    def ingest(self,symbol,stamp,price,received):
        if stamp.tzinfo is None or received.tzinfo is None or not isfinite(price) or price<=0 or not -5<=(received-stamp).total_seconds()<=30:return False
        for frame,seconds in FRAMES.items():
            start=datetime.fromtimestamp(int(stamp.timestamp())//seconds*seconds,timezone.utc)
            key=(symbol,frame);old=self.bars.get(key)
            if old and stamp<old["last"]:continue
            if not old or old["start"]!=start:
                self.bars[key]={"start":start,"last":stamp,"open":price,"high":price,"low":price,"close":price,"samples":1}
            elif stamp>old["last"]:
                old.update(last=stamp,high=max(old["high"],price),low=min(old["low"],price),close=price,samples=old["samples"]+1)
        return True
    def snapshot(self,now,max_age=30):
        result={}
        for (symbol,frame),r in self.bars.items():
            if not r["start"]<=now<r["start"]+timedelta(seconds=FRAMES[frame]) or not -5<=(now-r["last"]).total_seconds()<=max_age:continue
            result.setdefault(symbol,{})[frame]={"datetime":r["start"].isoformat(),**{k:r[k] for k in ("open","high","low","close","samples")},"as_of":r["last"].isoformat(),"provisional":True}
        return result
