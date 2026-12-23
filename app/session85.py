"""Descriptive session audit; no invented coverage or market availability."""
from math import isfinite, isclose


def _num(v):
    try:
        return float(v) if type(v) in (float, int) and isfinite(v) else None
    except (OverflowError, ValueError):
        return None


def review_session(state, statistics):
    p = state.get("portfolio", {})
    overall = statistics.get("overall", {})
    start, finish, deadline = map(_num, (state.get("started"), state.get("finished_at"), state.get("deadline")))
    initial, realized, balance = map(_num, (p.get("initial"), p.get("realized_net"), p.get("balance")))
    net = _num(overall.get("net"))
    open_position = p.get("position")
    entry_fee = _num(open_position.get("entry_fee")) if isinstance(open_position, dict) else 0.
    valid = statistics.get("invalid_events") == 0 and statistics.get("invalid_exits") == 0
    ledger_matches = (valid and type(p.get("trades")) is int and p["trades"] == overall.get("trades") and
                      None not in (initial, realized, balance, net, entry_fee) and
                      isclose(realized, net, abs_tol=1e-8) and
                      isclose(balance, initial + net - entry_fee, abs_tol=1e-8))
    record = state.get("recording") or {}
    return dict(paper_only=True, closed_ledger_matches=ledger_matches,
                closed_trades=overall.get("trades"), net=net,
                balance=balance, initial=initial, open_position=bool(open_position),
                status=state.get("status"), risk_halt=bool(p.get("halted")),
                lifetime_halt=bool(p.get("lifetime_halted")),
                drawdown=_num(p.get("drawdown")),
                elapsed_seconds=finish-start if start is not None and finish is not None and finish >= start else None,
                planned_seconds=deadline-start if start is not None and deadline is not None and deadline >= start else None,
                received=state.get("received"), evaluated=state.get("evaluated"),
                recording_status=record.get("status", "unknown"),
                recording_complete=record.get("complete") is True,
                recording_quotes=record.get("quotes"),
                recorded_disconnects=record.get("disconnects"),
                continuous_market_proven=False,
                note="Audit of stored account and recorded callbacks only. Unknown duration/coverage remains unknown.")
