import math
from decimal import Decimal
import unittest

try:
    from app.strategies50 import evaluate
except ModuleNotFoundError:
    from strategies50 import evaluate


def series(mids, start=1000, spread=.0001, period=1):
    return [(start + i * period, price * (1 - spread / 2),
             price * (1 + spread / 2)) for i, price in enumerate(mids)]


def evaluate_series(mids, **kwargs):
    rows = series(mids)
    return evaluate(rows, rows[-1][0], **kwargs)


class StrategyTests(unittest.TestCase):
    def test_direction_and_cost(self):
        for step, side in [(0.06, "LONG"), (-0.06, "SHORT")]:
            with self.subTest(side=side):
                result = evaluate_series([100 + i * step for i in range(20)])
                self.assertEqual(result.side, side)
                self.assertEqual(result.strategy, "momentum")
                self.assertAlmostEqual(result.cost, .0015, places=7)
                self.assertAlmostEqual(result.score, result.gross_move - result.cost)

    def test_flat_series_holds(self):
        result = evaluate_series([100] * 60)
        self.assertEqual(result.side, "HOLD")
        self.assertEqual(result.reason, "no_signal")

    def test_cost_gate_blocks_small_signal(self):
        result = evaluate_series([100 + .012 * i for i in range(20)])
        self.assertEqual(result.side, "HOLD")
        self.assertEqual(result.reason, "cost_buffer")

    def test_fee_increase_reduces_score(self):
        mids = [100 + .06 * i for i in range(20)]
        self.assertLess(evaluate_series(mids, fee=.001).score, evaluate_series(mids).score)

    def test_stress_gate_blocks_signal_that_passes_nominal_cost(self):
        mids = [100 + .023 * i for i in range(20)]
        base = evaluate_series(mids)
        stress = evaluate_series(mids, stress_multiplier=1.5,
                                 target_move=.003)
        self.assertEqual(base.side, "LONG")
        self.assertEqual(stress.side, "HOLD")
        self.assertEqual(stress.reason, "stress_cost_buffer")
        self.assertGreater(stress.stressed_cost, stress.cost)
        self.assertAlmostEqual(stress.cost, base.cost)
        self.assertLess(stress.score, base.score)

    def test_expensive_target_is_blocked_even_for_strong_signal(self):
        # Do not use strong historical displacement to pretend a fixed
        # .003 target can pay a .0029 round trip with a .0003 buffer.
        mids = [100 + .06 * i for i in range(20)]
        result = evaluate_series(mids, stress_multiplier=2.0,
                                 target_move=.003)
        self.assertEqual(result.side, "HOLD")
        self.assertEqual(result.reason, "target_cost_buffer")
        self.assertGreater(result.stressed_cost, .0027)
        self.assertEqual(result.target_move, .003)

    def test_stressed_score_capped_to_target_for_both_directions(self):
        for sign, side in ((1, "LONG"), (-1, "SHORT")):
            with self.subTest(side=side):
                result = evaluate_series([100 + sign*.06*i for i in range(20)],
                                         stress_multiplier=1.5, target_move=.003)
                self.assertEqual(result.side, side)
                self.assertGreater(result.gross_move, result.target_move)
                self.assertAlmostEqual(result.score,
                                       .003 - result.stressed_cost)
                self.assertEqual(result.stressed_score, result.score)
                self.assertGreater(result.score, .0003)
                self.assertGreater(result.stressed_cost, result.cost)

    def test_cost_includes_both_fees_and_slippage_no_stressed_spread(self):
        rows = series([100+.06*i for i in range(20)], spread=.0001)
        result = evaluate(rows, rows[-1][0], stress_multiplier=1.5,
                          target_move=.003)
        # Current mid normalized to 1; conservative LONG exit at target
        # with the same proportional spread and increased fee/slippage.
        buy = (1+.0001/2)*(1+.0002*1.5)
        sell = (1-.0001/2)*(1-.0002*1.5)
        fee = .0005*1.5
        expected = (buy-sell)+fee*(buy+sell)+.003*(1-sell+fee*sell)
        self.assertAlmostEqual(result.stressed_cost, expected, places=10)
        self.assertAlmostEqual(result.cost, .0015, places=7)

    def test_stress_and_target_validation(self):
        mids = [100+.06*i for i in range(20)]
        for kwargs in ({"stress_multiplier":.9}, {"stress_multiplier":math.nan},
                       {"stress_multiplier":2,"slippage":.5},
                       {"target_move":0}, {"target_move":math.inf},
                       {"target_move":1}, {"target_move":-.003}):
            with self.subTest(kwargs=kwargs):
                result = evaluate_series(mids, **kwargs)
                self.assertEqual(result.side, "HOLD")
                self.assertEqual(result.reason, "invalid_parameters")

    def test_wide_spread(self):
        rows = series([100] * 20, spread=.003)
        self.assertEqual(evaluate(rows, rows[-1][0]).reason, "wide_spread")

    def test_stale(self):
        rows = series([100] * 20)
        self.assertEqual(evaluate(rows, rows[-1][0] + 10).reason, "stale_quote")

    def test_gap_requires_new_warmup(self):
        rows = series([100] * 20)
        rows += series([100, 101], start=1030)
        self.assertEqual(evaluate(rows, 1031).reason, "warming_up")

    def test_reject_duplicates(self):
        rows = series([100] * 20)
        rows.append(rows[-1])
        self.assertEqual(evaluate(rows, rows[-1][0]).reason, "non_monotonic_timestamp")

    def test_reject_future(self):
        rows = series([100] * 20)
        self.assertEqual(evaluate(rows, rows[-1][0] - 1).reason, "invalid_quote")

    def test_invalid_quote(self):
        for bid, ask in [(0, 1), (2, 1), (math.nan, 2), (1, math.inf), (-1, 2)]:
            with self.subTest(bid=bid, ask=ask):
                self.assertEqual(evaluate([(1000, bid, ask)], 1000).reason, "invalid_quote")

    def test_decimal_input(self):
        rows = [(Decimal(t), Decimal(str(b)), Decimal(str(a)))
                for t, b, a in series([100 + .06 * i for i in range(20)])]
        self.assertEqual(evaluate(rows, rows[-1][0]).side, "LONG")

    def test_invalid_parameters(self):
        rows = series([100] * 20)
        self.assertEqual(evaluate(rows, rows[-1][0], fee=-.1).reason, "invalid_parameters")

    def test_trend(self):
        mids = [100 + .035 * i for i in range(50)]
        mids[35] = 102  # Earlier spike prevents a new breakout.
        result = evaluate_series(mids)
        self.assertEqual(result.side, "LONG")
        self.assertEqual(result.strategy, "trend")

    def test_mean_reversion(self):
        mids = [100.0] * 48 + [99.0, 99.0, 99.1, 99.2, 99.3, 99.4]
        result = evaluate_series(mids)
        self.assertEqual(result.side, "LONG")
        self.assertEqual(result.strategy, "mean_reversion")

    def test_breakout(self):
        mids = [100.0 if i % 2 == 0 else 99.0 for i in range(35)]
        mids += [100.] * 12 + [100.01, 100.02, 100.04]
        result = evaluate_series(mids)
        self.assertEqual(result.side, "LONG")
        self.assertEqual(result.strategy, "breakout")

    def test_five_second_stream(self):
        rows = series([100 + .06 * i for i in range(20)], period=5)
        result = evaluate(rows, rows[-1][0] + 3, max_age=12, sample_period=5)
        self.assertEqual(result.side, "LONG")
        self.assertEqual(result.strategy, "momentum")

    def test_five_second_stream_stale_and_gap(self):
        rows = series([100 + .06 * i for i in range(20)], period=5)
        self.assertEqual(
            evaluate(rows, rows[-1][0] + 13, max_age=12, sample_period=5).reason,
            "stale_quote")
        rows.append((rows[-1][0] + 20, 100, 100.01))
        self.assertEqual(
            evaluate(rows, rows[-1][0], max_age=12, sample_period=5).reason,
            "warming_up")


if __name__ == "__main__":
    unittest.main()
