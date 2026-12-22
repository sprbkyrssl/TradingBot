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
