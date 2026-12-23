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
from .career55 import career_seed, career_summary, CareerBlocked
from .policy55 import classify_regime, apply_policy, evaluate_history
from .record55 import Recorder, RecordingError, list_recordings, compare, benchmark
from .entry60 import research_entry
from .diagnostics60 import diagnose_exits, diagnose_hours
from .execution85 import scenario
from .lab85 import run_lab
from .session85 import review_session
from . import release100 as release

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


def new_state(minutes, now, *, mode="experiment", adaptive_enabled=False, evidence=None, research_enabled=False):
    if type(research_enabled) is not bool or (research_enabled and (mode not in {"experiment", "replay"} or not adaptive_enabled)):
        raise ValueError("Research policy is experimental only and requires adaptive filter")
    return dict(id=int(now*1000), started=now, deadline=now+minutes*60,
                status="starting", minutes=minutes, close_requested=False, feed={},
                universe=0, received=0, evaluated=0, fresh=0, reasons={}, ranks=[],
                events=[], event_count=0, portfolio=Portfolio50().snapshot(), last_quote=None,
                last_position_quote=None, entry_disabled=False, paper_only=True,
                engine_version="1.0.0", mode=mode, adaptive_enabled=adaptive_enabled,
                research_enabled=research_enabled,
                policy_mode="research" if research_enabled else ("adaptive" if adaptive_enabled else "baseline"),
                evidence=evidence or {}, regime_counts={},
                pending=None, last_execution_observed=None,
                last_exit_quote=None, policy=dict(stress_multiplier=STRESS_MULTIPLIER,
                    target_move=TARGET_MOVE, pending_ttl=PENDING_TTL, entry_max_age=ENTRY_MAX_AGE))


class Session:
    def __init__(self, state, clock=time.time, *, persist=None, stop_event=None, replay=False):
        self.state = state
        self.clock = clock
        self.persist = persist or save
        self.stop_event = STOP if stop_event is None else stop_event
        self.replay = replay
        self.execution_scenario = scenario(state.get("execution_scenario", "standard"))
        if self.execution_scenario.name != "standard" and (not replay or state.get("mode") != "replay"):
            raise ValueError("Nonstandard execution is replay only")
        self.research_enabled = state.get("research_enabled", False)
        if self.research_enabled and (state.get("mode") not in {"experiment", "replay"} or not state.get("adaptive_enabled")):
            raise ValueError("Invalid research session")
        self.plans = {}
        self.regimes = {}
        self.regime_counts = Counter(state.get("regime_counts", {}))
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
        self.state["regime_counts"] = dict(self.regime_counts)
        self.persist(self.state, event)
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
        regime = classify_regime(h, now, sample_period=5.0)
        self.regimes[q.symbol] = regime
        self.regime_counts[regime.name] += 1
        if self.state.get("adaptive_enabled"):
            d = apply_policy(d, regime, self.state.get("evidence"))
        if self.research_enabled:
            self.plans.pop(q.symbol, None)
            if d.side != "HOLD":
                plan = research_entry(d, h, now, fee=self.portfolio.params["fee_rate"],
                                      slippage=self.portfolio.params["slippage"],
                                      stress_multiplier=STRESS_MULTIPLIER, sample_period=5., max_age=MAX_AGE)
                d = plan.decision
                if d.side != "HOLD":
                    self.plans[q.symbol] = plan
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
        if qty*price < self.portfolio.params["max_notional"] * self.execution_scenario.liquidity_multiple:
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
        # Fixed additional entry delay only in a replay stress scenario.
        if now < pending["decision_at"] + self.execution_scenario.entry_delay:
            self.reasons["scenario_entry_delay"] += 1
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
                fill_now >= self.state["deadline"] or self.stop_event.is_set() or
                self.state["close_requested"] or not self.entry_ok(q, d, fill_now)):
            self.clear_pending("confirmation_rejected")
            return
        kwargs = {"target_pct": TARGET_MOVE}
        plan = self.plans.get(q.symbol)
        if self.research_enabled:
            if plan is None or plan.stop_pct is None or plan.target_pct is None:
                self.clear_pending("research_plan_missing")
                return
            kwargs = {"target_pct": plan.target_pct, "stop_pct": plan.stop_pct,
                      "exit_policy": "research"}
        e = self.portfolio.open(q.symbol, d.side, float(q.bid), float(q.ask),
                                ts, fill_now, strategy=d.strategy, **kwargs)
        self.clear_pending()
        if e:
            self.state["last_position_quote"] = ts
            self.state["last_execution_observed"] = fill_now
            regime = getattr(self.regimes.get(q.symbol), "name", "unknown")
            self.portfolio.position["entry_regime"] = regime
            e.update(entry_regime=regime, quote_time=ts, observed_at=fill_now, decision_at=pending["decision_at"],
                     signal_quote_time=pending["signal_quote_time"],
                     heuristic_score=d.score, modeled_cost=d.cost,
                     stressed_cost=d.stressed_cost)
            if self.research_enabled and plan is not None:
                e.update(research_volatility=plan.volatility, research_reward_cost_ratio=plan.reward_cost_ratio)
            self.event(e)
        else:
            self.reasons[str(self.portfolio.last_reason)] += 1

    def quote(self, q, observed_at=None):
        with LOCK:
            if self.state.get("shutdown") or self.state["status"] == "done":
                return
            now = self.clock() if observed_at is None else observed_at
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
            closing_only = (self.state.get("shutdown") or self.state["close_requested"] or self.stop_event.is_set()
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
                        self.plans.pop(q.symbol, None)
                        self.last_evaluate = now
                else:
                    self.reasons["position_quote_order"] += 1
            if closing_only and not self.portfolio.position:
                self.state["status"] = "done"
                self.state["finished_at"] = now
                self.checkpoint()
                self.stop_event.set()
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
                                   gross_move=d.gross_move, reason=d.reason,
                                   regime=getattr(self.regimes.get(s), "name", "unknown"))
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
                    self.stop_event.is_set() or self.state["close_requested"]):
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

    def feed_status(self, info, observed_at=None):
        with LOCK:
            old = self.state["feed"].get("state")
            self.state["feed"] = dict(info)
            # Drop all quote/momentum windows on disconnect, keep the portfolio.
            # Feed status carries the authoritative connection flag.
            if info.get("state") not in {"connected", "running", "streaming"}:
                self.history.clear()
                self.quotes.clear()
                self.decisions.clear()
                self.plans.clear()
                self.regimes.clear()
                self.clear_pending("pending_disconnected")
                self.state["fresh"] = 0
                self.state["ranks"] = []
            if old != info.get("state") or self.clock()-self.last_save >= 3:
                self.checkpoint()


