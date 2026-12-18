"""Paired frozen simulations. These policies cannot qualify an alert or order."""
from collections import Counter
from datetime import timedelta

import numpy as np

from app.services import gold_exploratory_research as research
from app.services.continuous_learning_service import digest
from app.services.intraday_learning_service import SHAPE, action

VERSION = "gold-alignment-pair-v1"


def votes(state):
    if state is None:
        return {}
    return dict(zip(("M15", "H1", "H4"), (x - 1 for x in state[:3])))


def consensus(state):
    """Two matching directions with a neutral third frame, or unanimity."""
    score = sum(votes(state).values())
    return 1 if score >= 2 else -1 if score <= -2 else 0


def variants(data):
    prices, stamps, states, _ = data
    return {"unanimous": data,
            "two_plus_neutral": (prices, stamps, states, [consensus(s) for s in states])}


def freeze(data, bars):
    # Fit both policies on the same prefix, with identical action timing and costs.
    # No reuse of weights learned under the older delayed-action convention.
    pair = {"version": VERSION}
    for name, inputs in variants(data).items():
        q, audit = research.train(inputs, bars, restricted=True)
        pair[name] = {"q": q.tolist(), "training": audit}
    return {"policies": pair, "hash": digest(pair)}


def compare(frozen, data, bars, start, end):
    pair = frozen["policies"]
    if pair["version"] != VERSION or digest(pair) != frozen["hash"]:
        raise ValueError("AlignmentPolicyMismatch")
    report = {"version": VERSION, "hash": frozen["hash"], "automatic_promotion": False,
              "real_orders": False, "state": "diagnostic_only"}
    for name, inputs in variants(data).items():
        q = np.asarray(pair[name]["q"], dtype=float)
        if q.shape != SHAPE or not np.isfinite(q).all():
            raise ValueError("InvalidAlignmentWeights")
        report[name] = research.assess(inputs, bars, q, start, end, restricted=True)
        if report[name]["gap_exposure_steps"]:
            report["state"] = "unresolved_coverage"
    return report


def abstentions(data, start, end, q):
    """Explain the incumbent's actual delayed-action decisions, excluding forced exits."""
    _, stamps, states, gates = data
    counts = Counter()
    pos = 0
    for i in range(start, end - 1):
        if stamps[i+1] - stamps[i] != timedelta(minutes=15):
            reason, pos = "coverage_gap", 0
        elif i == end - 2:
            reason, pos = "window_end", 0
        elif states[i] is None:
            reason, pos = "missing_feature_coverage", 0
        elif not gates[i]:
            reason, pos = "alignment_gate_flat", 0
        else:
            pos = action(q, states[i], pos, gates[i])
            reason = "direction_selected" if pos else "learned_flat_preference"
        counts[reason] += 1
    return dict(counts)
