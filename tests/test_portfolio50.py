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
        result = p.mark("BTCUSDT", 100.27, 100.29, 12, 12)
        self.assertEqual(result["reason"], "trailing")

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