def run(state):
    global RECORDER
    session = Session(state)
    recorder = None
    try:
        symbols = discover_symbols()
        with LOCK:
            # A delisted position has no fabricated exit: retain it for review.
            position = session.portfolio.position
            if position and position["symbol"] not in symbols:
                raise RuntimeError("position_not_in_universe")
            state["universe"] = len(symbols)
            if state.get("record_market") and not state["close_requested"]:
                try:
                    recorder = Recorder(state)
                    RECORDER = recorder
                    state["recording"] = recorder.summary()
                except (OSError, ValueError, RuntimeError, RecordingError):
                    recorder = None
                    state["recording"] = {"status": "unavailable"}
            state["status"] = "closing" if state["close_requested"] else "running"
            session.checkpoint()
        recording_failed = False
        def recording_call(method, *args):
            nonlocal recording_failed
            if recorder is not None and not recording_failed:
                try:
                    getattr(recorder, method)(*args)
                except Exception:
                    log.exception("Market recording failed")
                    recording_failed = True
                    state["recording"] = {"status": "failed"}
        def on_quote(q):
            with LOCK:
                now = time.time()
                recording_call("quote", q, now)
                session.quote(q, observed_at=now)
        def on_feed(info):
            with LOCK:
                now = time.time()
                recording_call("feed", info, now)
                session.feed_status(info, observed_at=now)
        # Watchdog makes expiry/stop effective even when no quotes arrive.
        feed_stop = threading.Event()
        def watchdog():
            while not feed_stop.wait(.5):
                with LOCK:
                    if state.get("shutdown"):
                        feed_stop.set()
                        return
                    if STOP.is_set() or time.time() >= state["deadline"]:
                        if recorder and not state["close_requested"]:
                            recording_call("stop", time.time())
                        state["close_requested"] = True
                        session.clear_pending("pending_cancelled")
                        if not session.portfolio.position:
                            state["status"] = "done"
                            state["finished_at"] = time.time()
                            session.checkpoint()
                            feed_stop.set()
                        elif state["status"] != "closing":
                            state["status"] = "closing"
                            session.checkpoint()
        watcher = threading.Thread(target=watchdog, daemon=True)
        watcher.start()
        try:
            MarketFeed(symbols, feed_stop, on_quote, on_feed).run()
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
    finally:
        with LOCK:
            if recorder:
                try:
                    recorder.finish(state["status"], time.time())
                    state["recording"] = recorder.summary()
                except Exception:
                    log.exception("Market recording finalization failed")
                    state["recording"] = {"status": "failed"}
                session.checkpoint()
            RECORDER = None


