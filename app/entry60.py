"""Fixed, research-only conservative entry hypotheses for v0.60.

This filter never promotes a HOLD or raises a baseline score. Call only after
the baseline and regime/evidence filters. All values are fractional returns
(0.001 = 0.1%); volatility is RMS log-return per observed quote change, not an
annualized volatility or predictive estimate. Thresholds are experimental and
are not fitted to any user's reported trades.

The actual target is bounded by 0.27%–0.45%; the actual stop is bounded by
0.09%–0.15%, never wider than v0.55. The target and historical heuristic must
cover stressed costs including a 25% cost margin and the original 0.03% edge
buffer. A favorable score is not an expectation of future profit.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, replace
from math import fsum, isfinite, log, sqrt

from .strategies50 import Decision, _round_trip_cost

ENTRY60_VERSION = "entry60-v1"
MIN_STOP = .0009
MAX_STOP = .0015
MIN_TARGET = .0027
MAX_TARGET = .0045
MIN_EDGE = .0003
MIN_REWARD_COST = 1.25
MAX_RMS = .0009
MAX_STEP = .0025
MAX_JUMP_SHARE = .50
MIN_DIRECTION_SHARE = .55
WINDOW_PERIODS = 12
MIN_SAMPLES = 10
MAX_HISTORY = 240


@dataclass(frozen=True)
class EntryPlan:
    decision: Decision
    stop_pct: float | None = None
    target_pct: float | None = None
    volatility: float | None = None
    reward_cost_ratio: float | None = None
    jump_share: float | None = None


def research_entry(
    decision: Decision,
    samples: Iterable[tuple[float, float, float]],
    now: float,
    *,
    fee: float = .0005,
    slippage: float = .0002,
    stress_multiplier: float = 1.5,
    sample_period: float = 5.,
    max_age: float = 12.,
) -> EntryPlan:
    """Filter an eligible signal and propose executable risk levels.

    Window anchors are 3/6/12 sampling periods before the latest observed
    quote. Trend-like signals require agreement across three disjoint windows;
    reversion requires the most recent two windows to reverse the older one.
    Reject concentrated jumps (no single observed move may contribute over
    half the recent path) and overly jumpy conditions. An invalid chronology,
    future observation, discontinuous warmup, or stale data fails closed.
    The same filter must be reapplied to the fresh confirmation quote.
    """
    if decision.side == "HOLD":
        return EntryPlan(decision)

    def hold(reason: str, *, volatility: float | None = None,
             ratio: float | None = None, jump: float | None = None) -> EntryPlan:
        return EntryPlan(replace(decision, side="HOLD", reason=reason),
                         volatility=volatility, reward_cost_ratio=ratio,
                         jump_share=jump)

    try:
        values = (now, fee, slippage, stress_multiplier, sample_period, max_age)
        if any(isinstance(x, bool) for x in values):
            return hold("research_entry_invalid")
        now, fee, slip, stress, period, age = map(float, values)
        if (not all(map(isfinite, (now, fee, slip, stress, period, age)))
                or not (now >= 0 and 0 <= fee < .05 and 0 <= slip < .05
                        and 1.5 <= stress <= 10 and fee * stress < 1
                        and slip * stress < 1 and .5 <= period <= 10
                        and 0 < age <= 12)):
            return hold("research_entry_invalid")
        if (decision.side not in {"LONG", "SHORT"}
                or decision.strategy not in {"trend", "momentum", "breakout", "mean_reversion"}
                or decision.reason != "candidate"
                or not all(isfinite(x) for x in (
                    decision.score, decision.gross_move, decision.cost,
                    decision.stressed_cost, decision.stressed_score))
                or min(decision.score, decision.stressed_score) <= MIN_EDGE
                or not 0 < decision.gross_move < 1
                or min(decision.cost, decision.stressed_cost) < 0):
            return hold("research_entry_invalid")

        points: deque[tuple[float, float, float, float]] = deque(maxlen=MAX_HISTORY)
        previous = None
        gap_limit = max(5., 2.5 * period)
        # Keep just enough lookback to find a causal quote at or before the
        # oldest anchor; a quote beyond the gap limit is never substituted.
        for item in samples:
            t, bid, ask = map(float, item)
            if (not all(map(isfinite, (t, bid, ask))) or
                    not (0 <= t <= now and 0 < bid <= ask)):
                return hold("research_entry_invalid")
            if previous is not None:
                if t <= previous:
                    return hold("research_entry_invalid")
                if t - previous > gap_limit:
                    points.clear()
            previous = t
            if t >= now - WINDOW_PERIODS * period - gap_limit - age:
                mid = bid + (ask - bid) / 2
                points.append((t, bid, ask, log(mid)))

        if not points or now - points[-1][0] > age:
            return hold("research_entry_stale")
        t, bid, ask, current = points[-1]
        mid = bid + (ask - bid) / 2
        if (ask - bid) / mid > .0003:
            return hold("research_entry_spread")

        def anchor(periods: int) -> tuple[float, float] | None:
            target = t - periods * period
            for stamp, _, _, price in reversed(points):
                if stamp <= target:
                    return (stamp, price) if target - stamp <= gap_limit else None
            return None

        a3, a6, a12 = (anchor(n) for n in (3, 6, 12))
        if a3 is None or a6 is None or a12 is None:
            return hold("research_entry_warming")
        t3, p3 = a3
        t6, p6 = a6
        t12, p12 = a12
        if not t12 < t6 < t3 < t:
            return hold("research_entry_warming")
        recent = [p for stamp, _, _, p in points if stamp >= t12]
        if len(recent) < MIN_SAMPLES:
            return hold("research_entry_warming")

        changes = [b - a for a, b in zip(recent, recent[1:])]
        path = fsum(abs(x) for x in changes)
        volatility = sqrt(fsum(x*x for x in changes) / len(changes))
        jump = max(map(abs, changes))
        jump_share = jump / path if path else 0.
        if volatility > MAX_RMS or jump > MAX_STEP:
            return hold("research_entry_volatility", volatility=volatility, jump=jump_share)
        if not path or jump_share > MAX_JUMP_SHARE:
            return hold("research_entry_jump", volatility=volatility, jump=jump_share)

        direction = 1 if decision.side == "LONG" else -1
        older = direction * (p6 - p12)
        middle = direction * (p3 - p6)
        latest = direction * (current - p3)
        if middle <= 0 or latest <= 0:
            return hold("research_entry_confirmation", volatility=volatility, jump=jump_share)
        if decision.strategy == "mean_reversion":
            # A range strategy needs a confirmed reversal, not a disguised
            # continuation trade. Only the post-turn windows should agree.
            if older >= 0:
                return hold("research_entry_confirmation", volatility=volatility, jump=jump_share)
            directional = [p for stamp, _, _, p in points if stamp >= t6]
            direction_changes = [b-a for a,b in zip(directional,directional[1:])]
        else:
            if older <= 0:
                return hold("research_entry_confirmation", volatility=volatility, jump=jump_share)
            direction_changes = changes
        directional_share = sum(direction * x > 0 for x in direction_changes) / len(direction_changes)
        if directional_share < MIN_DIRECTION_SHARE:
            return hold("research_entry_confirmation", volatility=volatility, jump=jump_share)

        stop = max(MIN_STOP, min(MAX_STOP, 2.5 * volatility))
        target = max(MIN_TARGET, min(MAX_TARGET, 7.0 * volatility))
        # Recompute on the actual target using precisely the original
        # round-trip model. Preserve the original cost floor (a lower target
        # is not allowed to relax the baseline gate).
        nominal = max(decision.cost, _round_trip_cost(bid, ask, mid, fee, slip, target))
        stressed = max(decision.stressed_cost,
                       _round_trip_cost(bid, ask, mid, fee*stress, slip*stress, target))
        effective = min(decision.gross_move, target)
        ratio = effective / stressed if stressed else None
        if (not all(map(isfinite, (stop, target, nominal, stressed, effective)))
                or (ratio is not None and not isfinite(ratio))):
            return hold("research_entry_invalid")
        raw_score = effective - stressed
        score = min(decision.score, decision.stressed_score, raw_score)
        if (effective - nominal <= MIN_EDGE or score <= MIN_EDGE
                or (ratio is not None and ratio < MIN_REWARD_COST)):
            return hold("research_entry_cost", volatility=volatility, ratio=ratio, jump=jump_share)
        result = replace(decision, score=score, cost=nominal, stressed_cost=stressed,
                         stressed_score=score, target_move=target)
        return EntryPlan(result, stop, target, volatility, ratio, jump_share)
    except (TypeError, ValueError, OverflowError, ZeroDivisionError):
        return hold("research_entry_invalid")
