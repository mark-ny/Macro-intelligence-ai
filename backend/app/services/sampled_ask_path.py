"""Bounded native quote observations for short simulations only.

One second extrema are samples. They never populate broker candle spreads,
replace missing M5 bars, or qualify a primary signal.
"""
from collections import deque
from datetime import timedelta
from threading import Lock

MAX_GAP = timedelta(seconds=10)


class AskHistory:
    def __init__(self):
        self.lock = Lock()
        self.rows = {}

    def clear(self):
        with self.lock:
            self.rows.clear()

    def add(self, symbol, timestamp, bid, ask):
        with self.lock:
            if symbol not in self.rows:
                self.rows[symbol] = deque(maxlen=1500)
            rows = self.rows[symbol]
            second = timestamp.replace(microsecond=0)
            if rows and rows[-1][0] == second:
                _, first, _, low, high, spread = rows.pop()
                row = (second, first, timestamp, min(low, ask), max(high, ask), max(spread, ask-bid))
            else:
                row = (second, timestamp, timestamp, ask, ask, ask-bid)
            rows.append(row)

    def sample(self, symbol, start, now):
        with self.lock:
            rows = list(self.rows.get(symbol, ()))
        if not rows or rows[-1][2] > now or now - rows[-1][2] > MAX_GAP:
            return None
        # Require observations spanning both sides of the setup boundary.
        prior = next((r for r in reversed(rows) if r[2] <= start), None)
        if not prior or start - prior[2] > MAX_GAP:
            return None
        path = [r for r in rows if r[0] >= start]
        if not path or path[0][1] - prior[2] > MAX_GAP:
            return None
        if any(b[1] - a[2] > MAX_GAP for a, b in zip(path, path[1:])):
            return None
        return {"low": min(r[3] for r in path), "high": max(r[4] for r in path),
                "max_spread": max(r[5] for r in path), "last": rows[-1][2]}
