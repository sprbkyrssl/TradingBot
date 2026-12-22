from dataclasses import asdict

import json

import unittest

from app.policy55 import (
    apply_policy, classify_regime, evaluate_history, POLICY_VERSION,
)

from app.strategies50 import Decision

def samples(prices, start=0):
    return [(start + i * 5, p * .99999, p * 1.00001)
            for i, p in enumerate(prices)]

def regime(prices):
    history = samples(prices)
    return classify_regime(history, history[-1][0])

def candidate(strategy="trend", side="LONG"):
    return Decision(side, strategy, .001, .004, .002, "candidate", .0025, .001, .003)

def run(start, trades=14, profit=False, **overrides):
    events = []
    net_total = 0.0
    for i in range(trades):
        entry = 100
        exit_ = 101 if profit else 99
        fee = (entry + exit_) * .0005
        gross = exit_ - entry
        net = gross - fee
        net_total += net
        t = start + i * 10 + 1
        common = dict(side="LONG", symbol="BTCUSDT", strategy="trend",
                      entry=entry, qty=1)
        events.append(dict(common, event="entry", quote_time=t, observed_at=t+.1))
        events.append(dict(common, event="exit", quote_time=t+5, observed_at=t+5.1,
                           exit=exit_, fee=fee, gross=gross, net=net, seconds=5))
    data = dict(mode="experiment", policy_mode="baseline", status="done", paper_only=True,
                started=start, deadline=start+300, event_count=len(events), events=events,
                portfolio=dict(position=None, trades=trades, initial=50,
                               balance=50+net_total, realized_net=net_total,
                               params=dict(fee_rate=.0005, slippage=.0002)))
    data.update(overrides)
    return data


class PolicyTests(unittest.TestCase):
    def test_classification_and_filter_does_not_change_risk_or_score(self):
        up = regime([100 + i * .02 for i in range(24)])
        down = regime([100 - i * .02 for i in range(24)])
        assert up.name == down.name == "trend"
        assert up.direction == "LONG"
        assert down.direction == "SHORT"
        self.assertAlmostEqual(up.efficiency, 1)
        assert apply_policy(candidate(), up) == candidate()
        hold = apply_policy(candidate(), down)
        assert hold.side == "HOLD" and hold.reason == "regime_mismatch"
        fields = asdict(candidate())
        fields.update(side="HOLD", reason="regime_mismatch")
        assert asdict(hold) == fields
        assert apply_policy(candidate("breakout", "SHORT"), down).side == "SHORT"
        assert apply_policy(candidate("mean_reversion"), up).side == "HOLD"

    def test_other_regimes_conservative(self):
        sideways = regime([100 + .15 * (i % 2) for i in range(24)])
        assert sideways.name == "range"
        assert apply_policy(candidate("mean_reversion"), sideways).side == "LONG"
        assert apply_policy(candidate("momentum"), sideways).reason == "regime_mismatch"
        volatile = regime([100 + 1 * (i % 2) for i in range(24)])
        assert volatile.name == "volatile"
        assert apply_policy(candidate(), volatile).reason == "regime_volatile"
        quiet = regime([100 + .01 * (i % 2) for i in range(24)])
        assert quiet.name == "quiet"
        assert apply_policy(candidate(), quiet).reason == "regime_quiet"

    def test_regime_stale_invalid_warmup_gaps_future_and_hold(self):
        h = samples([100 + i * .02 for i in range(24)])
        assert classify_regime(h[:5], 20).reason == "warming_up"
        assert classify_regime(h, 150).reason == "stale"
        assert classify_regime(h, 114).reason == "invalid_data"
        assert classify_regime(h + [h[-1]], 120).reason == "invalid_data"
        assert classify_regime(h[::-1], 120).reason == "invalid_data"
        gap = samples([101 + i * .02 for i in range(4)], 150)
        assert classify_regime(h + gap, 165).reason == "warming_up"
        hold = candidate(side="HOLD")
        assert apply_policy(hold, classify_regime([], 0)) is hold

    def test_history_counts_only_prior_complete_distinct_baselines(self):
        a, b, c = run(1000), run(2000), run(3000)
        nonbaseline = run(4000, policy_mode="adaptive")
        career = run(5000, mode="career")
        future = run(11000)
        unfinished = run(6000, status="running")
        truncated = run(7000, export_truncated=True)
        evidence = evaluate_history([a, b, c, nonbaseline, career, future,
                                     unfinished, truncated], as_of=10000)
        assert evidence["eligible_sessions"] == 3
        assert evidence["rejected_sessions"] == {
            "not_baseline_experiment": 2, "time_window": 1, "not_completed": 1,
            "incomplete_history": 1,
        }
        trend = evidence["strategies"]["trend"]
        assert trend["trades"] == 42
        assert trend["status"] == "veto"
        assert trend["net"] < 0 and trend["stress_net"] < trend["net"]
        assert trend["profit_factor"] == 0
        assert evidence["strategies"]["momentum"]["status"] == "insufficient"
        assert json.loads(json.dumps(evidence, allow_nan=False)) == evidence
        direction = regime([100 + i * .02 for i in range(24)])
        assert apply_policy(candidate(), direction, evidence).reason == "research_veto"

    def test_history_small_sample_mixed_not_veto_no_promotion(self):
        evidence = evaluate_history([run(1000, trades=18)], as_of=2000)
        assert evidence["strategies"]["trend"]["status"] == "insufficient"
        evidence = evaluate_history([run(1000), run(2000), run(3000, profit=True)], as_of=5000)
        assert evidence["strategies"]["trend"]["status"] == "monitor"
        direction = regime([100 + i * .02 for i in range(24)])
        assert apply_policy(candidate(), direction, evidence) == candidate()
        assert apply_policy(candidate("mean_reversion"), direction, evidence).reason == "regime_mismatch"

    def test_overlap_rejected_all_members_and_invalid_sequence_rejected(self):
        invalid = run(2000)
        invalid["events"][1]["observed_at"] = 1999
        mismatch = run(3000)
        mismatch["events"][1]["symbol"] = "ETHUSDT"
        evidence = evaluate_history([run(1000), run(1100), run(1200), invalid, mismatch,
                                     run(4000)], as_of=5000)
        assert evidence["eligible_sessions"] == 1
        assert evidence["rejected_sessions"]["overlapping_windows"] == 3
        assert evidence["rejected_sessions"]["invalid_events"] == 2
        assert evidence["strategies"]["trend"]["status"] == "insufficient"

    def test_empty_and_malformed_evidence_no_promotion(self):
        evidence = evaluate_history([], as_of=5)
        assert evidence["policy_version"] == POLICY_VERSION
        assert evidence["eligible_sessions"] == 0
        assert evidence["strategies"]["trend"]["status"] == "insufficient"
        assert evidence["strategies"]["trend"]["expectancy"] is None
        with self.assertRaises(ValueError):
            evaluate_history([], as_of=float("nan"))