CURRENT = None
RECORDER = None


def shutdown():
    with LOCK:
        if CURRENT and WORKER and WORKER.is_alive():
            if RECORDER:
                try: RECORDER.stop(time.time())
                except Exception: log.exception("Recording stop marker failed")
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
            save(state)
        if state:
            state["position_quote_stale"] = (state.get("feed",{}).get("state") not in {"connected","streaming"}
                                             or not (WORKER and WORKER.is_alive())
                                             or state.get("last_position_quote") is None
                                             or time.time()-state["last_position_quote"] > MAX_AGE)
            state["worker_alive"] = bool(WORKER and WORKER.is_alive())
            if RECORDER and state["worker_alive"]:
                state["recording"] = RECORDER.summary()
        return state


def session_analytics(state):
    params = state.get("portfolio", {}).get("params", {})
    with closing(connect()) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous50_events'").fetchone():
            rows = db.execute("SELECT payload FROM autonomous50_events WHERE run_id=? ORDER BY seq", (state["id"],))
            stats = analyze_trades((json.loads(row[0]) for row in rows),
                                   fee_rate=params.get("fee_rate", .0005),
                                   slippage=params.get("slippage", .0002))
            rows = db.execute("SELECT payload FROM autonomous50_events WHERE run_id=? ORDER BY seq", (state["id"],))
            stats["exit_diagnostics"] = diagnose_exits(json.loads(row[0]) for row in rows)
            rows = db.execute("SELECT payload FROM autonomous50_events WHERE run_id=? ORDER BY seq", (state["id"],))
            stats["hourly_exits"] = diagnose_hours((json.loads(row[0]) for row in rows), state.get("started"))
            stats["session_audit"] = review_session(state, stats)
            return stats
    stats = analyze_trades([], fee_rate=params.get("fee_rate", .0005),
                          slippage=params.get("slippage", .0002))
    stats["exit_diagnostics"] = diagnose_exits([])
    stats["hourly_exits"] = diagnose_hours([], state.get("started"))
    stats["session_audit"] = review_session(state, stats)
    return stats


@router.get("/analytics")
def analytics():
    with LOCK:
        state = status()
        if not state:
            return {}
        return dict(run_id=state["id"], statistics=session_analytics(state))


def _report(state):
    with closing(connect()) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous50_events'").fetchone():
            events = db.execute("SELECT payload FROM autonomous50_events WHERE run_id=? ORDER BY seq DESC LIMIT 5000", (state["id"],)).fetchall()
            state["events"] = [json.loads(r[0]) for r in reversed(events)]
    state["export_truncated"] = state.get("event_count", 0)>len(state["events"])
    state["statistics"] = session_analytics(state)
    return JSONResponse(state, headers={"Content-Disposition": "attachment; filename=autonomous50-report.json"})


@router.get("/export")
def export():
    with LOCK:
        state = status()
        if not state:
            raise HTTPException(404, "No session")
        return _report(state)


