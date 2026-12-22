"""Persistent, isolated paper career derived from committed session journals.

There is no deposit, reset, or transfer operation. The account is rooted at
50 virtual USDT. All progress uses recorded realized net P&L (not mark-to-
market gains). A new session can continue only a flat, finalized account;
the journal remains the authority and is never changed by this module.
"""
from __future__ import annotations

from contextlib import closing
import json
import math
import sqlite3

from .history import connect

INITIAL = 50.0
LIFETIME_DRAWDOWN = 0.10
MAX_NOTIONAL = 25.0
LEVELS = (
    (1, "Новичок", 0),
    (2, "Ученик", 10),
    (3, "Трейдер", 25),
    (4, "Профессионал", 50),
    (5, "Эксперт", 100),
    (6, "Мастер", 250),
    (7, "Легенда", 500),
    (8, "Элита", 1000),
)
FINAL = {"done", "interrupted", "error"}
ACTIVE = {"starting", "running", "closing", "reconnecting"}


class CareerBlocked(ValueError):
    """Career cannot safely continue from the stored journal."""


def _finite(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise CareerBlocked("invalid_career_journal")
    return float(value)


def _equal(a, b):
    return math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-8)


def _level(profit):
    return max((level for level, _, target in LEVELS if profit >= target - 1e-9),
               default=1)


def _level_info(level):
    n, name, profit = LEVELS[level - 1]
    return dict(level=n, name=name, profit=profit, balance=INITIAL + profit)


def _exists(db, table):
    return bool(db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone())


