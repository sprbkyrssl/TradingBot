import json
import math
import unittest

from app.portfolio50 import Portfolio50


class PortfolioTest(unittest.TestCase):
    def test_long_target_fills_and_fees(self):
        p = Portfolio50()
        entry = p.open("BTCUSDT", "LONG", 99.99, 100.01, 1, 1)
        self.assertIsNotNone(entry)
        qty = entry["qty"]
        self.assertAlmostEqual(entry["entry"], 100.01 * 1.0002)
        self.assertLessEqual(entry["notional"], 25)
        self.assertLessEqual(entry["estimated_stop_loss"], 0.25)
        self.assertAlmostEqual(p.balance, 50 - entry["fee"])
        self.assertLess(p.equity, p.balance)
        self.assertLess(p.snapshot()["available"], 50)
        result = p.mark("BTCUSDT", 100.4, 100.42, 2, 2)
        self.assertEqual(result["reason"], "target")
        exit_price = 100.4 * 0.9998
        gross = (exit_price - entry["entry"]) * qty
        fees = (exit_price + entry["entry"]) * qty * 0.0005
        self.assertAlmostEqual(result["gross"], gross)
        self.assertAlmostEqual(result["fee"], fees)
        self.assertAlmostEqual(result["net"], gross - fees)
        self.assertAlmostEqual(p.fees, fees)
        self.assertAlmostEqual(p.balance, 50 + gross - fees)
        self.assertEqual(p.balance, p.equity)
        self.assertIsNone(p.position)
        self.assertEqual(p.trades, 1)

    def test_short_profit_executable_ask(self):
        p = Portfolio50()
        entry = p.open("ETHUSDT", "SHORT", 99.99, 100.01, 1, 1)
        self.assertIsNotNone(entry)
        result = p.mark("ETHUSDT", 99.58, 99.60, 2, 2)
        self.assertEqual(result["reason"], "target")
        self.assertEqual(result["side"], "SHORT")
        self.assertAlmostEqual(result["exit"], 99.60 * 1.0002)
        self.assertGreater(result["net"], 0)
        self.assertGreater(p.balance, 50)

    def test_one_position_and_outage_preserves_trade(self):
        p = Portfolio50()
        self.assertIsNotNone(p.open("XRPUSDT", 1, 1.0, 1.0001, 1, 1))
        before = p.snapshot()["position"]
        self.assertIsNone(p.open("BTCUSDT", -1, 99.9, 100, 2, 2))
        self.assertEqual(p.last_reason, "position_limit")
        self.assertIsNone(p.mark("BTCUSDT", 100, 100.2, 2, 2, True))
        self.assertIsNone(p.mark("XRPUSDT", 1.0, 1.0001, 1, 99, True))
        self.assertEqual(p.last_reason, "stale_quote")
        self.assertEqual(p.snapshot()["position"], before)
        restored = Portfolio50.restore(json.loads(json.dumps(p.snapshot(), allow_nan=False)))
        self.assertEqual(restored.snapshot(), p.snapshot())
        result = restored.mark("XRPUSDT", 0.9979, 0.998, 100, 100)
        self.assertEqual(result["reason"], "stop")
        self.assertLess(result["net"], 0)

    def test_invalid_quotes_no_money_changes(self):
        for quote in [
            (float("nan"), 100, 1, 1),
            (100, float("inf"), 1, 1),
            (101, 100, 1, 1),
            (0, 100, 1, 1),
            (100, 101, 1, 14),
            (100, 101, 13, 1),
        ]:
            with self.subTest(quote=quote):
                p = Portfolio50()
                self.assertIsNone(p.open("BTCUSDT", "LONG", *quote))
                self.assertEqual(p.balance, 50)
                self.assertIsNone(p.position)

    def test_stale_and_out_of_order_cannot_close(self):
        p = Portfolio50()
        p.open("BTCUSDT", -1, 100, 100.01, 10, 10)
        self.assertIsNone(p.mark("BTCUSDT", 99.95, 99.97, 11, 11))
        old = p.snapshot()["position"]
        self.assertIsNone(p.mark("BTCUSDT", 80, 81, 10.5, 11, True))
        self.assertIsNone(p.mark("BTCUSDT", 80, 81, 11, 11, True))
        self.assertEqual(p.snapshot()["position"], old)
        result = p.mark("BTCUSDT", 99.95, 99.97, 11, 11, True)
        self.assertEqual(result["reason"], "session_end")

    def test_trailing_exit(self):
        p = Portfolio50()
        p.open("BTCUSDT", "LONG", 99.99, 100.01, 10, 10, target_pct=0.02)
        self.assertIsNone(p.mark("BTCUSDT", 100.39, 100.41, 11, 11))
        self.assertTrue(p.position["trail_armed"])
        self.assertGreater(p.position["trail_peak_net"], p.position["trail_arm_buffer"])
        result = p.mark("BTCUSDT", 100.27, 100.29, 12, 12)
        self.assertEqual(result["reason"], "trailing")
        self.assertTrue(result["trail_armed"])
        self.assertGreaterEqual(result["trail_peak_net"] - result["net"], result["trail_pullback"])

    def test_trailing_never_arms_on_price_profit_alone(self):
        for direction in (1, -1):
            with self.subTest(direction=direction):
                p = Portfolio50()
                p.open("BTCUSDT", direction, 99.99, 100.01, 10, 10, target_pct=0.02)
                favorable_mid = 100 + direction * 0.12
                self.assertIsNone(p.mark("BTCUSDT", favorable_mid-.01, favorable_mid+.01, 11, 11))
                self.assertGreater(p.position["best_move"], 0.001)
                self.assertLess(p.position["open_net"], 0)
                self.assertFalse(p.position["trail_armed"])
                # Old mid-price-only trailing would have exited this reversal.
                self.assertIsNone(p.mark("BTCUSDT", 99.99, 100.01, 12, 12))
                self.assertFalse(p.position["trail_armed"])
                self.assertIsNone(p.position["trail_peak_net"])
                self.assertEqual(p.trades, 0)

    def test_trailing_requires_profit_buffer_and_executable_mark(self):
        p = Portfolio50()
        p.open("BTCUSDT", "LONG", 99.99, 100.01, 10, 10, target_pct=0.02)
        self.assertIsNone(p.mark("BTCUSDT", 100.16, 100.18, 11, 11))
        self.assertGreater(p.position["open_net"], 0)
        self.assertLess(p.position["open_net"], p.position["trail_arm_buffer"])
        self.assertFalse(p.position["trail_armed"])
        # A wide spread may make an apparently profitable mid-price
        # unprofitable at the executable bid.
        self.assertIsNone(p.mark("BTCUSDT", 100.07, 100.34, 12, 12))
        self.assertLess(p.position["open_net"], 0)
        self.assertFalse(p.position["trail_armed"])
        self.assertIsNone(p.mark("BTCUSDT", 100.20, 100.22, 13, 13))
        self.assertTrue(p.position["trail_armed"])

    def test_trailing_armed_peak_round_trip_short(self):
        p = Portfolio50()
        p.open("BTCUSDT", "SHORT", 99.99, 100.01, 10, 10, target_pct=0.02)
        self.assertIsNone(p.mark("BTCUSDT", 99.78, 99.80, 11, 11))
        self.assertTrue(p.position["trail_armed"])
        first_peak = p.position["trail_peak_net"]
        self.assertIsNone(p.mark("BTCUSDT", 99.66, 99.68, 12, 12))
        self.assertGreater(p.position["trail_peak_net"], first_peak)
        restored = Portfolio50.restore(json.loads(json.dumps(p.snapshot(), allow_nan=False)))
        self.assertEqual(restored.snapshot(), p.snapshot())
        self.assertIsNone(restored.mark("BTCUSDT", 99.70, 99.72, 13, 13))
        self.assertEqual(restored.position["trail_peak_net"], p.position["trail_peak_net"])
        result = restored.mark("BTCUSDT", 99.79, 99.81, 14, 14)
        self.assertEqual(result["reason"], "trailing")
        self.assertGreaterEqual(result["trail_peak_net"] - result["net"], result["trail_pullback"])

    def test_old_unresolved_snapshot_migrates_disarmed(self):
        p = Portfolio50()
        p.open("BTCUSDT", "LONG", 99.99, 100.01, 10, 10, target_pct=0.02)
        self.assertIsNone(p.mark("BTCUSDT", 100.39, 100.41, 11, 11))
        original = p.snapshot()
        legacy = json.loads(json.dumps(original))
        for key in ("trail_armed", "trail_peak_net", "trail_arm_buffer"):
            del legacy["position"][key]
        restored = Portfolio50.restore(legacy)
        self.assertEqual(restored.position["qty"], original["position"]["qty"])
        self.assertEqual(restored.balance, original["balance"])
        self.assertEqual(restored.equity, original["equity"])
        self.assertFalse(restored.position["trail_armed"])
        self.assertIsNone(restored.position["trail_peak_net"])
        self.assertIsNone(restored.mark("BTCUSDT", 99.99, 100.01, 12, 12))
        result = restored.mark("BTCUSDT", 99.99, 100.01, 12, 12, force=True)
        self.assertEqual(result["reason"], "session_end")
        self.assertFalse(result["trail_armed"])

    def test_trailing_negative_exit_possible_after_gap(self):
        p = Portfolio50()
        p.open("BTCUSDT", "LONG", 99.99, 100.01, 10, 10, target_pct=0.02)
        self.assertIsNone(p.mark("BTCUSDT", 100.20, 100.22, 11, 11))
        self.assertTrue(p.position["trail_armed"])
        # Exit at the observed executable bid even when a gap erased profit.
        result = p.mark("BTCUSDT", 99.99, 100.01, 12, 12)
        self.assertEqual(result["reason"], "trailing")
        self.assertLess(result["net"], 0)
        self.assertAlmostEqual(result["exit"], 99.99 * (1-0.0002))

    def test_hard_stop_and_forced_close_take_precedence_over_trailing(self):
        for force, reason in ((False, "stop"), (True, "session_end")):
            with self.subTest(force=force):
                p = Portfolio50()
                p.open("BTCUSDT", "LONG", 99.99, 100.01, 10, 10, target_pct=0.02)
                self.assertIsNone(p.mark("BTCUSDT", 100.39, 100.41, 11, 11))
                self.assertTrue(p.position["trail_armed"])
                result = p.mark("BTCUSDT", 99.8, 99.82, 12, 12, force=force)
                self.assertEqual(result["reason"], reason)
                self.assertAlmostEqual(result["exit"], 99.8 * (1-0.0002))

    def test_partial_or_inconsistent_trailing_snapshot_rejected(self):
        p = Portfolio50()
        p.open("BTCUSDT", "LONG", 99.99, 100.01, 10, 10)
        partial = p.snapshot()
        del partial["position"]["trail_armed"]
        with self.assertRaises(ValueError):
            Portfolio50.restore(partial)
        invalid = p.snapshot()
        invalid["position"]["trail_armed"] = True
        invalid["position"]["trail_peak_net"] = 0.0
        with self.assertRaises(ValueError):
            Portfolio50.restore(invalid)

    def test_risk_sizing_and_gap_halt(self):
        p = Portfolio50()
        entry = p.open("BTCUSDT", "LONG", 100, 100.01, 1, 1, stop_pct=0.05)
        self.assertLess(entry["notional"], 25)
        self.assertLessEqual(entry["estimated_stop_loss"], 0.25 + 1e-12)
        result = p.mark("BTCUSDT", 40, 40.01, 2, 2)
        self.assertEqual(result["reason"], "risk_halt")
        self.assertTrue(p.halted)
        self.assertEqual(p.trades, 1)
        self.assertIsNone(p.open("BTCUSDT", "LONG", 99, 99.1, 3, 3))
        self.assertEqual(p.last_reason, "risk_halt")
        restored = Portfolio50.restore(json.loads(json.dumps(p.snapshot())))
        self.assertTrue(restored.halted)

    def test_capital_including_open_fee_and_strict_settings(self):
        for kwargs in [
            dict(capital=51), dict(max_notional=51), dict(risk_pct=.01), dict(max_session_loss=.04)
        ]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Portfolio50(**kwargs)
        p = Portfolio50(capital=10, max_notional=10)
        entry = p.open("BTCUSDT", "LONG", 100, 100.001, 1, 1)
        self.assertLessEqual(entry["notional"] + entry["fee"], 10 + 1e-12)

    def test_allow_zero_cost_and_invalid_snapshot(self):
        p = Portfolio50(fee_rate=0, slippage=0)
        self.assertIsNotNone(p.open("BTCUSDT", 1, 100, 100, 1, 1))
        state = p.snapshot()
        state["position"]["qty"] = math.nan
        with self.assertRaises(ValueError):
            Portfolio50.restore(state)
        self.assertGreater(p.position["qty"], 0)

    def test_session_loss_stops_multiple_small_losses(self):
        p = Portfolio50(max_session_loss=0.01)
        for tick in range(1, 100):
            if p.halted:
                break
            self.assertIsNotNone(p.open("BTCUSDT", "LONG", 100, 100.01, 2*tick, 2*tick))
            self.assertIsNotNone(p.mark("BTCUSDT", 99.8, 99.81, 2*tick+1, 2*tick+1))
        self.assertTrue(p.halted)
        self.assertLessEqual(p.balance, 49.5)
        self.assertIsNone(p.position)
        self.assertAlmostEqual(p.realized_net, p.balance - 50)


if __name__ == "__main__":
    unittest.main()