@router.get("/runs")
def recent_runs():
    with LOCK, closing(connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous50_runs'").fetchone():
            return []
        result = []
        for (payload,) in db.execute("SELECT payload FROM autonomous50_runs ORDER BY id DESC LIMIT 50"):
            s = json.loads(payload)
            p = s.get("portfolio", {})
            result.append(dict(id=s["id"], started=s["started"], status=s.get("status"),
                               engine_version=s.get("engine_version"), mode=s.get("mode", "experiment"),
                               policy_mode=s.get("policy_mode", "baseline"), lab_report_id=s.get("lab_report_id"), trades=p.get("trades", 0),
                               net=p.get("realized_net"), balance=p.get("balance"),
                               has_position=bool(p.get("position"))))
        return result


@router.get("/runs/{run_id}/export")
def historical_export(run_id: int):
    with LOCK:
        current = status()
        if current.get("id") == run_id:
            return _report(current)
        with closing(connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous50_runs'").fetchone():
                raise HTTPException(404, "No session")
            row = db.execute("SELECT payload FROM autonomous50_runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise HTTPException(404, "No session")
        return _report(json.loads(row[0]))


def research_evidence(as_of):
    """Use bounded full journals from earlier completed baseline experiments."""
    runs = []
    with closing(connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous50_runs'").fetchone():
            return evaluate_history([], as_of=as_of)
        has_events = db.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous50_events'").fetchone()
        if not has_events:
            return evaluate_history([], as_of=as_of)
        for (payload,) in db.execute("SELECT payload FROM autonomous50_runs ORDER BY id DESC LIMIT 40"):
            state = json.loads(payload)
            if (state.get("mode") != "experiment" or state.get("policy_mode") != "baseline"
                    or state.get("status") != "done" or not 0 <= state.get("event_count", -1) <= 5000):
                continue
            state["events"] = [json.loads(row[0]) for row in db.execute(
                "SELECT payload FROM autonomous50_events WHERE run_id=? ORDER BY seq LIMIT 5001", (state["id"],))]
            runs.append(state)
    return evaluate_history(runs, as_of=as_of)


@router.get("/career")
def career():
    with LOCK:
        status()  # reconcile interrupted state after process restart
        try:
            return career_summary()
        except CareerBlocked as exc:
            raise HTTPException(409, str(exc)) from exc


@router.get("/research")
def research():
    with LOCK:
        return research_evidence(time.time())


@router.get("/recordings")
def recordings():
    try:
        return list_recordings()
    except (OSError, RecordingError) as exc:
        raise HTTPException(422, str(exc)) from exc


# At most one bounded replay at a time, with no network or writes to the live journal.
REPLAY_LOCK = threading.Lock()


@router.post("/replay/{record_id}")
def replay_market(record_id: int, include_research: bool=False, x_autonomous: str=Header(default="")):
    if x_autonomous != "paper-only":
        raise HTTPException(400, "Paper-only confirmation required")
    if not REPLAY_LOCK.acquire(blocking=False):
        raise HTTPException(409, "Replay already running")
    try:
        with LOCK:
            if WORKER and WORKER.is_alive():
                raise HTTPException(409, "Stop the live paper session before replay")
        return compare(record_id, include_research=include_research)
    except RecordingError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        REPLAY_LOCK.release()


@router.post("/benchmark")
def benchmark_market(record_ids: list[int], x_autonomous: str=Header(default="")):
    if x_autonomous != "paper-only":
        raise HTTPException(400, "Paper-only confirmation required")
    if not 1 <= len(record_ids) <= 3 or len(set(record_ids)) != len(record_ids):
        raise HTTPException(422, "Select 1–3 distinct recordings")
    if not REPLAY_LOCK.acquire(blocking=False):
        raise HTTPException(409, "Replay already running")
    try:
        with LOCK:
            if WORKER and WORKER.is_alive():
                raise HTTPException(409, "Stop the live paper session before replay")
        return benchmark(record_ids)
    except RecordingError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        REPLAY_LOCK.release()


@router.get("/lab")
def laboratory_page():
    return FileResponse(Path(__file__).with_name("lab85.html"))


@router.post("/lab/run")
def laboratory(request: dict, x_autonomous: str=Header(default="")):
    if x_autonomous != "paper-only":
        raise HTTPException(400, "Paper-only confirmation required")
    if set(request) != {"train_ids", "validation_ids"}:
        raise HTTPException(422, "Expected train_ids and validation_ids")
    if not REPLAY_LOCK.acquire(blocking=False):
        raise HTTPException(409, "Replay already running")
    try:
        with LOCK:
            if WORKER and WORKER.is_alive():
                raise HTTPException(409, "Stop the live paper session before research")
        report = run_lab(request["train_ids"], request["validation_ids"])
        try:
            rid = release.store_report(report)
            return dict(report, saved_report_id=rid, saved=True)
        except release.ReleaseError as exc:
            return dict(report, saved=False, storage_reason=str(exc))
    except RecordingError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        REPLAY_LOCK.release()


@router.get("/readiness")
def readiness_page():
    return FileResponse(Path(__file__).with_name("readiness100.html"))


@router.get("/lab/reports")
def laboratory_reports():
    return release.summaries()


@router.get("/lab/reports/{report_id}")
def laboratory_report(report_id: str):
    try:
        return JSONResponse(release.get_report(report_id), headers={"Content-Disposition": "attachment; filename=quant-ai-lab-report.json"})
    except release.ReleaseError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/readiness/{report_id}")
def readiness_report(report_id: str):
    with LOCK:
        try:
            report = release.get_report(report_id)
        except release.ReleaseError as exc:
            raise HTTPException(404, str(exc)) from exc
        runs = []
        with closing(connect()) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous50_runs'").fetchone():
                rows = db.execute("SELECT payload FROM autonomous50_runs WHERE json_extract(payload,'$.lab_report_id')=? ORDER BY id LIMIT ?",
                                  (report_id, release.MAX_FORWARD_RUNS+1)).fetchall()
                for (payload,) in rows[:release.MAX_FORWARD_RUNS]:
                    state = json.loads(payload)
                    count = db.execute("SELECT count(*) FROM autonomous50_events WHERE run_id=?", (state["id"],)).fetchone()[0] if db.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous50_events'").fetchone() else 0
                    runs.append((state, session_analytics(state), count))
            else:
                rows = []
        return release.forward_review(report_id, report, runs, now=time.time(), overflow=len(rows)>release.MAX_FORWARD_RUNS)


@router.post("/control")
def control(action: Literal["start", "stop", "recover"], minutes: int=30,
            mode: Literal["experiment", "career"]="experiment", adaptive: bool=False,
            record_market: bool=True, research_enabled: bool=False,
            lab_report_id: str | None=None,
            x_autonomous: str=Header(default="")):
    global WORKER, CURRENT
    if minutes not in (30, 60, 180, 1440):
        raise HTTPException(422, "Unsupported duration")
    if x_autonomous != "paper-only":
        raise HTTPException(400, "Paper-only confirmation required")
    if action == "start" and research_enabled and (mode != "experiment" or not adaptive):
        raise HTTPException(422, "Research policy is experimental only and requires adaptive filter")
    if lab_report_id is not None and (action != "start" or mode != "experiment" or not adaptive or not research_enabled or not record_market):
        raise HTTPException(422, "Forward mode requires a recorded research experiment")
    with LOCK:
        previous = load()
        if action == "stop":
            STOP.set()
            if CURRENT and WORKER and WORKER.is_alive():
                if RECORDER and not CURRENT["close_requested"]:
                    try: RECORDER.stop(time.time())
                    except Exception: log.exception("Recording stop marker failed")
                CURRENT["close_requested"] = True
                save(CURRENT)
            return status()
        if WORKER and WORKER.is_alive():
            raise HTTPException(409, "Session active")
        if REPLAY_LOCK.locked():
            raise HTTPException(409, "Replay active")
        if action == "recover":
            if not previous or not previous["portfolio"].get("position"):
                raise HTTPException(409, "No unresolved position")
            state = previous
            state.update(status="starting", close_requested=True, shutdown=False, error=None, feed={}, fresh=0, ranks=[], pending=None)
        else:
            if previous and previous["portfolio"].get("position"):
                raise HTTPException(409, "Recover existing position first")
            if previous and previous.get("status") in ACTIVE:
                previous.update(status="interrupted", pending=None)
                save(previous)
            now = time.time()
            if lab_report_id is not None:
                try:
                    evidence, _ = release.candidate(release.get_report(lab_report_id), now)
                except release.ReleaseError as exc:
                    raise HTTPException(409, str(exc)) from exc
            else:
                evidence = research_evidence(now) if adaptive else {}
            state = new_state(minutes, now, mode=mode, adaptive_enabled=adaptive, evidence=evidence,
                              research_enabled=research_enabled)
            if lab_report_id is not None:
                state.update(policy_mode="forward", lab_report_id=lab_report_id)
            if previous and state["id"] <= previous["id"]:
                raise HTTPException(409, "Clock must advance before starting another session")
            if mode == "career":
                try:
                    seed = career_seed()
                    portfolio = Portfolio50(capital=seed["capital"], max_notional=seed["max_notional"], career=True)
                    portfolio.peak_equity = seed["peak_equity"]
                    portfolio.drawdown = seed.get("drawdown", 0.0)
                    state["portfolio"] = portfolio.snapshot()
                except CareerBlocked as exc:
                    raise HTTPException(409, str(exc)) from exc
            state["record_market"] = record_market
        STOP.clear()
        CURRENT = state
        save(state)
        WORKER = threading.Thread(target=run, args=(state,), daemon=True)
        WORKER.start()
        return status()
