"""Independent, explicitly paper-only research session. Never calls execution."""
from collections import Counter, deque
from contextlib import closing
from pathlib import Path
import json
import logging
import threading
import time
from typing import Literal

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from .history import connect
from .market50 import MarketFeed, discover_symbols
from .portfolio50 import Portfolio50
from .strategies50 import evaluate
from .analytics50 import analyze_trades

router = APIRouter(prefix="/autonomous")
log = logging.getLogger(__name__)
LOCK = threading.RLock()
WORKER = None
STOP = threading.Event()
ACTIVE = {"starting", "running", "closing", "reconnecting"}
MAX_AGE = 12
MAX_EVENTS = 200
ENTRY_MAX_AGE = 2.0
PENDING_TTL = 12.0
TARGET_MOVE = .003
STRESS_MULTIPLIER = 1.5


def load():
    with closing(connect()) as db:
        db.execute("CREATE TABLE IF NOT EXISTS autonomous50_runs(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        row = db.execute("SELECT payload FROM autonomous50_runs ORDER BY id DESC LIMIT 1").fetchone()
        return json.loads(row[0]) if row else {}


def save(state, event=None):
    with closing(connect()) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS autonomous50_runs(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS autonomous50_events(run_id INTEGER NOT NULL, seq INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(run_id,seq))")
        if event is not None:
            db.execute("INSERT INTO autonomous50_events VALUES (?,?,?)",
                       (state["id"], state["event_count"], json.dumps(event, allow_nan=False)))
        db.execute("INSERT OR REPLACE INTO autonomous50_runs VALUES (?,?)",
                   (state["id"], json.dumps(state, allow_nan=False)))


def new_state(minutes, now):
    return dict(id=int(now*1000), started=now, deadline=now+minutes*60,
                status="starting", minutes=minutes, close_requested=False, feed={},
                universe=0, received=0, evaluated=0, fresh=0, reasons={}, ranks=[],
                events=[], event_count=0, portfolio=Portfolio50().snapshot(), last_quote=None,
                last_position_quote=None, entry_disabled=False, paper_only=True,
                engine_version="0.50.1", pending=None, last_execution_observed=None,
                last_exit_quote=None, policy=dict(stress_multiplier=STRESS_MULTIPLIER,
                    target_move=TARGET_MOVE, pending_ttl=PENDING_TTL, entry_max_age=ENTRY_MAX_AGE))


class Session:
    def __init__(self, state, clock=time.time):
        self.state = state
        self.clock = clock
        self.portfolio = Portfolio50.restore(state["portfolio"])
        self.history = {}
        self.quotes = {}
        self.decisions = {}
        # Never carry an unfilled signal across process restart or reconnection.
        self.pending = None
        self.state["pending"] = None
        self.last_evaluate = 0
        self.last_save = 0
        self.reasons = Counter(state.get("reasons", {}))

    def checkpoint(self, event=None):
        self.state["portfolio"] = self.portfolio.snapshot()
        self.state["reasons"] = dict(self.reasons)
        save(self.state, event)
        self.last_save = self.clock()

    def event(self, event):
        self.state["events"] = (self.state["events"]+[event])[-MAX_EVENTS:]
        self.state["event_count"] = self.state.get("event_count", 0)+1
        self.checkpoint(event)

    def decision(self, q, now):
        """One evaluation per distinct symbol quote; repeated rankings reuse it."""
        cached = self.decisions.get(q.symbol)
        if cached and cached[0] == q.event_ms:
            return cached[1]
        h = list(self.history[q.symbol])
        ts = q.event_ms/1000
        if not h or h[-1][0] < ts:
            h.append((ts, float(q.bid), float(q.ask)))
        d = evaluate(h, now, max_age=MAX_AGE, sample_period=5.0,
                     fee=self.portfolio.params["fee_rate"],
                     slippage=self.portfolio.params["slippage"],
                     stress_multiplier=STRESS_MULTIPLIER, target_move=TARGET_MOVE)
        self.decisions[q.symbol] = (q.event_ms, d)
        self.state["evaluated"] += 1
        self.reasons[d.reason] += 1
        return d

    def clear_pending(self, reason=None):
        if self.pending and reason:
            self.reasons[reason] += 1
        self.pending = None
        self.state["pending"] = None

    def entry_ok(self, q, d, now):
        if not 0 <= now-q.event_ms/1000 <= ENTRY_MAX_AGE:
            self.reasons["entry_quote_age"] += 1
            return False
        qty = q.ask_qty if d.side == "LONG" else q.bid_qty
        price = q.ask if d.side == "LONG" else q.bid
        if qty*price < self.portfolio.params["max_notional"]:
            self.reasons["low_top_liquidity"] += 1
            return False
        return True

    def execute_pending(self, q, now):
        pending = self.pending
        if not pending:
            return
        if now > pending["expires_at"]:
            self.clear_pending("pending_expired")
            return
        if q.symbol != pending["symbol"]:
            return
        ts = q.event_ms/1000
        # Market timestamp AND actual observed order must follow the decision/exit.
        if (ts <= pending["signal_quote_time"] or ts < pending["decision_at"]
                or (self.state.get("last_exit_quote") is not None and
                    ts <= self.state["last_exit_quote"])):
            self.reasons["pre_decision_quote"] += 1
            return
        if (self.state.get("last_execution_observed") is not None and
                now < self.state["last_execution_observed"]):
            self.clear_pending("clock_regression")
            return
        d = self.decision(q, now)
        if (d.side != pending["side"] or d.strategy != pending["strategy"]):
            self.clear_pending("signal_changed")
            return
        fill_now = self.clock()
        if (fill_now < now or fill_now > pending["expires_at"] or
                fill_now >= self.state["deadline"] or STOP.is_set() or
                self.state["close_requested"] or not self.entry_ok(q, d, fill_now)):
            self.clear_pending("confirmation_rejected")
            return
        e = self.portfolio.open(q.symbol, d.side, float(q.bid), float(q.ask),
                                ts, fill_now, strategy=d.strategy, target_pct=TARGET_MOVE)
        self.clear_pending()
        if e:
            self.state["last_position_quote"] = ts
            self.state["last_execution_observed"] = fill_now
            e.update(quote_time=ts, observed_at=fill_now, decision_at=pending["decision_at"],
                     signal_quote_time=pending["signal_quote_time"],
                     heuristic_score=d.score, modeled_cost=d.cost,
                     stressed_cost=d.stressed_cost)
            self.event(e)
        else:
            self.reasons[str(self.portfolio.last_reason)] += 1

    def quote(self, q):
        with LOCK:
            if self.state.get("shutdown") or self.state["status"] == "done":
                return
            now = self.clock()
            ts = q.event_ms/1000
            if not 0 <= now-ts <= MAX_AGE:
                self.reasons["stale_quote"] += 1
                return
            old = self.quotes.get(q.symbol)
            if old and q.event_ms <= old.event_ms:
                self.reasons["out_of_order_quote"] += 1
                return
            self.state["received"] += 1
            self.state["last_quote"] = max(ts, self.state.get("last_quote") or ts)
            self.quotes[q.symbol] = q
            h = self.history.setdefault(q.symbol, deque(maxlen=150))
            if not h or ts-h[-1][0] >= 3:
                h.append((ts, float(q.bid), float(q.ask)))
            closing_only = (self.state.get("shutdown") or self.state["close_requested"] or STOP.is_set()
                            or now >= self.state["deadline"])
            if closing_only:
                self.clear_pending("pending_cancelled")
                self.state["close_requested"] = True
                self.state["status"] = "closing"
            position = self.portfolio.position
            if position and position["symbol"] == q.symbol:
                # After a restart/reconnect never close against an already accounted quote.
                if (ts > position["last_ts"] and
                        (self.state.get("last_execution_observed") is None or
                         now >= self.state["last_execution_observed"])):
                    self.state["last_position_quote"] = ts
                    e = self.portfolio.mark(q.symbol, float(q.bid), float(q.ask), ts, now, force=closing_only)
                    if e:
                        self.state["last_exit_quote"] = ts
                        self.state["last_execution_observed"] = now
                        e.update(quote_time=ts, observed_at=now)
                        self.clear_pending()
                        self.event(e)
                        self.history[q.symbol].clear()
                        self.decisions.pop(q.symbol, None)
                        self.last_evaluate = now
                else:
                    self.reasons["position_quote_order"] += 1
            if closing_only and not self.portfolio.position:
                self.state["status"] = "done"
                self.checkpoint()
                STOP.set()
                return
            if not position and not closing_only and not self.portfolio.halted:
                self.execute_pending(q, now)
            if now-self.last_evaluate >= 1:
                self.rank(now, allow_entry=not closing_only)
            if now-self.last_save >= 3:
                self.checkpoint()

    def rank(self, now, allow_entry):
        self.last_evaluate = now
        ranked = []
        fresh = 0
        for symbol, q in self.quotes.items():
            if not 0 <= now-q.event_ms/1000 <= MAX_AGE:
                continue
            fresh += 1
            d = self.decision(q, now)
            if d.side != "HOLD":
                ranked.append((d.score, symbol, d, q))
        ranked.sort(key=lambda x: (-x[0], x[1]))
        self.state["fresh"] = fresh
        self.state["ranks"] = [dict(symbol=s, side=d.side, strategy=d.strategy,
                                   score=d.score, cost=d.cost, stressed_cost=d.stressed_cost,
                                   gross_move=d.gross_move, reason=d.reason)
                               for _, s, d, _ in ranked[:10]]
        if self.pending and now > self.pending["expires_at"]:
            self.clear_pending("pending_expired")
        if (not allow_entry or self.portfolio.position or self.portfolio.halted
                or self.state.get("shutdown")):
            self.clear_pending("pending_cancelled")
            return
        if self.pending:
            return
        # The ranking selects a candidate, not a fill. Only its NEXT quote can execute.
        for _, symbol, d, q in ranked:
            decision_now = self.clock()
            if (decision_now < now or decision_now >= self.state["deadline"] or
                    STOP.is_set() or self.state["close_requested"]):
                return
            if not self.entry_ok(q, d, decision_now):
                continue
            self.pending = dict(symbol=symbol, side=d.side, strategy=d.strategy,
                                decision_at=decision_now, signal_quote_time=q.event_ms/1000,
                                expires_at=decision_now+PENDING_TTL, score=d.score,
                                stressed_cost=d.stressed_cost)
            self.state["pending"] = dict(self.pending)
            self.reasons["pending_selected"] += 1
            break

    def feed_status(self, info):
        with LOCK:
            old = self.state["feed"].get("state")
            self.state["feed"] = dict(info)
            # Drop all quote/momentum windows on disconnect, keep the portfolio.
            # Feed status carries the authoritative connection flag.
            if info.get("state") not in {"connected", "running", "streaming"}:
                self.history.clear()
                self.quotes.clear()
                self.decisions.clear()
                self.clear_pending("pending_disconnected")
                self.state["fresh"] = 0
                self.state["ranks"] = []
            if old != info.get("state") or self.clock()-self.last_save >= 3:
                self.checkpoint()


def run(state):
    session = Session(state)
    try:
        symbols = discover_symbols()
        with LOCK:
            # A delisted position has no fabricated exit: retain it for review.
            position = session.portfolio.position
            if position and position["symbol"] not in symbols:
                raise RuntimeError("position_not_in_universe")
            state["universe"] = len(symbols)
            state["status"] = "closing" if state["close_requested"] else "running"
            session.checkpoint()
        # Watchdog makes expiry/stop effective even when no quotes arrive.
        feed_stop = threading.Event()
        def watchdog():
            while not feed_stop.wait(.5):
                with LOCK:
                    if state.get("shutdown"):
                        feed_stop.set()
                        return
                    if STOP.is_set() or time.time() >= state["deadline"]:
                        state["close_requested"] = True
                        session.clear_pending("pending_cancelled")
                        if not session.portfolio.position:
                            state["status"] = "done"
                            session.checkpoint()
                            feed_stop.set()
                        elif state["status"] != "closing":
                            state["status"] = "closing"
                            session.checkpoint()
        watcher = threading.Thread(target=watchdog, daemon=True)
        watcher.start()
        try:
            MarketFeed(symbols, feed_stop, session.quote, session.feed_status).run()
        finally:
            feed_stop.set()
            watcher.join(2)
        with LOCK:
            if state["status"] != "done":
                state["status"] = "interrupted"
            session.checkpoint()
    except Exception as exc:
        log.exception("Autonomous paper session failed")
        with LOCK:
            state["status"] = "error"
            state["error"] = type(exc).__name__
            session.checkpoint()


CURRENT = None


def shutdown():
    with LOCK:
        if CURRENT and WORKER and WORKER.is_alive():
            CURRENT["shutdown"] = True
            CURRENT["close_requested"] = True
            STOP.set()
    if WORKER and WORKER.is_alive():
        WORKER.join(3)


@router.get("")
def page():
    return FileResponse(Path(__file__).with_name("autonomous50.html"))


@router.get("/status")
def status():
    with LOCK:
        state = load()
        if state and state["status"] in ACTIVE and not (WORKER and WORKER.is_alive()):
            state["status"] = "interrupted"
            state["pending"] = None
        if state:
            state["position_quote_stale"] = (state.get("feed",{}).get("state") not in {"connected","streaming"}
                                             or not (WORKER and WORKER.is_alive())
                                             or state.get("last_position_quote") is None
                                             or time.time()-state["last_position_quote"] > MAX_AGE)
            state["worker_alive"] = bool(WORKER and WORKER.is_alive())
        return state


def session_analytics(state):
    params = state.get("portfolio", {}).get("params", {})
    with closing(connect()) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous50_events'").fetchone():
            rows = db.execute("SELECT payload FROM autonomous50_events WHERE run_id=? ORDER BY seq", (state["id"],))
            return analyze_trades((json.loads(row[0]) for row in rows),
                                  fee_rate=params.get("fee_rate", .0005),
                                  slippage=params.get("slippage", .0002))
    return analyze_trades([], fee_rate=params.get("fee_rate", .0005),
                          slippage=params.get("slippage", .0002))


@router.get("/analytics")
def analytics():
    with LOCK:
        state = status()
        if not state:
            return {}
        return dict(run_id=state["id"], statistics=session_analytics(state))


@router.get("/export")
def export():
    with LOCK:
        state = status()
        if not state:
            raise HTTPException(404, "No session")
        with closing(connect()) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous50_events'").fetchone():
                events = db.execute("SELECT payload FROM autonomous50_events WHERE run_id=? ORDER BY seq DESC LIMIT 5000", (state["id"],)).fetchall()
                state["events"] = [json.loads(r[0]) for r in reversed(events)]
        state["export_truncated"] = state.get("event_count", 0)>len(state["events"])
        state["statistics"] = session_analytics(state)
        return JSONResponse(state, headers={"Content-Disposition": "attachment; filename=autonomous50-report.json"})


@router.post("/control")
def control(action: Literal["start", "stop", "recover"], minutes: int=30,
            x_autonomous: str=Header(default="")):
    global WORKER, CURRENT
    if minutes not in (30, 60, 180, 1440):
        raise HTTPException(422, "Unsupported duration")
    if x_autonomous != "paper-only":
        raise HTTPException(400, "Paper-only confirmation required")
    with LOCK:
        previous = load()
        if action == "stop":
            STOP.set()
            if CURRENT and WORKER and WORKER.is_alive():
                CURRENT["close_requested"] = True
                save(CURRENT)
            return status()
        if WORKER and WORKER.is_alive():
            raise HTTPException(409, "Session active")
        if action == "recover":
            if not previous or not previous["portfolio"].get("position"):
                raise HTTPException(409, "No unresolved position")
            state = previous
            state.update(status="starting", close_requested=True, shutdown=False, error=None, feed={}, fresh=0, ranks=[], pending=None)
        else:
            if previous and previous["portfolio"].get("position"):
                raise HTTPException(409, "Recover existing position first")
            state = new_state(minutes, time.time())
        STOP.clear()
        CURRENT = state
        save(state)
        WORKER = threading.Thread(target=run, args=(state,), daemon=True)
        WORKER.start()
        return status()
