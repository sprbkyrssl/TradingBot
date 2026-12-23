"""Immutable local research reports and conservative paper-test release checks.

No network, exchange orders, auto-promotion or real-trading permission.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import math
import re
import sqlite3
import time

from .history import connect
from .policy55 import POLICY_VERSION, STRATEGIES

VERSION = "1.0.0"
MAX_REPORTS = 50
MAX_REPORT_BYTES = 1024 * 1024
MAX_FORWARD_RUNS = 50
MIN_FORWARD_RUNS = 3
MIN_FORWARD_SECONDS = 24 * 3600
MIN_FORWARD_TRADES = 100
ID = re.compile(r"[a-f0-9]{64}\Z")


class ReleaseError(ValueError):
    pass


def _encoded(report):
    return json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lab100_reports'").fetchone()


def store_report(report):
    """Save only server-generated reports; content-addressed, append-only and bounded."""
    if not isinstance(report, dict) or report.get("paper_only") is not True:
        raise ReleaseError("invalid_research_report")
    try:
        raw = _encoded(report)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ReleaseError("invalid_research_report") from exc
    if len(raw) > MAX_REPORT_BYTES:
        raise ReleaseError("research_report_size_limit")
    rid = hashlib.sha256(raw).hexdigest()
    try:
        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS lab100_reports(id TEXT PRIMARY KEY, created REAL NOT NULL, payload BLOB NOT NULL)")
            if db.execute("SELECT 1 FROM lab100_reports WHERE id=?", (rid,)).fetchone():
                return rid
            if db.execute("SELECT count(*) FROM lab100_reports").fetchone()[0] >= MAX_REPORTS:
                raise ReleaseError("research_report_count_limit")
            db.execute("INSERT INTO lab100_reports VALUES(?,?,?)", (rid, time.time(), raw))
    except sqlite3.Error as exc:
        raise ReleaseError("research_report_storage_error") from exc
    return rid


def _decode(rid, raw):
    if (not isinstance(rid, str) or not ID.fullmatch(rid) or
            not isinstance(raw, bytes) or len(raw) > MAX_REPORT_BYTES or
            hashlib.sha256(raw).hexdigest() != rid):
        raise ReleaseError("research_report_integrity")
    try:
        report = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ReleaseError("research_report_integrity") from exc
    if not isinstance(report, dict) or report.get("paper_only") is not True:
        raise ReleaseError("research_report_integrity")
    return report


def summaries():
    with closing(connect()) as db:
        if not _exists(db):
            return []
        result = []
        for rid, created, raw in db.execute("SELECT id, created, payload FROM lab100_reports ORDER BY created DESC LIMIT ?", (MAX_REPORTS,)):
            try:
                report = _decode(rid, raw)
                result.append(dict(id=rid, created=created, complete=report.get("complete") is True,
                                   criteria_met=report.get("complete") is True and
                                   (report.get("assessment") or {}).get("criteria_met") is True,
                                   train_ids=report.get("train_ids"), validation_ids=report.get("validation_ids"),
                                   reason=report.get("reason")))
            except ReleaseError:
                result.append(dict(id=rid, created=created, complete=False,
                                   criteria_met=False, reason="research_report_integrity"))
        return result


def get_report(rid):
    if not isinstance(rid, str) or not ID.fullmatch(rid):
        raise ReleaseError("invalid_report_id")
    with closing(connect()) as db:
        row = db.execute("SELECT payload FROM lab100_reports WHERE id=?", (rid,)).fetchone() if _exists(db) else None
    if row is None:
        raise ReleaseError("research_report_missing")
    return _decode(rid, row[0])


def _num(value):
    try:
        return float(value) if type(value) in (int, float) and math.isfinite(value) else None
    except (ValueError, OverflowError):
        return None


def candidate(report, now):
    """A qualified saved report may seed a *new experiment only*."""
    if report.get("complete") is not True or (report.get("assessment") or {}).get("criteria_met") is not True:
        raise ReleaseError("laboratory_criteria_not_met")
    evidence = report.get("evidence") or {}
    rows = report.get("validation") or []
    strategies = evidence.get("strategies")
    if (evidence.get("policy_version") != POLICY_VERSION or evidence.get("source") != "offline_baseline_replay"
            or not isinstance(strategies, dict) or set(strategies) != set(STRATEGIES)
            or any(not isinstance(s, dict) or s.get("status") not in ("veto", "monitor", "insufficient") for s in strategies.values())
            or not any(s.get("status") == "veto" for s in strategies.values())
            or len(rows) != 2):
        raise ReleaseError("invalid_frozen_evidence")
    times = []
    for row in rows:
        if not isinstance(row, dict):
            raise ReleaseError("invalid_frozen_evidence")
        for key in ("fixed", "learned", "stress"):
            v = row.get(key) or {}
            coverage = v.get("coverage") or {}
            if v.get("complete") is not True or not coverage.get("stream_sha256"):
                raise ReleaseError("invalid_frozen_evidence")
            for t in (v.get("source_finished_at"), coverage.get("last_receipt")):
                t = _num(t)
                if t is None:
                    raise ReleaseError("invalid_frozen_evidence")
                times.append(t)
    end = max(times)
    if _num(now) is None or not end < now or _num(evidence.get("as_of")) is None or not evidence["as_of"] < end:
        raise ReleaseError("forward_time_not_later")
    return evidence, end


def forward_review(report_id, report, runs, *, now, overflow=False):
    """Audit all recorded forward trials for the frozen report, without promotion."""
    try:
        evidence, cutoff = candidate(report, now)
        eligible, reason = True, None
    except ReleaseError as exc:
        evidence, cutoff, eligible, reason = None, None, False, str(exc)
    rows, intervals = [], []
    for state, stats, count in runs:
        a = stats.get("session_audit", {})
        overall = stats.get("overall", {})
        start, end = _num(state.get("started")), _num(state.get("finished_at"))
        deadline = _num(state.get("deadline"))
        net, stress = _num(overall.get("net")), _num(overall.get("expense_sensitivity", {}).get("stress_net"))
        trades = overall.get("trades")
        record = state.get("recording") or {}
        # A completed run is not the same as an uninterrupted market stream.
        valid = (eligible and state.get("lab_report_id") == report_id and state.get("evidence") == evidence
                 and state.get("engine_version") == VERSION and state.get("mode") == "experiment"
                 and state.get("policy_mode") == "forward" and state.get("paper_only") is True
                 and state.get("status") == "done" and not a.get("open_position") and
                 a.get("closed_ledger_matches") is True and type(state.get("event_count")) is int
                 and count == state["event_count"] and type(trades) is int and count == 2*trades
                 and start is not None and end is not None and deadline is not None
                 and cutoff < start < end and end <= now and end >= deadline
                 and deadline-start >= 1800 and net is not None
                 and overall.get("expense_sensitivity", {}).get("covered_trades") == trades)
        duration = end-start if start is not None and end is not None and end >= start else None
        row = dict(id=state.get("id"), started=start, duration_seconds=duration,
                   valid=bool(valid), trades=trades, net=net, stress_net=stress,
                   risk_halt=bool(a.get("risk_halt")), recording_complete=record.get("complete") is True,
                   recorded_disconnects=record.get("disconnects"))
        rows.append(row)
        if valid:
            intervals.append((start, end))
    intervals.sort()
    independent = all(a[1] <= b[0] for a,b in zip(intervals, intervals[1:]))
    all_valid = bool(rows) and all(r["valid"] for r in rows) and independent and not overflow
    valid_rows = [r for r in rows if r["valid"]]
    seconds = math.fsum(r["duration_seconds"] for r in valid_rows)
    trades = sum(r["trades"] for r in valid_rows)
    gates = dict(lab_eligible=eligible, all_trials_valid=all_valid,
                 three_trials=len(valid_rows) >= MIN_FORWARD_RUNS,
                 duration_24h=seconds >= MIN_FORWARD_SECONDS,
                 trades_100=trades >= MIN_FORWARD_TRADES,
                 positive_each=bool(valid_rows) and all(r["net"]>0 and r["stress_net"] is not None and r["stress_net"]>0 for r in valid_rows),
                 no_risk_halt=bool(valid_rows) and all(not r["risk_halt"] for r in valid_rows),
                 complete_recordings=bool(valid_rows) and all(r["recording_complete"] and r["recorded_disconnects"]==0 for r in valid_rows))
    return dict(report_id=report_id, forward_allowed=eligible, reason=reason,
                trials=rows, trial_limit_exceeded=overflow, valid_trials=len(valid_rows),
                elapsed_seconds=seconds, closed_trades=trades, gates=gates,
                criteria_met=all(gates.values()), real_trading_ready=False,
                demo_autonomous_enabled=False, paper_only=True,
                note="Local research gates only; no guarantee, no automatic account activation.")
