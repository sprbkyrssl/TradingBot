import copy
import json
import unittest

from app.portfolio50 import Portfolio50


class ResearchExitTest(unittest.TestCase):
    def _open(self, side="LONG", **levels):
        p = Portfolio50()
        e = p.open("BTCUSDT", side, 99.99, 100.01, 10, 10,
                   exit_policy="research", **({"target_pct": .008} | levels))
        self.assertIsNotNone(e)
        self.assertEqual(e["exit_policy"], "research")
        self.assertEqual(e["target_pct"], p.position["target_pct"])
        self.assertEqual(e["stop_pct"], p.position["stop_pct"])
        self.assertEqual(e["trail_pct"], p.position["trail_pct"])
        self.assertIsNone(e["net_floor"])
        self.assertLessEqual(e["notional"], 25 + 1e-12)
        self.assertLessEqual(e["estimated_stop_loss"], .25 + 1e-12)
        return p

    def _mark_mid(self, p, mid, t, **kwargs):
        return p.mark("BTCUSDT", mid - .01, mid + .01, t, t, **kwargs)

    def test_default_and_explicit_legacy_are_identical(self):
        a, b = Portfolio50(), Portfolio50()
        e = a.open("BTCUSDT", "LONG", 99.99, 100.01, 1, 1)
        f = b.open("BTCUSDT", "LONG", 99.99, 100.01, 1, 1, exit_policy="legacy")
        self.assertEqual(e, f)
        self.assertNotIn("exit_policy", a.position)
        self.assertIsNone(self._mark_mid(a, 100.01, 302))
        self.assertIsNone(self._mark_mid(b, 100.01, 302))
        self.assertEqual(a.snapshot(), b.snapshot())
        self.assertEqual(self._mark_mid(a, 100.4, 303), self._mark_mid(b, 100.4, 303))
        self.assertEqual(a.snapshot(), b.snapshot())

    def test_profit_floor_ratchets_and_closes_at_observed_price_both_sides(self):
        for direction in (1, -1):
            with self.subTest(direction=direction):
                p = self._open(side="LONG" if direction == 1 else "SHORT")
                self.assertIsNone(self._mark_mid(p, 100 + direction*.12, 11))
                self.assertIsNone(p.position["net_floor"])
                self.assertIsNone(self._mark_mid(p, 100 + direction*.21, 12))
                self.assertTrue(p.position["trail_armed"])
                self.assertEqual(p.position["net_floor"], 0)
                self.assertIsNone(self._mark_mid(p, 100 + direction*.30, 13))
                floor = p.position["net_floor"]
                self.assertGreater(floor, 0)
                self.assertIsNone(self._mark_mid(p, 100 + direction*.29, 14))
                self.assertEqual(p.position["net_floor"], floor)
                restored = Portfolio50.restore(json.loads(json.dumps(p.snapshot())))
                self.assertEqual(restored.snapshot(), p.snapshot())
                r = self._mark_mid(restored, 100 + direction*.18, 15)
                self.assertEqual(r["reason"], "profit_protection")
                self.assertGreater(r["net"], 0)
                self.assertLess(r["net"], floor)
                mid = 100 + direction*.18
                quoted_exit = mid - direction*.01
                self.assertAlmostEqual(r["exit"], quoted_exit * (1 - direction*.0002))
                self.assertAlmostEqual(restored.realized_net, r["net"])
                self.assertAlmostEqual(restored.balance, 50 + r["net"])
                self.assertEqual(r["net_floor"], floor)
                self.assertIsNone(restored.position)

    def test_profit_floor_does_not_guarantee_break_even_after_quote_gap(self):
        p = self._open()
        self.assertIsNone(self._mark_mid(p, 100.21, 11))
        self.assertEqual(p.position["net_floor"], 0)
        r = self._mark_mid(p, 100.10, 12)
        self.assertEqual(r["reason"], "profit_protection")
        self.assertLess(r["net"], 0)
        self.assertAlmostEqual(r["exit"], 100.09 * .9998)
        self.assertAlmostEqual(r["net"], r["gross"] - r["fee"])

    def test_timeout_waits_for_fresh_quote(self):
        p = self._open()
        self.assertIsNone(self._mark_mid(p, 100, 309))
        before = p.snapshot()["position"]
        self.assertIsNone(p.mark("BTCUSDT", 99.99, 100.01, 309, 330))
        self.assertIsNone(p.mark("BTCUSDT", 100, 100.01, 308, 310))
        self.assertEqual(p.snapshot()["position"], before)
        result = self._mark_mid(p, 100, 400)
        self.assertEqual(result["reason"], "hold_timeout")
        self.assertEqual(result["time"], 400)
        self.assertEqual(result["seconds"], 390)
        self.assertEqual(result["max_hold_seconds"], 300)

    def test_hard_stop_target_force_and_risk_halt_precedence(self):
        for mid, force, reason in ((99.8, False, "stop"), (101, False, "target"),
                                   (99.8, True, "session_end"), (40, False, "risk_halt")):
            with self.subTest(reason=reason):
                p = self._open()
                self.assertIsNone(self._mark_mid(p, 100.21, 11))
                r = self._mark_mid(p, mid, 311, force=force)
                self.assertEqual(r["reason"], reason)
                self.assertAlmostEqual(r["exit"], (mid-.01)*.9998)

    def test_research_is_experimental_only_and_levels_are_capped(self):
        career = Portfolio50(career=True)
        self.assertIsNone(career.open("BTCUSDT", "LONG", 99.99, 100.01, 1, 1, exit_policy="research"))
        self.assertEqual(career.last_reason, "invalid_exit_policy")
        self.assertEqual(career.balance, 50)
        for kwargs in ({"stop_pct": .0016}, {"target_pct": .011}, {"trail_pct": .0011},
                       {"exit_policy": "bogus"}, {"stop_pct": float("nan")}):
            with self.subTest(kwargs=kwargs):
                p = Portfolio50()
                before = p.snapshot()
                self.assertIsNone(p.open("BTCUSDT", "LONG", 99.99, 100.01, 1, 1,
                                         **({"exit_policy": "research"} | kwargs)))
                before["last_reason"] = p.last_reason
                self.assertEqual(p.snapshot(), before)
        # Generic experiment portfolios may be configured above 25 notional,
        # but the new policy must not increase its own exposure cap.
        p = Portfolio50(max_notional=50)
        result = p.open("BTCUSDT", "LONG", 99.99, 100.01, 1, 1, exit_policy="research")
        self.assertLessEqual(result["notional"], 25 + 1e-12)
        self.assertLessEqual(result["estimated_stop_loss"], .25 + 1e-12)

    def test_corrupt_research_snapshot_rejected(self):
        p = self._open()
        self.assertIsNone(self._mark_mid(p, 100.3, 11))
        original = p.snapshot()
        for bad in ({"exit_policy": "legacy"}, {"max_hold_seconds": 301},
                    {"max_hold_seconds": True}, {"net_floor": 10},
                    {"best_net": 2}, {"stop_pct": .00151}, {"last_ts": 311}):
            with self.subTest(bad=bad):
                s = copy.deepcopy(original)
                s["position"].update(bad)
                with self.assertRaises(ValueError):
                    Portfolio50.restore(s)
        for key in ("exit_policy", "net_floor", "max_hold_seconds", "best_net"):
            s = copy.deepcopy(original)
            del s["position"][key]
            with self.assertRaises(ValueError):
                Portfolio50.restore(s)
        s = copy.deepcopy(original)
        s["params"]["career"] = True
        with self.assertRaises(ValueError):
            Portfolio50.restore(s)

    def test_research_snapshot_disarmed_works(self):
        p = self._open()
        self.assertIsNone(self._mark_mid(p, 100.12, 11))
        snapshot = json.loads(json.dumps(p.snapshot()))
        restored = Portfolio50.restore(snapshot)
        self.assertEqual(restored.snapshot(), snapshot)
        self.assertIsNone(restored.position["net_floor"])


if __name__ == "__main__":
    unittest.main()
