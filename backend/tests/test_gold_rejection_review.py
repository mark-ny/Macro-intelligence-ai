from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from app.services import gold_broker_runtime as runtime
from app.services import gold_practice_lane as practice
from app.services import gold_practice_diagnostics as diagnostics
from app.services import gold_rejection_review as review

T = datetime(2026, 12, 18, 9, tzinfo=timezone.utc)
STEP = review.STEP
END = T + 10*STEP


def bar(i, close=100.):
    return {"datetime": (T + i*STEP).isoformat(), "open": 100., "low": 97., "high": 104.,
            "close": close, "spread": None}


def snapshot(slot=3, reason="m5_breakout_unconfirmed", lane="practice", side=1):
    decision = {"model": "ote", "confirmed_at": T.isoformat(), "side": side, "lane": lane,
                "reason": reason, "timeframe_votes": {"M15": 1, "H1": 1, "H4": 0}}
    return {"frozen_at": (T + slot*STEP).isoformat(), "historical": {"decisions": [decision]}}


class TestRejectionReview(TestCase):
    def setUp(self):
        self.bars = [bar(i, {1: 101., 2: 102., 9: 103.}.get(i, 100.)) for i in range(-2, 10)]

    def test_repeated_checks_and_later_prices_do_not_change_confirmation(self):
        rows = [snapshot(3), snapshot(1), snapshot(3)]
        result = review.review(rows, self.bars, END)
        self.assertEqual(result["distinct_setup_lanes"], 1)
        self.assertFalse(result["real_orders"] or result["automatic_promotion"])
        group, = result["groups"]
        self.assertEqual((group["n"], group["favorable"], group["mean_signed_move_pct"]), (1, 1, 3.))
        self.assertEqual(group["confirmation"], "two_closes_only")
        self.assertEqual(group["alignment"], "two_plus_neutral")
        self.bars[-1]["close"] = 99.
        changed, = review.review(rows, self.bars, END)["groups"]
        self.assertEqual(changed["confirmation"], group["confirmation"])
        self.assertEqual(changed["favorable"], 0)

    def test_incomplete_future_gap_and_duplicate_are_excluded(self):
        rows = [snapshot()]
        self.assertEqual(review.review(rows, self.bars, END-STEP)["excluded"], {"pending": 1})
        for bars in (self.bars[1:], self.bars[:-1], self.bars + [self.bars[6]]):
            r = review.review(rows, bars, END)
            self.assertEqual(r["groups"], [])
            self.assertEqual(r["excluded"], {"missing_m5_coverage": 1})

    def test_accepted_or_early_wait_is_not_a_rejection(self):
        for rows in ([snapshot(1)], [snapshot(2), snapshot(3, "technical_candidate_ready")],
                     [snapshot(1, "virtual_entry_recorded"), snapshot(3)],
                     [snapshot(1, "qualified_candidate_selected", "qualified"),
                      snapshot(2, "timeframes_not_aligned", "qualified")]):
            self.assertFalse(review.review(rows, self.bars, END)["groups"])

    def test_short_opposition_and_lanes_stay_separate(self):
        rows = [snapshot(side=-1), snapshot(2, "timeframes_not_aligned", "qualified", -1)]
        self.bars[2]["close"] = 96.
        self.bars[2]["low"] = 95.
        groups = review.review(rows, self.bars, END)["groups"]
        self.assertEqual({g["lane"] for g in groups}, {"practice", "qualified"})
        for g in groups:
            self.assertEqual(g["confirmation"], "breakout")
            self.assertEqual(g["alignment"], "opposed")
            self.assertEqual(g["mean_signed_move_pct"], -3.)

    def test_third_confirmation_preserves_original_votes_and_regime(self):
        p = {"confirmed_at": T.isoformat(), "side": 1, "model": "ote",
             "entry": 100., "stop": 96., "target": 115.}
        features = (None, None, [(2, 2, 2, 0), (0, 1, 0, 1)], [1, 0])
        with patch.object(diagnostics.engine, "features", return_value=features), \
                patch.object(diagnostics.radar, "patterns", side_effect=[[], [p]]):
            _, events = diagnostics.explore({"M15": [bar(-3), bar(0)]}, self.bars[2:5], None, T+3*STEP)
        self.assertEqual(events[0]["regime"], "aligned_normal")
        self.assertEqual(events[0]["timeframe_votes"]["H4"], 1)

    def test_session_ranking_uses_only_known_prior_practice_outcomes(self):
        rows = []
        for hour in (9, 15):
            for model in ("ote", "turtle_soup"):
                for i in range(8):
                    at = T.replace(hour=hour, minute=i)
                    won = (hour == 9) == (model == "ote")
                    key = f"{hour}-{model}-{i}"
                    end = (at + STEP).isoformat()
                    payload = {"id": key, "policy_id": practice.VERSION, "opened_at": at.isoformat(),
                               "closed_at": end, "model": model, "side": 1, "entry_regime": "mixed",
                               "risk_usd": 1., "pnl": 1. if won else -1., "reason": "target" if won else "stop"}
                    rows.append({"event_at": end, "event_id": key, "kind": "closed", "payload": payload})
        unknown = {**rows[-1], "kind": "coverage_unknown", "payload": {**payload, "id": "unknown"}}
        fit = practice.fit_practice(rows + [unknown, rows[-1]], T.replace(hour=17))
        self.assertEqual(fit["examples"], 32)
        self.assertEqual(practice.fit_practice(rows, T.replace(hour=12))["examples"], 16)
        candidates = [{"model": m, "side": 1, "entry_regime": "mixed", "net_rr": 2.}
                      for m in ("ote", "turtle_soup")]
        self.assertEqual(practice.select(candidates, fit, T)["model"], "ote")
        self.assertEqual(practice.select(candidates, fit, T.replace(hour=15))["model"], "turtle_soup")

    def test_only_idle_polls_are_suppressed(self):
        now = T + timedelta(days=1)
        late = "M5_late_candle"
        self.assertEqual(runtime.idle_reason(late, now, "reviewed_closed", False), "reviewed_closed")
        self.assertEqual(runtime.idle_reason(late, now, "unknown", False), "weekend_no_fresh_m5")
        self.assertEqual(runtime.idle_reason(late, now, "reviewed_open", False), late)
        self.assertEqual(runtime.idle_reason(late, now, "unknown", True), late)
        self.assertEqual(runtime.idle_reason(late, T, "unknown", False), late)
        self.assertEqual(runtime.idle_reason("storage_error", now, "unknown", False), "storage_error")
