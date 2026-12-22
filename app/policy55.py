"""Paper-only, causal market-regime filter and conservative research history.

Regime thresholds are fixed, deliberately untrained heuristics.  They are not
predictions, probabilities or optimized thresholds.  Historical evaluation is
descriptive; it never promotes a strategy or increases exposure.  An optional
veto is allowed only on replicated negative *baseline* evidence, frozen before
the next session.  It cannot be lifted on the basis of its own adaptive trades.
"""
from __future__ import annotations

from collections import Counter, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from math import fsum, isclose, isfinite, log, sqrt
from typing import Any

from .analytics50 import analyze_trades
from .strategies50 import Decision

STRATEGIES = ("trend", "momentum", "mean_reversion", "breakout")
MIN_SAMPLES = 12
MIN_SESSIONS = 3
MIN_TRADES_PER_SESSION = 10
MIN_TRADES = 40
WINDOW_PERIODS = 24
POLICY_VERSION = "regime55-v1"


@dataclass(frozen=True)
class Regime:
    name: str
    reason: str
    direction: str = "HOLD"
    efficiency: float | None = None
    volatility: float | None = None
    samples: int = 0


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if isfinite(number) else None


def classify_regime(samples: Iterable[tuple[float, float, float]], now: float, *,
                    sample_period: float = 5.0) -> Regime:
    """Classify the last 24 sampling periods using only available prior quotes.

    'volatility' is RMS log-return per *observed* quote change, not annualized
    volatility. Efficiency = absolute displacement / total absolute movement.
    Input is chronological; never sort or use future data. Gaps reset warm-up.
    """
    now, period = _finite(now), _finite(sample_period)
    if now is None or period is None or now < 0 or not 0.5 <= period <= 10:
        return Regime("unknown", "invalid_data")
    points: deque[tuple[float, float]] = deque(maxlen=240)
    previous = None
    try:
        for raw in samples:
            t, bid, ask = map(float, raw)
            if (not all(map(isfinite, (t, bid, ask))) or not
                    (0 <= t <= now and 0 < bid <= ask)):
                return Regime("unknown", "invalid_data")
            if previous is not None:
                if t <= previous:
                    return Regime("unknown", "invalid_data")
                if t - previous > max(5.0, 2.5 * period):
                    points.clear()
            previous = t
            if t >= now - WINDOW_PERIODS * period:
                points.append((t, log(bid + (ask - bid) / 2)))
    except (ValueError, TypeError, OverflowError):
        return Regime("unknown", "invalid_data")
    count = len(points)
    if count == 0 or now - points[-1][0] > max(3.0, 2.5 * period):
        return Regime("unknown", "stale", samples=count)
    if count < MIN_SAMPLES or points[-1][0] - points[0][0] < 10 * period:
        return Regime("unknown", "warming_up", samples=count)

    values = [mid for _, mid in points]
    changes = [b - a for a, b in zip(values, values[1:])]
    net = values[-1] - values[0]
    path = fsum(abs(x) for x in changes)
    efficiency = min(1.0, abs(net) / path) if path else 0.0
    volatility = sqrt(fsum(x * x for x in changes) / len(changes))

    def result(name, reason, direction="HOLD"):
        return Regime(name, reason, direction, efficiency, volatility, count)

    # Exclude jumpy quotes, then insufficient displacement. These thresholds
    # are fixed experimental settings, not derived from past winning trades.
    if volatility >= 0.0025 or max(map(abs, changes)) >= 0.006:
        return result("volatile", "large_observed_moves")
    if max(values) - min(values) < 0.001:
        return result("quiet", "small_observed_range")
    if efficiency >= 0.55 and abs(net) >= 0.001:
        return result("trend", "directional_path", "LONG" if net > 0 else "SHORT")
    if efficiency <= 0.30:
        return result("range", "oscillating_path")
    return result("uncertain", "no_clear_regime")


