import json
import math
import unittest

from app.analytics50 import analyze_trades


FEE = 0.0005
SLIP = 0.0002


def trade(side="LONG", *, quote_entry=100, quote_exit=101, qty=1,
          strategy="trend", reason="target", seconds=10):
    direction = 1 if side == "LONG" else -1
    entry = quote_entry * (1 + direction * SLIP)
    exit_price = quote_exit * (1 - direction * SLIP)
    gross = direction * (exit_price - entry) * qty
    fee = (entry + exit_price) * qty * FEE
    return dict(event="exit", side=side, strategy=strategy, reason=reason,
                entry=entry, exit=exit_price, qty=qty, gross=gross, fee=fee,
                net=gross-fee, seconds=seconds)


class TestAnalytics(unittest.TestCase):
    def test_summary_and_grouping_from_iterable(self):
        a = trade()
        b = trade("SHORT", quote_entry=100, quote_exit=101, strategy="impulse",
                  reason="stop", seconds=15)
        c = trade("SHORT", quote_entry=101, quote_exit=100,
                  reason="trailing", seconds=25)
        result = analyze_trades(iter([{"event": "entry"}, a, b, c]),
                                fee_rate=FEE, slippage=SLIP)
        overall = result["overall"]
        self.assertEqual(result["input_exits"], 3)
        self.assertEqual(result["ignored_non_exits"], 1)
        self.assertEqual((overall["trades"], overall["wins"], overall["losses"],
                          overall["breakeven"]), (3, 2, 1, 0))
        self.assertAlmostEqual(overall["gross"], sum(x["gross"] for x in (a,b,c)))
        self.assertAlmostEqual(overall["fees"], sum(x["fee"] for x in (a,b,c)))
        self.assertAlmostEqual(overall["net"], sum(x["net"] for x in (a,b,c)))
        self.assertAlmostEqual(overall["expectancy"], overall["net"]/3)
        self.assertAlmostEqual(overall["win_rate"], 2/3)
        self.assertAlmostEqual(overall["profit_factor"], (a["net"]+c["net"])/-b["net"])
        self.assertEqual(overall["hold_seconds"]["median"],15)
        self.assertEqual(overall["hold_seconds"]["samples"],3)
        for groups in ("by_strategy", "by_side", "by_reason"):
            self.assertEqual(sum(x["trades"] for x in result[groups].values()), 3)
            self.assertAlmostEqual(sum(x["net"] for x in result[groups].values()),
                                   overall["net"])
        self.assertEqual(result["by_strategy"]["trend"]["trades"],2)
        self.assertEqual(result["by_side"]["SHORT"]["trades"],2)
        self.assertEqual(result["by_reason"]["target"]["wins"],1)
        json.dumps(result, allow_nan=False)

    def test_exact_double_cost_model_both_sides(self):
        for side in ("LONG", "SHORT"):
            with self.subTest(side=side):
                e = trade(side, quote_entry=123.4, quote_exit=124.6, qty=0.2)
                sign = 1 if side=="LONG" else -1
                entry = 123.4 * (1 + sign * 2 * SLIP)
                exit_price = 124.6 * (1 - sign * 2 * SLIP)
                gross = sign * (exit_price-entry)*0.2
                fees = (entry+exit_price)*0.2*2*FEE
                report = analyze_trades([e], fee_rate=FEE, slippage=SLIP)
                stress = report["expense_sensitivity"]
                self.assertEqual(stress["covered_trades"],1)
                self.assertEqual(stress["uncovered_trades"],0)
                self.assertAlmostEqual(stress["stress_gross"],gross)
                self.assertAlmostEqual(stress["stress_fees"],fees)
                self.assertAlmostEqual(stress["stress_net"],gross-fees)
                self.assertLess(stress["stress_net"],e["net"])
                self.assertAlmostEqual(stress["net_delta"],gross-fees-e["net"])

    def test_no_assumptions_for_missing_or_wrong_parameters(self):
        a = trade()
        for params in ({}, {"fee_rate": FEE/2, "slippage": SLIP},
                       {"fee_rate": FEE, "slippage": math.nan}):
            report = analyze_trades([a], **params)
            self.assertEqual(report["overall"]["trades"],1)
            self.assertEqual(report["expense_sensitivity"]["covered_trades"],0)
            self.assertEqual(report["expense_sensitivity"]["uncovered_trades"],1)
            self.assertIsNone(report["expense_sensitivity"]["stress_net"])

    def test_partial_stress_coverage_does_not_use_all_recorded_net(self):
        a = trade()
        b = trade()
        b["fee"] *= 0.5
        b["net"] = b["gross"]-b["fee"]
        result = analyze_trades([a,b],fee_rate=FEE,slippage=SLIP)
        stress = result["expense_sensitivity"]
        self.assertEqual(stress["covered_trades"],1)
        self.assertEqual(stress["uncovered_trades"],1)
        self.assertAlmostEqual(stress["recorded_net_covered"],a["net"])
        self.assertAlmostEqual(stress["net_delta"],stress["stress_net"]-a["net"])
        self.assertAlmostEqual(result["overall"]["net"],a["net"]+b["net"])

    def test_overall_zero_fee_and_slip_scenario_is_identity(self):
        a = dict(event="exit", strategy="test", side="LONG", reason="target",
                 qty=2, entry=100, exit=101, gross=2, fee=0, net=2, seconds=3)
        result = analyze_trades([a],fee_rate=0,slippage=0)
        self.assertEqual(result["expense_sensitivity"]["stress_net"],2)
        self.assertEqual(result["expense_sensitivity"]["net_delta"],0)
        self.assertIsNone(result["overall"]["profit_factor"])

    def test_ignore_malformed_exits_no_duration_invention(self):
        a = trade()
        a.pop("seconds")
        a.pop("strategy")
        good = trade()
        bad = dict(good, net=10)
        invalid = [bad, dict(good, fee=-1), dict(good, qty=True),
                   dict(good, exit=math.inf), dict(good, side="BUY"),
                   dict(good, gross=100)]
        result = analyze_trades([a, *invalid, "not an event", None, {"event":"entry"}],
                                fee_rate=FEE,slippage=SLIP)
        self.assertEqual(result["invalid_exits"],len(invalid))
        self.assertEqual(result["invalid_events"],2)
        self.assertEqual(result["overall"]["trades"],1)
        self.assertEqual(result["overall"]["hold_seconds"]["samples"],0)
        self.assertIsNone(result["overall"]["hold_seconds"]["median"])
        self.assertEqual(result["by_strategy"]["unknown"]["trades"],1)
        json.dumps(result,allow_nan=False)

    def test_empty_sample_is_json_safe(self):
        result = analyze_trades([],fee_rate=FEE,slippage=SLIP)
        self.assertEqual(result["overall"]["trades"],0)
        self.assertEqual(result["overall"]["net"],0)
        self.assertIsNone(result["overall"]["win_rate"])
        self.assertIsNone(result["overall"]["profit_factor"])
        self.assertIsNone(result["overall"]["expectancy"])
        self.assertIsNone(result["expense_sensitivity"]["stress_net"])
        json.dumps(result, allow_nan=False)

    def test_nonfinite_aggregate_is_json_safe(self):
        # Every event is numerically finite, but their aggregate overflows.
        e = dict(event="exit",strategy="test", side="LONG", reason="target",
                 qty=1, entry=1, exit=1e308,gross=1e308,fee=0,net=1e308,seconds=1)
        result=analyze_trades([e,e],fee_rate=0,slippage=0)
        self.assertEqual(result["overall"]["trades"],2)
        self.assertIsNone(result["overall"]["net"])
        json.dumps(result,allow_nan=False)
