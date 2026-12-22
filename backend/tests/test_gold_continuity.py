import asyncio
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace

from app.services import gold_continuity as gc, gold_tick_history as ticks

T = datetime(2026, 12, 21, tzinfo=timezone.utc)


def bars(count=240):
    return [{"datetime": (T+i*gc.STEP).isoformat(), "open": 100.+i, "high": 102.+i,
             "low": 99.+i, "close": 101.+i} for i in range(count)]


def add(h, second, bid=100.):
    stamp = T+timedelta(seconds=second)
    h.add("demo", "GOLD", stamp, bid, stamp)


class TestGoldContinuity(TestCase):
    def test_closed_samples_only_and_utc_alignment(self):
        h = ticks.TickHistory()
        for i in range(0, 300, 10):
            add(h, i, 100. + i)
        self.assertFalse(any(r["timeframe"] == "M5" for r in h.pending))
        add(h, 300, 90.)
        row, = [r for r in h.pending if r["timeframe"] == "M5"]
        self.assertEqual((row["open"], row["high"], row["low"], row["close"]), (100.,390.,100.,390.))
        self.assertEqual(row["tick_volume"], 30)
        self.assertEqual(row["bar_start"], T.isoformat())
        self.assertNotEqual(row["dataset"], ticks.dataset("other"))
        self.assertIsNone(row["spread"])

    def test_gap_duplicate_disconnect_and_partial_start(self):
        for times in ([0, 10, 50, 60], [40, 50, 60], [0, 90, 120]):
            h = ticks.TickHistory()
            for t in times:
                add(h, t)
            self.assertFalse(h.pending)
        h = ticks.TickHistory()
        add(h, 0)
        add(h, 20)
        h.reset()
        add(h, 40)
        add(h, 60)
        self.assertFalse(h.pending)
        for t in (75, 90, 105):
            add(h, t)
        add(h, 105, 777.)
        add(h, 85, 888.)
        add(h, 120)
        self.assertEqual(h.pending[0]["high"], 100.)

    def test_failed_writes_retry_without_losing_completed_bars(self):
        h = ticks.TickHistory()
        for i in range(0, 61, 10):
            add(h, i)
        with patch.object(ticks, "save", side_effect=[RuntimeError("private"), None]):
            asyncio.run(h.flush())
            self.assertEqual(h.problem, "RuntimeError")
            self.assertEqual(len(h.pending), 1)
            asyncio.run(h.flush())
            self.assertFalse(h.pending)
            self.assertEqual(h.saved, 1)

    def test_holdout_never_trains_weights_or_repeats(self):
        sample = bars()
        changed = sample[:-48]+[{**row, "close": row["low"]} for row in sample[-48:]]
        a = b = None
        for i in range(gc.ROUNDS):
            a, result = gc.step(sample, a)
            b, _ = gc.step(changed, b)
            self.assertEqual(a["weight_hash"], b["weight_hash"])
            self.assertEqual("holdout" in result, i == gc.ROUNDS-1)
        self.assertGreater(result["updates_this_round"], 0)
        self.assertFalse(result["automatic_promotion"] or result["real_orders"])
        self.assertIsNone(gc.step(sample, a))
        with self.assertRaises(ValueError):
            gc.step(sample, {**a, "weight_hash":"tampered"})

    def test_fallback_requires_recent_contiguous_data_and_known_history_error(self):
        series = bars(4)
        at = T+4*gc.STEP
        self.assertTrue(gc.fresh(series, at))
        self.assertFalse(gc.fresh(bars(5)[:2]+bars(5)[3:], at+gc.STEP))
        error = {"asset_errors": {"tickerall": "HistoryUnavailable503"}, "recovery": {"state":"connected"}}
        source = {"twelve_data":{"state":"replaying","fresh":True, "latest":series[-1]["datetime"]}}
        self.assertEqual(gc.fallback(error, source, at)["source"], "twelve_data")
        self.assertIsNone(gc.fallback(error, source, at+timedelta(hours=1)))
        self.assertIsNone(gc.fallback(error, {}, at))
        for e in ("HTTPStatus401", "HTTPStatus429", "HistoryRetryPending", "HTTPStatus503"):
            self.assertIsNone(gc.fallback({**error, "asset_errors":{"tickerall":e}}, source, at))
        self.assertIsNone(gc.fallback({**error,"health_history":"persistence_unavailable"}, source, at))
        self.assertIsNone(gc.fallback({**error,"recovery":{"state":"operator_action_required"}}, source, at))

    def test_automatic_repair_requires_native_recovery(self):
        from app.services import broker_session_calendar
        last = [{"datetime": (T-timedelta(minutes=5)).isoformat()}]
        with patch.object(gc.feed, "get_settings", return_value=SimpleNamespace(tickerall_history_enabled=True)), \
                patch.object(gc.native, "symbol", return_value="GOLD"), \
                patch.object(gc.feed, "now", return_value=T), \
                patch.object(gc.feed, "read_retry_remaining", return_value=0), \
                patch.object(gc.feed, "retry_remaining", return_value=0), \
                patch.object(gc.feed, "history_remaining", return_value=0), \
                patch.object(gc.native, "read", side_effect=[[], last]), \
                patch.object(broker_session_calendar, "status", return_value={"state":"unknown"}), \
                patch.object(gc.feed, "repair_recent_gap", AsyncMock(return_value={"state":"recovered","recovered_intervals":3})) as repair:
            self.assertEqual(asyncio.run(gc.repair_once(0))["state"], "awaiting_native_m5")
            repair.assert_not_called()
            self.assertEqual(asyncio.run(gc.repair_once(0))["recovered_intervals"], 3)
            repair.assert_awaited_once_with("GOLD", "M5", 0, newest=True)
