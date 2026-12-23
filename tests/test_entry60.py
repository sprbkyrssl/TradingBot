"""Research entry veto and risk-level tests on synthetic causal observations."""
import dataclasses
import math
import unittest

from app.entry60 import MAX_STOP, MAX_TARGET, MIN_EDGE, MIN_STOP, MIN_TARGET, research_entry
from app.strategies50 import Decision, _round_trip_cost, evaluate


def quotes(moves, *, step=5, spread=.00005):
    mids = [100.]
    for move in moves:
        mids.append(mids[-1] * math.exp(move))
    return [(1000+i*step, mid*(1-spread/2), mid*(1+spread/2))
            for i,mid in enumerate(mids)]


def evaluate55(rows):
    return evaluate(rows, rows[-1][0]+.1, sample_period=5, max_age=12,
                    stress_multiplier=1.5, target_move=.003)


def synthetic(side="LONG", strategy="trend"):
    # Valid v0.55 candidate for isolated filter tests (does not elevate HOLD).
    return Decision(side, strategy, .00075, .0035, .00145, "candidate",
                    .00225, .00075, .003)


class Entry60Tests(unittest.TestCase):
    def test_steady_long_and_short_preserve_or_reduce_score(self):
        for direction in (1,-1):
            rows = quotes([direction*.0005]*36)
            baseline = evaluate55(rows)
            self.assertEqual(baseline.side, "LONG" if direction==1 else "SHORT")
            plan = research_entry(baseline, rows, rows[-1][0]+.1)
            self.assertEqual(plan.decision.side, baseline.side)
            self.assertLessEqual(plan.decision.score, baseline.score)
            self.assertLessEqual(plan.decision.stressed_score, baseline.stressed_score)
            self.assertGreaterEqual(plan.stop_pct, MIN_STOP)
            self.assertLessEqual(plan.stop_pct, MAX_STOP)
            self.assertGreaterEqual(plan.target_pct, MIN_TARGET)
            self.assertLessEqual(plan.target_pct, MAX_TARGET)
            self.assertAlmostEqual(plan.decision.target_move, plan.target_pct)
            p = rows[-1]
            mid = (p[1]+p[2])/2
            stress = _round_trip_cost(p[1],p[2],mid,.00075,.0003,plan.target_pct)
            self.assertGreaterEqual(plan.decision.stressed_cost, stress)
            self.assertGreater(min(plan.target_pct, baseline.gross_move)-plan.decision.stressed_cost, MIN_EDGE)

    def test_volatility_adapts_both_levels_within_bounds(self):
        low, high = quotes([.0004]*36), quotes([.0006]*36)
        a = research_entry(evaluate55(low), low, low[-1][0]+.1)
        b = research_entry(evaluate55(high), high, high[-1][0]+.1)
        self.assertNotEqual(a.decision.side,"HOLD")
        self.assertNotEqual(b.decision.side,"HOLD")
        self.assertLess(a.stop_pct,b.stop_pct)
        self.assertLess(a.target_pct,b.target_pct)

    def test_never_promotes_hold_or_veto(self):
        rows = quotes([.0004]*36)
        for reason in ("no_signal","research_veto","regime_mismatch","stress_cost_buffer"):
            d = dataclasses.replace(synthetic(), side="HOLD", reason=reason)
            p = research_entry(d, rows, rows[-1][0]+.1)
            self.assertEqual(p.decision,d)
            self.assertIsNone(p.stop_pct)

    def test_future_duplicate_unsorted_invalid_and_stale(self):
        rows = quotes([.0005]*36)
        now = rows[-1][0]+.1
        for corrupt in (rows+[(now+1,100,100)], rows+[rows[-1]],
                        list(reversed(rows)), rows+[(now,100,99)],
                        rows+[(now,float("nan"),100)]):
            self.assertEqual(research_entry(synthetic(),corrupt,now).decision.reason,
                             "research_entry_invalid")
        self.assertEqual(research_entry(synthetic(),rows,now+13).decision.reason,
                         "research_entry_stale")

    def test_gaps_reset_warmup(self):
        rows = quotes([.0005]*36)
        delayed = [(t+100,b,a) for t,b,a in rows[-5:]]
        self.assertEqual(research_entry(synthetic(),rows[:-5]+delayed,delayed[-1][0]+.1).decision.reason,
                         "research_entry_warming")

    def test_single_jump_rejected_even_if_old_candidate_passes(self):
        rows = quotes([0.0]*34+[.0020,.0001])
        p = research_entry(synthetic(),rows,rows[-1][0]+.1)
        self.assertEqual(p.decision.reason,"research_entry_jump")
        self.assertIsNone(p.stop_pct)

    def test_window_disagreement_and_reversal_confirmation(self):
        trend_rows=quotes([.0005]*24+[-.0005]*6+[.0005]*6)
        now=trend_rows[-1][0]+.1
        self.assertEqual(research_entry(synthetic(),trend_rows,now).decision.reason,
                         "research_entry_confirmation")
        p=research_entry(synthetic(strategy="mean_reversion"),trend_rows,now)
        self.assertEqual(p.decision.side,"LONG")
        steady=quotes([.0004]*36)
        self.assertEqual(research_entry(synthetic(strategy="mean_reversion"),steady,steady[-1][0]+.1).decision.reason,
                         "research_entry_confirmation")

    def test_actual_cost_recheck_and_score_cannot_be_promoted(self):
        rows=quotes([.0004]*36,spread=.00028)
        d=dataclasses.replace(synthetic(),gross_move=.00265)
        p=research_entry(d,rows,rows[-1][0]+.1)
        self.assertEqual(p.decision.reason,"research_entry_cost")
        self.assertIsNone(p.target_pct)
        self.assertIsNotNone(p.reward_cost_ratio)

    def test_research_requires_original_stress_policy(self):
        rows=quotes([.0005]*36)
        self.assertEqual(research_entry(synthetic(),rows,rows[-1][0]+.1,
                                       stress_multiplier=1.0).decision.reason,
                         "research_entry_invalid")

    def test_too_volatile_for_original_stop(self):
        rows=quotes([.001]*36)
        self.assertEqual(research_entry(synthetic(),rows,rows[-1][0]+.1).decision.reason,
                         "research_entry_volatility")


if __name__ == "__main__":
    unittest.main()