def apply_policy(decision: Decision, regime: Regime,
                 evidence: Mapping[str, Any] | None = None) -> Decision:
    """Conservatively veto baseline candidates; leave scores/costs untouched."""
    if decision.side == "HOLD":
        return decision
    if regime.name == "unknown":
        reason = "regime_" + regime.reason
    elif regime.name in {"volatile", "quiet", "uncertain"}:
        reason = "regime_" + regime.name
    elif regime.name == "trend" and decision.strategy in {
        "trend", "momentum", "breakout"
    } and decision.side == regime.direction:
        reason = None
    elif regime.name == "range" and decision.strategy == "mean_reversion":
        reason = None
    else:
        reason = "regime_mismatch"
    # Only accept a veto from the expected policy schema. The caller must
    # supply evidence generated and frozen before the current session starts.
    if reason is None and evidence and evidence.get("policy_version") == POLICY_VERSION:
        strategies = evidence.get("strategies")
        if isinstance(strategies, Mapping):
            item = strategies.get(decision.strategy)
            if isinstance(item, Mapping) and item.get("status") == "veto":
                reason = "research_veto"
    return replace(decision, side="HOLD", reason=reason) if reason else decision


def _complete_baseline(run: Mapping[str, Any], as_of: float):
    """Return a fully observed baseline interval and events, else a reason.

    The source must be an explicitly baseline experimental run from the local
    DB, not a career or adaptive run or an externally supplied report.
    """
    if (run.get("mode") != "experiment" or run.get("policy_mode") != "baseline"
            or run.get("paper_only") is not True):
        return None, "not_baseline_experiment"
    if run.get("status") != "done":
        return None, "not_completed"
    started, deadline = _finite(run.get("started")), _finite(run.get("deadline"))
    if started is None or deadline is None or not 0 <= started < deadline or started >= as_of:
        return None, "time_window"
    portfolio, events = run.get("portfolio"), run.get("events")
    if (not isinstance(portfolio, Mapping) or "position" not in portfolio or portfolio.get("position") is not None
            or not isinstance(events, list) or run.get("export_truncated") is True
            or type(run.get("event_count")) is not int
            or run["event_count"] != len(events)
            or len(events) % 2):
        return None, "incomplete_history"
    params = portfolio.get("params")
    if not isinstance(params, Mapping):
        return None, "invalid_account"
    fee, slip = _finite(params.get("fee_rate")), _finite(params.get("slippage"))
    if fee is None or slip is None or not 0 <= fee < .05 or not 0 <= slip < .05:
        return None, "invalid_account"
    prior = started
    prior_quote = None
    open_event = None
    for idx, event in enumerate(events):
        if not isinstance(event, Mapping):
            return None, "invalid_events"
        t = _finite(event.get("observed_at"))
        q = _finite(event.get("quote_time"))
        expected = "entry" if idx % 2 == 0 else "exit"
        if (event.get("event") != expected or t is None or q is None
                or not prior <= t <= as_of or not started <= q <= t
                or (prior_quote is not None and q <= prior_quote)):
            return None, "invalid_events"
        prior, prior_quote = t, q
        if expected == "entry":
            if event.get("side") not in {"LONG", "SHORT"} or event.get("strategy") not in STRATEGIES:
                return None, "invalid_events"
            open_event = event
        else:
            if any(event.get(key) != open_event.get(key) for key in ("symbol", "side", "strategy", "qty", "entry")):
                return None, "invalid_events"
    finished = _finite(run.get("finished_at")) if "finished_at" in run else max(deadline, prior)
    if finished is None or not prior <= finished <= as_of:
        return None, "time_window"
    end = finished
    stats = analyze_trades(events, fee_rate=fee, slippage=slip)
    overall = stats["overall"]
    if (stats["invalid_events"] or stats["invalid_exits"]
            or overall["trades"] * 2 != len(events)
            or overall["trades"] != portfolio.get("trades")
            or overall["trades"] != overall["expense_sensitivity"]["covered_trades"]):
        return None, "invalid_events"
    initial, balance, realized = (_finite(portfolio.get(k)) for k in
                                  ("initial", "balance", "realized_net"))
    if (None in (initial, balance, realized) or initial <= 0 or
            overall["net"] is None or
            not isclose(realized, overall["net"], abs_tol=1e-8) or
            not isclose(balance, initial + realized, abs_tol=1e-8)):
        return None, "invalid_account"
    for name, row in stats["by_strategy"].items():
        values = [event["net"] for event in events[1::2] if event["strategy"] == name]
        row["winning_net"] = fsum(x for x in values if x > 0)
        row["losing_net"] = fsum(-x for x in values if x < 0)
        if any(row[k] is None for k in ("net", "gross", "fees")) or row["expense_sensitivity"]["stress_net"] is None:
            return None, "invalid_events"
    return (started, end, stats), None


