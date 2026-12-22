"""Research-only short-term signal ranking on public bid/ask observations.

The gross move / score estimates are *heuristics*, not a calibrated forecast,
probability, or evidence of a profitable trading strategy. No execution or
exchange API is provided here. Fractional returns: 0.001 means 0.1%.
Timestamps are Unix seconds. Pass locally validated, chronological quotes.
"""
from dataclasses import dataclass
from math import isfinite
from statistics import fmean
from typing import Iterable


@dataclass(frozen=True)
class Decision:
    side: str
    strategy: str
    score: float
    gross_move: float
    cost: float
    reason: str
    # "cost" retains the nominal same-quote round-trip cost. The stressed
    # estimate assumes higher fees/slippage and no improvement in spread.
    stressed_cost: float = 0.0
    stressed_score: float = 0.0
    target_move: float | None = None


WINDOW_SECONDS = 60.0
MAX_SAMPLES = 240
MIN_SAMPLES = 12


def _hold(reason: str, cost: float = 0.0,
          strategy: str = "", gross: float = 0.0, *,
          stressed_cost: float | None = None,
          target_move: float | None = None) -> Decision:
    if stressed_cost is None:
        stressed_cost = cost
    score = (gross if target_move is None else min(gross, target_move)) - stressed_cost
    return Decision("HOLD", strategy, score, gross, cost, reason,
                    stressed_cost, score, target_move)


def _round_trip_cost(bid: float, ask: float, mid: float,
                     fee: float, slippage: float,
                     target_move: float = 0.0) -> float:
    """Fraction of current mid lost to spread, slippage and both fees.

    At zero move the buy/sell notional is evaluated at the current book.
    At a positive target, conservatively include the increase in exit
    notional/cost for LONG (SHORT's profitable move reduces exit notional).
    Assume the exit has the same proportional spread as the entry; costs
    are a scenario, not a bound on future spread or actual fills.
    """
    buy = (ask / mid) * (1 + slippage)
    sell = (bid / mid) * (1 - slippage)
    return ((buy - sell) + fee * (buy + sell)
            + target_move * ((1 - sell) + fee * sell))


def _finite(value: float) -> bool:
    return isfinite(value)


def _relative_move(start: float, end: float) -> float:
    return end / start - 1.0


def _direction(value: float) -> str:
    return "LONG" if value > 0 else "SHORT"


def _same_direction(a: float, b: float) -> bool:
    return a * b > 0


