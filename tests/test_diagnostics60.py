import tempfile
import threading
import math
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import autonomous50 as a
from app.diagnostics60 import diagnose_exits, diagnose_hours
from app.main import app
from app.market50 import Quote
from decimal import Decimal


class Diagnostics60Tests(unittest.TestCase):
    def test_hourly_boundary_and_invalid(self):
        def event(t, net):
            return dict(event="exit", observed_at=t, net=net, fee=.025)
        s = diagnose_hours([event(1001, .1), event(4599, -.05), event(4600, -.03),
                            event(11800, .08), event(999, 1), event(1000, float("nan")),
                            dict(event="entry")], 1000)
        self.assertEqual(s["covered_exits"], 4)
        self.assertEqual(s["invalid_exits"], 2)
        self.assertEqual([x["hour"] for x in s["hours"]], [1, 2, 4])
        self.assertAlmostEqual(sum(x["net"] for x in s["hours"]), .10)
        self.assertAlmostEqual(sum(x["fees"] for x in s["hours"]), .10)

    def test_observed_peak_and_quick_stop(self):
        s = diagnose_exits([dict(event="exit", net=-.05, best_net=.02, seconds=30, reason="stop"),
                            dict(event="exit", net=.03, best_net=.04, reason="hold_timeout"),
                            dict(event="exit", net=1, best_net=0), dict(event="entry")])
        self.assertEqual(s["closed_exits"], 3)
        self.assertEqual(s["excursion_covered"], 2)
        self.assertEqual(s["positive_peak_negative_exit"], 1)
        self.assertAlmostEqual(s["observed_peak_to_exit_difference"], .07)
        self.assertEqual(s["quick_stops_30s"], 1)
        self.assertEqual(s["hold_timeouts"], 1)

    def test_research_cannot_be_used_for_career(self):
        with self.assertRaises(ValueError):
            a.new_state(30, 1000, mode="career", adaptive_enabled=True, research_enabled=True)
        with self.assertRaises(ValueError):
            a.new_state(30, 1000, research_enabled=True)
        with tempfile.TemporaryDirectory() as td, patch.dict("os.environ", BQA_DB=td+"/db.sqlite"):
            client = TestClient(app)
            response = client.post("/autonomous/control?action=start&mode=career&adaptive=true&research_enabled=true",
                                   headers={"X-Autonomous": "paper-only"})
            self.assertEqual(response.status_code, 422)
            self.assertEqual(client.get("/autonomous/runs").json(), [])

    def test_historical_legacy_report(self):
        with tempfile.TemporaryDirectory() as td, patch.dict("os.environ", BQA_DB=td+"/db.sqlite"):
            s = a.new_state(30, 1000.)
            s.update(engine_version="0.55.0", status="done", event_count=1)
            a.save(s, dict(event="exit", observed_at=1100, net=-.02, best_net=.01, fee=.025))
            s2 = a.new_state(30, 3000.)
            s2.update(status="done")
            a.save(s2)
            client = TestClient(app)
            self.assertEqual([r["id"] for r in client.get("/autonomous/runs").json()], [3000000, 1000000])
            r = client.get("/autonomous/runs/1000000/export").json()
            self.assertEqual(r["engine_version"], "0.55.0")
            self.assertEqual(r["statistics"]["hourly_exits"]["covered_exits"], 1)
            self.assertEqual(r["statistics"]["exit_diagnostics"]["positive_peak_negative_exit"], 1)

    def test_research_session_fills_only_after_confirmation(self):
        s = a.new_state(30, 1000., adaptive_enabled=True, research_enabled=True)
        s["status"] = "running"
        now = 1000.
        session = a.Session(s, lambda: now, persist=lambda *_: None, stop_event=threading.Event())
        saw_pending = False
        for i in range(45):
            now = 1000. + i*5
            p = Decimal(str(100*math.exp(.0005*i)))
            session.quote(Quote("BTCUSDT", int(now*1000), p, p, Decimal(10), Decimal(10)), now)
            if session.pending:
                saw_pending = True
            if session.portfolio.position:
                break
        self.assertTrue(saw_pending)
        self.assertIsNotNone(session.portfolio.position)
        entry = s["events"][-1]
        self.assertEqual(entry["event"], "entry")
        self.assertGreater(entry["quote_time"], entry["signal_quote_time"])
        self.assertEqual(session.portfolio.position["exit_policy"], "research")
        self.assertLessEqual(session.portfolio.position["notional"], 25)