def evaluate_history(runs: Iterable[Mapping[str, Any]], *, as_of: float) -> dict[str, Any]:
    """Evaluate independent prior baseline experiments and derive veto evidence.

    Only full, internally consistent, timestamped reports ending before as_of
    qualify. Intersecting intervals are all discarded (including duplicate
    recording/replay windows). A veto requires at least 40 strategy trades in
    three or more separate sessions, 10+ per qualifying session, negative net
    and negative doubled-expense net in every populated session, and negative
    overall net. Loss criteria are deliberately one-sided: positive evidence
    never permits a strategy the fixed regime gate or base risk engine denies.
    """
    cutoff = _finite(as_of)
    if cutoff is None or cutoff < 0:
        raise ValueError("invalid as_of")
    rejected: Counter[str] = Counter()
    eligible = []
    for run in runs:
        if not isinstance(run, Mapping):
            rejected["invalid_run"] += 1
            continue
        result, reason = _complete_baseline(run, cutoff)
        if result is None:
            rejected[reason] += 1
        else:
            eligible.append(result)
    eligible.sort(key=lambda row: row[0])
    # Intervals form an overlap graph; reject every member of a component with
    # more than one interval. Touching endpoints are not an overlap.
    clean = []
    group = []
    max_end = -1.0
    for item in eligible:
        if group and item[0] >= max_end:
            if len(group) == 1:
                clean.extend(group)
            else:
                rejected["overlapping_windows"] += len(group)
            group = []
        group.append(item)
        max_end = max((row[1] for row in group), default=-1.0)
    if len(group) == 1:
        clean.extend(group)
    elif group:
        rejected["overlapping_windows"] += len(group)

    strategies = {}
    for name in STRATEGIES:
        rows = [stats["by_strategy"][name] for _, _, stats in clean
                if name in stats["by_strategy"]]
        qualified = [row for row in rows if row["trades"] >= MIN_TRADES_PER_SESSION]
        trades = sum(row["trades"] for row in rows)
        qualified_trades = sum(row["trades"] for row in qualified)
        net = fsum(row["net"] for row in rows)
        stress = fsum(row["expense_sensitivity"]["stress_net"] for row in rows)
        enough = len(qualified) >= MIN_SESSIONS and qualified_trades >= MIN_TRADES
        losing = [row for row in rows if row["net"] < 0 and
                  row["expense_sensitivity"]["stress_net"] < 0]
        veto = enough and len(losing) == len(rows) and net < 0 and stress < 0
        status = "veto" if veto else ("monitor" if enough else "insufficient")
        winning_net = fsum(row["winning_net"] for row in rows)
        losing_net = fsum(row["losing_net"] for row in rows)
        strategies[name] = {
            "status": status,
            "sessions": len(rows), "qualifying_sessions": len(qualified),
            "losing_sessions": len(losing), "trades": trades,
            "qualifying_trades": qualified_trades,
            "wins": sum(row["wins"] for row in rows),
            "losses": sum(row["losses"] for row in rows),
            "gross": fsum(row["gross"] for row in rows),
            "fees": fsum(row["fees"] for row in rows),
            "net": net, "stress_net": stress,
            "expectancy": net / trades if trades else None,
            "profit_factor": winning_net / losing_net if losing_net else None,
        }
    return {
        "policy_version": POLICY_VERSION,
        "as_of": cutoff,
        "eligible_sessions": len(clean),
        "rejected_sessions": dict(rejected),
        "thresholds": {
            "min_sessions": MIN_SESSIONS,
            "min_trades_per_session": MIN_TRADES_PER_SESSION,
            "min_trades": MIN_TRADES,
        },
        "strategies": strategies,
        "note": "Descriptive baseline-only evidence; no promotion, optimization, or guarantee. "
                "Vetoes reduce opportunity, never increase risk.",
    }