def evaluate(samples: Iterable[tuple[float, float, float]], now: float, *,
             fee: float = 0.0005, slippage: float = 0.0002,
             max_spread: float = 0.0003, edge_buffer: float = 0.0003,
             max_age: float = 3.0,
             sample_period: float = 1.0,
             stress_multiplier: float = 1.0,
             target_move: float | None = None) -> Decision:
    """Rank momentum, trend, mean reversion and breakout candidates.

    The latest quote must be recent and the last 12 observations must span
    at least 10 * sample_period seconds. Gaps over max(5, 2.5 *
    sample_period) seconds invalidate the contiguous warm-up segment.
    Up to 60 * sample_period seconds / 240 observations are retained; input history is never
    sorted or repaired in a way that might hide out-of-order observations.

    Score is estimated gross move (capped by the configured target if
    supplied) minus stressed spread, both-side slippage and both-side
    fees. The stress multiplier applies to fees and slippage, not spread.
    It must be at least 1; the default and absent target preserve the prior
    nominal score. Both the hypothetical target and signal must pay the
    stressed costs plus the edge buffer before returning a candidate.
    Score is a heuristic, never a calibrated expected return.
    The caller is responsible for risk checks, accounting, sizing, exits,
    and live feed connection/clock validation. No fees are charged here.
    """
    from collections import deque
    try:
        now, fee, slippage, max_spread, edge_buffer, max_age, period, stress = map(
            float, (now, fee, slippage, max_spread, edge_buffer, max_age,
                    sample_period, stress_multiplier))
        target = None if target_move is None else float(target_move)
        params = (now, fee, slippage, max_spread, edge_buffer, max_age, period, stress)
        if not all(map(_finite, params)) or not (
                now >= 0 and 0 <= fee < 1 and 0 <= slippage < 1
                and 0 <= max_spread < 1 and 0 <= edge_buffer < 1
                and 0 < max_age <= 60 and 0.5 <= period <= 10
                and 1 <= stress <= 10 and fee * stress < 1
                and slippage * stress < 1
                and (target is None or (_finite(target) and 0 < target < 1))):
            return _hold("invalid_parameters")
        quotes = deque(maxlen=MAX_SAMPLES)
        previous_t = None
        for item in samples:
            t, bid, ask = map(float, item)
            if (not all(map(_finite, (t, bid, ask))) or not
                    (0 <= t <= now and 0 < bid <= ask)):
                return _hold("invalid_quote")
            if previous_t is not None:
                if t <= previous_t:
                    return _hold("non_monotonic_timestamp")
                if t - previous_t > max(5, 2.5 * period):
                    quotes.clear()
            previous_t = t
            if t >= now - WINDOW_SECONDS * period:
                mid = bid + (ask - bid) / 2
                quotes.append((t, bid, ask, mid))
        if not quotes or now - quotes[-1][0] > max_age:
            return _hold("stale_quote")
        t, bid, ask, current = quotes[-1]
        spread = (ask - bid) / current
        # Same-quote round trip: ask for buys, bid for sells. Slippage worsens
        # each fill; estimate fees against the sum of both fill notionals.
        cost = _round_trip_cost(bid, ask, current, fee, slippage)
        stressed_cost = _round_trip_cost(bid, ask, current, fee * stress,
                                         slippage * stress, target or 0.0)
        if not (_finite(cost) and _finite(stressed_cost)):
            return _hold("invalid_quote")

        def hold(reason: str, strategy: str = "", gross: float = 0.0) -> Decision:
            return _hold(reason, cost, strategy, gross,
                         stressed_cost=stressed_cost, target_move=target)

        if spread > max_spread:
            return hold("wide_spread")
        if (len(quotes) < MIN_SAMPLES or
                quotes[-1][0] - quotes[-MIN_SAMPLES][0] < 10 * period):
            return hold("warming_up")
        if target is not None and target - stressed_cost <= edge_buffer:
            return hold("target_cost_buffer")

        pts = [(stamp, mid) for stamp, _, _, mid in quotes]

        def since(seconds: float) -> list[float]:
            return [mid for stamp, mid in pts if stamp >= t - seconds * period]

        def at_least_ago(seconds: float) -> float | None:
            # Most recent known quote at or before the horizon.
            return next((mid for stamp, mid in reversed(pts)
                         if stamp <= t - seconds * period), None)

        m3 = at_least_ago(3)
        m10 = at_least_ago(10)
        candidates: list[tuple[str, str, float]] = []
        if m3 is None or m10 is None:
            return hold("warming_up")
        change3 = _relative_move(m3, current)
        change10 = _relative_move(m10, current)

        # Require recent movement to confirm direction instead of reacting
        # to one old price jump. Do not treat observed return as certain.
        if abs(change10) >= 0.001 and _same_direction(change3, change10):
            candidates.append(("momentum", _direction(change10), abs(change10)))

        # Trend: consecutive disjoint time windows must agree with the last
        # three seconds. The heuristic magnitude is the displacement between
        # the early average and the latest price, not a regression forecast.
        recent = since(10)
        middle = [mid for stamp, mid in pts if t - 20 * period <= stamp < t - 10 * period]
        early = [mid for stamp, mid in pts if t - 30 * period <= stamp < t - 20 * period]
        if all(len(group) >= 4 for group in (recent, middle, early)):
            a, b, c = map(fmean, (early, middle, recent))
            move1, move2 = _relative_move(a, b), _relative_move(b, c)
            if _same_direction(move1, move2) and _same_direction(move2, change3):
                gross = abs(_relative_move(a, current))
                if gross >= 0.001:
                    candidates.append(("trend", _direction(move2), gross))

        # Mean reversion: historical reference excludes the latest ten
        # seconds and the quote must already be moving back toward it.
        reference = [mid for stamp, mid in pts if t - 40 * period <= stamp < t - 10 * period]
        if len(reference) >= 18:
            mean = fmean(reference)
            displacement = _relative_move(current, mean)
            if (abs(displacement) >= 0.001 and
                    _same_direction(displacement, change3) and
                    abs(_relative_move(m3, mean)) > abs(displacement)):
                candidates.append(("mean_reversion",
                                   _direction(displacement), abs(displacement)))

        # Breakout: a price outside the previously observed range must have
        # recent confirmation. The observed range width is only a proxy for
        # candidate magnitude, not a promised target.
        past_range = [mid for stamp, mid in pts if t - 35 * period <= stamp < t - 3 * period]
        if len(past_range) >= 20:
            high, low = max(past_range), min(past_range)
            width = (high - low) / low
            if width >= 0.001:
                if current > high and change3 > 0:
                    candidates.append(("breakout", "LONG", width))
                elif current < low and change3 < 0:
                    candidates.append(("breakout", "SHORT", width))

        # Drop extreme/nonfinite artifacts rather than flooding the ranking.
        candidates = [c for c in candidates if _finite(c[2]) and 0 < c[2] < 1]
        if not candidates:
            return hold("no_signal")
        strategy, side, gross = max(candidates, key=lambda item: item[2])
        def capped(magnitude: float) -> float:
            return magnitude if target is None else min(magnitude, target)
        score = capped(gross) - stressed_cost
        if capped(gross) - cost <= edge_buffer:
            return hold("cost_buffer", strategy, gross)
        if score <= edge_buffer:
            return hold("stress_cost_buffer", strategy, gross)
        # No entry when opposite signals also pass the expense gate; avoid
        # choosing direction solely from incomparable heuristic magnitudes.
        if any(other_side != side and capped(magnitude) - stressed_cost > edge_buffer
               for _, other_side, magnitude in candidates):
            return hold("conflicting_signals", strategy, gross)
        return Decision(side, strategy, score, gross, cost, "candidate",
                        stressed_cost, score, target)
    except (TypeError, ValueError, OverflowError, ZeroDivisionError):
        return _hold("invalid_quote")