def _progress(db):
    closed = balance = equity = peak = realized_peak = INITIAL
    drawdown = fees = 0.0
    trades = wins = sessions = 0
    safe_seconds = 0.0
    history = []
    latest = None
    lifetime_halted = False
    if _exists(db, "autonomous50_runs"):
        for run_id, payload in db.execute(
                "SELECT id,payload FROM autonomous50_runs ORDER BY id"):
            state = json.loads(payload)
            if not isinstance(state, dict):
                raise CareerBlocked("invalid_career_journal")
            if state.get("mode") != "career":
                continue
            if (state.get("id") != run_id or state.get("paper_only") is not True
                    or state.get("status") not in FINAL | ACTIVE):
                raise CareerBlocked("invalid_career_journal")
            # New career sessions must never bypass an unresolved/active or
            # lifetime-halted previous one, even if experiments ran between.
            if latest and (latest["position"] or latest["status"] not in FINAL
                           or lifetime_halted):
                raise CareerBlocked("invalid_career_chain")
            p = state["portfolio"]
            initial = _finite(p["initial"])
            if not _equal(initial, closed) or initial <= 0:
                raise CareerBlocked("invalid_career_chain")
            if (_finite(p["params"]["max_notional"]) <= 0
                    or p["params"]["max_notional"] > MAX_NOTIONAL + 1e-9):
                raise CareerBlocked("invalid_career_journal")
            run_net = _finite(p["realized_net"])
            balance, equity = _finite(p["balance"]), _finite(p["equity"])
            run_peak = _finite(p["peak_equity"])
            run_drawdown = _finite(p["drawdown"])
            run_fees = _finite(p["fees"])
            count = p["trades"]
            position = p["position"]
            if (run_peak + 1e-8 < max(peak, equity, initial)
                    or run_drawdown < 0 or run_fees < 0
                    or type(count) is not int or count < 0
                    or type(p["halted"]) is not bool
                    or (position is not None and not isinstance(position, dict))):
                raise CareerBlocked("invalid_career_journal")
            if position is not None:
                entry_fee = _finite(position["entry_fee"])
                if (not 0 <= entry_fee <= run_fees + 1e-8
                        or not 0 < _finite(position["notional"]) <= MAX_NOTIONAL + 1e-9
                        or not _equal(balance, initial + run_net - entry_fee)
                        or state["status"] == "done"):
                    raise CareerBlocked("invalid_career_journal")
            elif not (_equal(balance, initial + run_net) and _equal(balance, equity)):
                raise CareerBlocked("invalid_career_journal")
            # Reconcile the immutable event journal. No achievements are
            # inferred from stale UI excerpts or from unrealized P&L.
            event_count = state.get("event_count")
            if type(event_count) is not int or event_count < 0:
                raise CareerBlocked("invalid_career_journal")
            seen = exits = entries = 0
            exit_net = 0.0
            ledger_balance = initial
            waiting = None
            if _exists(db, "autonomous50_events"):
                rows = db.execute(
                    "SELECT seq,payload FROM autonomous50_events "
                    "WHERE run_id=? ORDER BY seq", (run_id,))
                for seq, raw in rows:
                    e = json.loads(raw)
                    seen += 1
                    if seq != seen or not isinstance(e, dict):
                        raise CareerBlocked("invalid_career_journal")
                    if e.get("event") == "entry":
                        if waiting is not None:
                            raise CareerBlocked("invalid_career_journal")
                        waiting = (e["symbol"], e["side"])
                        entries += 1
                    elif e.get("event") == "exit":
                        if waiting != (e["symbol"], e["side"]):
                            raise CareerBlocked("invalid_career_journal")
                        waiting = None
                        net = _finite(e["net"])
                        exit_net += net
                        ledger_balance += net
                        if not _equal(_finite(e["balance"]), ledger_balance):
                            raise CareerBlocked("invalid_career_journal")
                        exits += 1
                        wins += int(net > 0)
                        realized_peak = max(realized_peak, ledger_balance)
                    else:
                        raise CareerBlocked("invalid_career_journal")
            if (seen != event_count or exits != count
                    or entries != exits + int(position is not None)
                    or not _equal(exit_net, run_net)
                    or (position is not None and waiting != (position["symbol"], position["side"]))):
                raise CareerBlocked("invalid_career_journal")
            closed = initial + run_net
            peak = max(peak, run_peak)
            drawdown = max(drawdown, run_drawdown, peak - equity)
            lifetime_halted |= (bool(p.get("lifetime_halted", False))
                                or run_drawdown >= run_peak * LIFETIME_DRAWDOWN - 1e-9
                                or equity <= run_peak * (1 - LIFETIME_DRAWDOWN) + 1e-9)
            fees += run_fees
            trades += count
            sessions += 1
            # This achievement is accumulated observed time in completed,
            # non-halted sessions without reported reconnects, not uptime.
            if (state["status"] == "done" and not p["halted"]
                    and state.get("feed", {}).get("reconnects") == 0
                    and state.get("last_quote") is not None):
                start = _finite(state["started"])
                stop = min(_finite(state["deadline"]), _finite(state["last_quote"]))
                safe_seconds += max(0.0, stop - start)
            latest = dict(run_id=run_id, status=state["status"], position=position is not None)
            if position is None and state["status"] in FINAL:
                history.append(dict(run_id=run_id, started=_finite(state["started"]),
                                    balance=closed, equity=equity, net=run_net, trades=count,
                                    status=state["status"]))
                history = history[-200:]
    profit = closed - INITIAL
    level = _level(profit)
    highest = _level(realized_peak - INITIAL)
    next_level = _level_info(level + 1) if level < len(LEVELS) else None
    current_target = LEVELS[level - 1][2]
    progress = (min(1.0, max(0.0, (profit - current_target) /
                              (next_level["profit"] - current_target)))
                if next_level else 1.0)
    achievements = [
        ("first_win", "Первая победа", "Первая прибыльная закрытая сделка", wins > 0),
        ("first_10", "Первые $10", "Достичь +10 USDT чистой прибыли", highest >= 2),
        ("hundred_trades", "Сотня сделок", "100 закрытых сделок", trades >= 100),
        ("discipline", "Дисциплина", "24 накопленных часа завершённых сессий без срабатывания защитного лимита и переподключений", safe_seconds >= 86400),
        ("first_100", "Первый рубеж", "Достичь баланса 100 USDT", highest >= 4),
    ]
    blocked = None
    if latest and latest["position"]:
        blocked = "recover_position"
    elif latest and latest["status"] not in FINAL:
        blocked = "active_session"
    elif lifetime_halted or closed <= 0:
        blocked = "lifetime_risk_halt"
    return dict(initial=INITIAL, balance=balance, equity=equity, closed_balance=closed,
                realized_net=profit, peak_equity=peak, drawdown=drawdown,
                realized_peak=realized_peak, fees=fees, trades=trades, wins=wins,
                sessions=sessions, latest=latest, level=level,
                level_name=LEVELS[level - 1][1], highest_level=highest,
                next_level=next_level, progress=progress,
                achievements=[dict(id=i, name=n, description=d, unlocked=u)
                              for i,n,d,u in achievements],
                history=history, discipline_seconds=safe_seconds,
                can_start=blocked is None, blocked_reason=blocked,
                lifetime_halted=lifetime_halted)


def career_summary(db: sqlite3.Connection | None = None):
    """Read a consistent snapshot of the paper career, fail closed on damage."""
    if db is None:
        with closing(connect()) as conn:
            return career_summary(conn)
    own_transaction = not db.in_transaction
    if own_transaction:
        db.execute("BEGIN")
    try:
        return _progress(db)
    except CareerBlocked:
        raise
    except (TypeError, KeyError, ValueError, OverflowError, sqlite3.Error) as exc:
        raise CareerBlocked("invalid_career_journal") from exc
    finally:
        if own_transaction:
            db.rollback()


def career_seed(db: sqlite3.Connection | None = None):
    """Seed the next flat career session; never reset an existing account."""
    summary = career_summary(db)
    if not summary["can_start"]:
        raise CareerBlocked(summary["blocked_reason"])
    capital = summary["closed_balance"]
    return dict(capital=capital, peak_equity=summary["peak_equity"],
                max_notional=min(MAX_NOTIONAL, capital), drawdown=summary["drawdown"])
