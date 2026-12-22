"""Post-trade statistics for the isolated autonomous paper research engine.

Recorded results are never modified and expense sensitivity is not a replay:
quantity, timestamps, entry/exit decisions and observed spread stay fixed.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import fsum, isclose, isfinite
from typing import Any


def _number(value: Any) -> float | None:
    """Accept JSON numbers (not booleans, strings, or non-finite values)."""
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    try:
        result = float(value)
    except (ValueError, OverflowError):
        return None
    return result if isfinite(result) else None


def _safe(value: float | None) -> float | None:
    return value if value is not None and isfinite(value) else None


def _sum(values: Iterable[float]) -> float | None:
    try:
        return _safe(fsum(values))
    except (OverflowError, ValueError):
        return None


def _ratio(num: float | None, denom: float | None) -> float | None:
    return _safe(num / denom) if num is not None and denom not in (None, 0.0) else None


def _label(value: Any) -> str:
    return value if isinstance(value, str) and 0 < len(value) <= 64 else "unknown"


def _matching(left: float, right: float) -> bool:
    return isclose(left, right, rel_tol=1e-8, abs_tol=1e-8)


@dataclass(frozen=True)
class _Trade:
    strategy: str
    side: str
    reason: str
    gross: float
    fees: float
    net: float
    seconds: float | None
    stress_gross: float | None
    stress_fees: float | None
    stress_net: float | None


def _read_exit(event: Mapping[str, Any], fee_rate: float | None,
               slippage: float | None) -> _Trade | None:
    entry, exit_price, qty, gross, fees, net = (
        _number(event.get(k)) for k in ("entry", "exit", "qty", "gross", "fee", "net")
    )
    if (None in (entry, exit_price, qty, gross, fees, net)
            or entry <= 0 or exit_price <= 0 or qty <= 0 or fees < 0
            or event.get("side") not in ("LONG", "SHORT")):
        return None
    side = event["side"]
    direction = 1 if side == "LONG" else -1
    calculated_gross = direction * (exit_price - entry) * qty
    if (not isfinite(calculated_gross) or not _matching(gross, calculated_gross)
            or not isfinite(gross - fees) or not _matching(net, gross - fees)):
        return None
    duration = _number(event.get("seconds"))
    if duration is not None and duration < 0:
        duration = None

    stress_gross = stress_fees = stress_net = None
    if fee_rate is not None and slippage is not None:
        expected_fee = (entry * qty + exit_price * qty) * fee_rate
        if isfinite(expected_fee) and _matching(fees, expected_fee):
            # Undo the original adverse slip on each recorded fill, then apply
            # TWICE that slip in the same adverse direction. For LONG the
            # entry is a buy and exit a sell; SHORT reverses both. This retains
            # the original quote-side spread, without double counting it.
            raw_entry = entry / (1 + direction * slippage)
            raw_exit = exit_price / (1 - direction * slippage)
            stressed_entry = raw_entry * (1 + direction * 2 * slippage)
            stressed_exit = raw_exit * (1 - direction * 2 * slippage)
            sg = direction * (stressed_exit - stressed_entry) * qty
            sf = (stressed_entry * qty + stressed_exit * qty) * (2 * fee_rate)
            sn = sg - sf
            if all(isfinite(n) for n in (sg, sf, sn)):
                stress_gross, stress_fees, stress_net = sg, sf, sn

    return _Trade(_label(event.get("strategy")), side, _label(event.get("reason")),
                  gross, fees, net, duration, stress_gross, stress_fees, stress_net)


def _summary(trades: list[_Trade]) -> dict[str, Any]:
    count = len(trades)
    wins = sum(t.net > 0 for t in trades)
    losses = sum(t.net < 0 for t in trades)
    gross = _sum(t.gross for t in trades)
    fees = _sum(t.fees for t in trades)
    net = _sum(t.net for t in trades)
    winning_net = _sum(t.net for t in trades if t.net > 0)
    losing_net = _sum(-t.net for t in trades if t.net < 0)
    holds = sorted(t.seconds for t in trades if t.seconds is not None)
    if holds:
        center = len(holds) // 2
        median = holds[center] if len(holds) % 2 else (
            holds[center - 1] / 2 + holds[center] / 2
        )
        hold_total = _sum(holds)
    else:
        median = hold_total = None
    covered = [t for t in trades if t.stress_net is not None]
    stress_net = _sum(t.stress_net for t in covered) if covered else None
    covered_net = _sum(t.net for t in covered) if covered else None
    return {
        "trades": count,
        "wins": wins,
        "losses": losses,
        "breakeven": count - wins - losses,
        "win_rate": _ratio(wins, count),
        "gross": gross,
        "fees": fees,
        "net": net,
        "expectancy": _ratio(net, count),
        "profit_factor": _ratio(winning_net, losing_net),
        "hold_seconds": {
            "samples": len(holds),
            "min": holds[0] if holds else None,
            "max": holds[-1] if holds else None,
            "median": median,
            "mean": _ratio(hold_total, len(holds)),
            "total": hold_total,
        },
        "expense_sensitivity": {
            "covered_trades": len(covered),
            "uncovered_trades": count - len(covered),
            "recorded_net_covered": covered_net,
            "stress_gross": _sum(t.stress_gross for t in covered) if covered else None,
            "stress_fees": _sum(t.stress_fees for t in covered) if covered else None,
            "stress_net": stress_net,
            "net_delta": _safe(stress_net - covered_net) if (
                stress_net is not None and covered_net is not None
            ) else None,
        },
    }


def analyze_trades(events: Iterable[Any], *, fee_rate: float | None = None,
                   slippage: float | None = None) -> dict[str, Any]:
    """Summarize recorded closed trades; accept mixed event iterables.

    Entry/non-exit events are ignored, not counted as completed trades. Invalid
    exits increment an explicit counter and are omitted, while missing duration
    or textual strategy/reason metadata does not invent a duration or category.

    Stress parameters must describe the original execution model. When absent,
    invalid or inconsistent with recorded commission, stress is unavailable for
    that trade even though its recorded P&L may still be well-formed.
    """
    fee_rate, slippage = _number(fee_rate), _number(slippage)
    parameters_valid = (
        fee_rate is not None and slippage is not None
        and 0 <= fee_rate < 0.05 and 0 <= slippage < 0.05
    )
    if not parameters_valid:
        fee_rate = slippage = None

    accepted: list[_Trade] = []
    invalid_events = input_exits = invalid_exits = ignored_non_exits = 0
    for event in events:
        if not isinstance(event, Mapping):
            invalid_events += 1
            continue
        if event.get("event") != "exit":
            ignored_non_exits += 1
            continue
        input_exits += 1
        trade = _read_exit(event, fee_rate, slippage)
        if trade is None:
            invalid_exits += 1
        else:
            accepted.append(trade)

    def group(attribute: str) -> dict[str, Any]:
        groups: dict[str, list[_Trade]] = defaultdict(list)
        for trade in accepted:
            groups[getattr(trade, attribute)].append(trade)
        return {name: _summary(groups[name]) for name in sorted(groups)}

    overall = _summary(accepted)
    return {
        "version": 1,
        "input_exits": input_exits,
        "invalid_exits": invalid_exits,
        "invalid_events": invalid_events,
        "ignored_non_exits": ignored_non_exits,
        "overall": overall,
        "by_strategy": group("strategy"),
        "by_side": group("side"),
        "by_reason": group("reason"),
        "expense_sensitivity": {
            "method": "fixed_recorded_fills_double_fee_and_slippage",
            "original_fee_rate": fee_rate,
            "original_slippage": slippage,
            "stress_fee_rate": fee_rate * 2 if parameters_valid else None,
            "stress_slippage": slippage * 2 if parameters_valid else None,
            "parameters_valid": parameters_valid,
            **overall["expense_sensitivity"],
        },
        "notes": [
            "gross uses recorded hypothetical fills, after modeled spread and slippage, before fees",
            "net is realized paper P&L after modeled fees; excludes open positions",
            "win_rate is a fraction; profit_factor is null if no losing trades or undefined",
            "expense sensitivity doubles fee rate and adverse slippage on fixed recorded trades, not a market replay",
            "same original quantity, decisions, time and quote-side spread; no resizing or recomputed risk exits",
            "stress subset may be smaller than recorded trades; no assumed parameters or missing observations",
            "sample statistics are descriptive; they do not establish future profitability",
        ],
    }
