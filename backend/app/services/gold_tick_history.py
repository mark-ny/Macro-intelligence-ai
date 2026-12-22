"""Closed UTC bid bars from validated streaming samples, never native history."""
import asyncio
from collections import deque
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from math import isfinite

from app.database import get_supabase
from app.services import tickerall_service as feed

FRAMES = ("M1", "M5", "M15", "M30", "H1", "H4")
MAX_GAP = timedelta(seconds=30)


def dataset(account):
    return sha256(("tickerall:sampled-bid:v1:" + account).encode()).hexdigest()


class TickHistory:
    def __init__(self):
        self.pending = deque()
        self.writing = False
        self.dropped = 0
        self.problem = None
        self.saved = 0
        self.reset()

    def reset(self):
        self.active = {}
        self.last = None
        self.scope = None

    def add(self, account, symbol, stamp, bid, received):
        if not isfinite(bid) or bid <= 0 or not timedelta(0) <= received-stamp <= MAX_GAP:
            return
        if self.scope != (account, symbol):
            self.reset()
            self.scope = (account, symbol)
        if self.last and stamp <= self.last:
            return
        for frame in FRAMES:
            seconds = feed.FRAMES[frame]
            start = datetime.fromtimestamp(int(stamp.timestamp())//seconds*seconds, timezone.utc)
            old = self.active.get(frame)
            if old is None or old["bar_start"] != start.isoformat():
                if old and old["covered"] and old["tick_volume"] >= 2 and stamp-self.last <= MAX_GAP:
                    if len(self.pending) < 512:
                        row = {k: v for k, v in old.items() if k != "covered"}
                        self.pending.append(row)
                    else:
                        self.dropped += 1
                elif old:
                    self.dropped += 1
                self.active[frame] = dict(dataset=dataset(account), symbol=symbol, timeframe=frame,
                                          bar_start=start.isoformat(), open=bid, high=bid, low=bid,
                                          close=bid, tick_volume=1, spread=None, covered=stamp-start <= MAX_GAP)
            else:
                old.update(high=max(old["high"], bid), low=min(old["low"], bid),
                           close=bid, tick_volume=old["tick_volume"]+1,
                           covered=old["covered"] and stamp-self.last <= MAX_GAP)
        self.last = stamp

    async def flush(self):
        if self.writing or not self.pending:
            return
        self.writing = True
        rows = list(self.pending)[:100]
        try:
            await asyncio.to_thread(save, rows)
            for _ in rows:
                self.pending.popleft()
            self.saved += len(rows)
            self.problem = None
        except Exception as exc:
            self.problem = type(exc).__name__
        finally:
            self.writing = False

    def status(self):
        return {"queued": len(self.pending), "saved": self.saved, "discarded": self.dropped,
                "storage_issue": self.problem, "maximum_gap_seconds": 30}


def save(rows):
    get_supabase().table("broker_candles").upsert(
        rows, on_conflict="dataset,symbol,timeframe,bar_start", ignore_duplicates=True).execute()


def read(symbol, frame, limit=480):
    if frame not in FRAMES or not symbol:
        return []
    records = (get_supabase().table("broker_candles").select("bar_start,open,high,low,close,tick_volume")
               .eq("dataset", dataset(feed.get_settings().tickerall_account_id)).eq("symbol", symbol)
               .eq("timeframe", frame).order("bar_start", desc=True).limit(limit).execute().data or [])
    return [{"datetime": r["bar_start"], "open": r["open"], "high": r["high"], "low": r["low"],
             "close": r["close"], "samples": r["tick_volume"]} for r in reversed(records)]


history = TickHistory()


async def drain():
    while True:
        await asyncio.sleep(10)
        await history.flush()
