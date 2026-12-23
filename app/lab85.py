"""Offline chronological train/validation laboratory.

Only fixed baseline replays from strictly earlier completed recordings produce
one-sided strategy vetoes. Validation uses frozen evidence, never changes the
career, and does not promote any policy. All metrics are simulated.
"""
from __future__ import annotations

import math
import time
from .policy55 import POLICY_VERSION, STRATEGIES, MIN_TRADES, MIN_SESSIONS, MIN_TRADES_PER_SESSION
from .record55 import (RecordingError, replay, list_recordings, _run_id, _time_budget,
                       _comparable, _aggregate, _compact_result)

MAX_LAB_SECONDS = 600
MIN_VALIDATION_TRADES = 40
MIN_VALIDATION_PERIODS = 2


def _ids(values, minimum, maximum):
    if not isinstance(values, (list, tuple)) or not minimum <= len(values) <= maximum:
        raise RecordingError("lab_record_count")
    ids = [_run_id(v) for v in values]
    if len(set(ids)) != len(ids):
        raise RecordingError("lab_duplicate_record")
    return ids


def _valid(result):
    if not _comparable([result]):
        return False
    cov = result["coverage"]
    top = result["statistics"]["overall"]
    return (result["net_components"] is not None and
            cov["first_receipt"] is not None and cov["last_receipt"] is not None and
            top["trades"] == result["portfolio"]["trades"] and
            top["expense_sensitivity"]["covered_trades"] == top["trades"] and
            all(type(top[k]) in (int, float) and math.isfinite(top[k])
                for k in ("net", "gross", "fees")) and
            math.isclose(top["net"], result["portfolio"]["realized_net"], abs_tol=1e-8) and
            math.isclose(result["portfolio"]["balance"], 50 + top["net"], abs_tol=1e-8) and
            result["portfolio"]["initial"] == 50)


def _interval(result):
    return (min(result["started"], result["coverage"]["first_receipt"]),
            max(result["source_finished_at"], result["coverage"]["last_receipt"]))


def _disjoint(results):
    intervals = sorted(_interval(r) for r in results)
    return all(a[1] < b[0] for a, b in zip(intervals, intervals[1:]))


def train_vetoes(results):
    """Explicit, conservative evidence from prior baseline replay statistics."""
    if (len(results) < MIN_SESSIONS or
            any(not _valid(r) or r.get("adaptive_enabled") or r.get("research_enabled")
                or r.get("execution_scenario") != "standard" for r in results) or
            not _disjoint(results)):
        raise RecordingError("lab_invalid_training")
    strategies = {}
    for name in STRATEGIES:
        rows = [r["statistics"]["by_strategy"][name] for r in results
                if name in r["statistics"]["by_strategy"]]
        qualified = [row for row in rows if row["trades"] >= MIN_TRADES_PER_SESSION]
        enough = len(qualified) >= MIN_SESSIONS and sum(r["trades"] for r in qualified) >= MIN_TRADES
        covered = all(r["expense_sensitivity"]["covered_trades"] == r["trades"] and
                      r["expense_sensitivity"]["stress_net"] is not None for r in rows)
        net = math.fsum(r["net"] for r in rows)
        stress = math.fsum(r["expense_sensitivity"]["stress_net"] for r in rows) if covered else None
        veto = (enough and covered and all(r["net"] < 0 and r["expense_sensitivity"]["stress_net"] < 0 for r in rows))
        strategies[name] = dict(status="veto" if veto else "monitor" if enough else "insufficient",
                                sessions=len(rows), qualifying_sessions=len(qualified),
                                trades=sum(r["trades"] for r in rows), net=net, stress_net=stress)
    return dict(policy_version=POLICY_VERSION, source="offline_baseline_replay",
                as_of=max(_interval(r)[1] for r in results),
                record_ids=[r["record_id"] for r in results], strategies=strategies,
                note="Frozen vetoes only, no increase in exposure; not live evidence.")


def _assessment(rows, aggregates, evidence):
    learned = aggregates["learned"]
    stress = aggregates["stress"]
    # Predeclared descriptive gates; not statistical significance or permission
    # to deploy. Require independent held-out periods and nonzero activity.
    gates = dict(two_periods=len(rows) >= MIN_VALIDATION_PERIODS,
                 enough_trades=learned["trades"] >= MIN_VALIDATION_TRADES,
                 stress_enough_trades=stress["trades"] >= MIN_VALIDATION_TRADES,
                 learned_positive=learned["net"] > 0,
                 stress_positive=stress["net"] > 0,
                 each_period_positive=all(r["learned"]["statistics"]["overall"]["net"] > 0
                                          and r["stress"]["statistics"]["overall"]["net"] > 0 for r in rows),
                 no_reported_disconnects=all(r["learned"]["coverage"]["disconnects"] == 0 for r in rows),
                 no_risk_halts=all(not r[k]["portfolio"]["halted"] for r in rows for k in ("learned", "stress")),
                 learned_not_worse_than_fixed=learned["net"] >= aggregates["fixed"]["net"],
                 learned_has_veto=any(s["status"] == "veto" for s in evidence["strategies"].values()))
    return dict(gates=gates, criteria_met=all(gates.values()), real_trading_ready=False,
                note="Descriptive held-out simulation gates, not evidence of statistical significance or live profitability.")


def run_lab(train_ids, validation_ids, *, root=None, max_seconds=MAX_LAB_SECONDS):
    train_ids = _ids(train_ids, 3, 4)
    validation_ids = _ids(validation_ids, 1, 2)
    if set(train_ids) & set(validation_ids):
        raise RecordingError("lab_duplicate_record")
    budget = _time_budget(max_seconds, MAX_LAB_SECONDS)
    until = time.monotonic() + budget
    index = {r["id"]: r for r in list_recordings(root)}
    report = dict(paper_only=True, train_ids=train_ids, validation_ids=validation_ids,
                  complete=False, reason=None, training=[], validation=[], evidence=None,
                  aggregates=None, assessment=None,
                  notes=["Choose training and later validation periods before viewing results. Repeated selection can overfit.",
                         "Stress reruns decisions with 2x fee/slippage, 7s minimum entry delay and 2x entry liquidity requirement.",
                         "Exit execution has no simulated extra delay; no full book, order queue, funding or real fills.",
                         "All accounts independent, no career mutations, no automatic promotion."])

    def fail(reason):
        report["reason"] = reason
        return report

    def play(rid, **options):
        remaining = until - time.monotonic()
        if remaining <= 0:
            raise RecordingError("lab_time_limit")
        return replay(rid, root=root, max_seconds=remaining, **options)

    if any(not index.get(rid, {}).get("replayable") or index[rid].get("complete") is not True
           for rid in train_ids + validation_ids):
        return fail("lab_recording_not_complete")
    training, validation, fixed = [], [], []
    try:
        # Verify complete stream coverage and chronology for all requested
        # periods before applying any learned policy to validation data.
        for rid in train_ids:
            r = play(rid)
            report["training"].append(_compact_result(r))
            if not _valid(r):
                return fail("lab_incomplete_training")
            training.append(r)
        for rid in validation_ids:
            r = play(rid, adaptive=True, research=True)
            row = dict(record_id=rid, fixed=_compact_result(r))
            report["validation"].append(row)
            if not _valid(r):
                return fail("lab_incomplete_validation")
            fixed.append(r)
        if not _disjoint(training + fixed):
            return fail("lab_overlapping_periods")
        if max(_interval(r)[1] for r in training) >= min(_interval(r)[0] for r in fixed):
            return fail("lab_validation_not_later")
        evidence = train_vetoes(training)
        report["evidence"] = evidence
        for r, summary in zip(fixed, report["validation"]):
            rid = r["record_id"]
            learned = play(rid, adaptive=True, research=True, evidence=evidence)
            summary["learned"] = _compact_result(learned)
            stress = play(rid, adaptive=True, research=True, evidence=evidence, execution_scenario="stress")
            summary["stress"] = _compact_result(stress)
            if not all(_valid(x) for x in (learned, stress)) or not _comparable([r, learned, stress]):
                return fail("lab_incomplete_or_changed_stream")
            validation.append(dict(fixed=r, learned=learned, stress=stress))
        aggregates = {k: _aggregate([r[k] for r in validation]) for k in ("fixed", "learned", "stress")}
        report.update(complete=True, aggregates=aggregates,
                      assessment=_assessment(validation, aggregates, evidence))
        return report
    except RecordingError as exc:
        return fail(str(exc))
