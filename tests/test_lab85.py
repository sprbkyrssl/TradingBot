import copy
import math
import tempfile
import threading
import unittest
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch
from fastapi.testclient import TestClient

from app import autonomous50 as a
from app import record55 as r
from app import lab85 as lab
from app.execution85 import replay_portfolio
from app.main import app
from app.market50 import Quote
from app.strategies50 import Decision


def q(t, p, qty="100"):
    p = Decimal(str(p))
    return Quote("BTCUSDT", int(t*1000), p, p, Decimal(qty), Decimal(qty))


class Lab85Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "records"

    def tearDown(self):
        self.tmp.cleanup()

    def capture(self, start, *, complete=True):
        state = a.new_state(30, start)
        state.update(engine_version="0.55.0", mode="career", universe=1)
        rec = r.Recorder(state, self.root)
        rec.feed({"state": "streaming"}, start)
        for i in range(16):
            t = start + i*5
            rec.quote(q(t, 100 + i*.07), t)
        rec.stop(start+76)
        rec.quote(q(start+80, 101.1), start+80)
        rec.feed({"state": "stopped"}, start+81)
        rec.finish("done" if complete else "interrupted", start+81)
        return rec.run_id

    def test_chronological_lab_on_legacy_files_no_db_network_or_mutation(self):
        training = [self.capture(t) for t in (1000., 3000., 5000.)]
        validation = [self.capture(t) for t in (7000., 9000.)]
        before = {p.name:p.read_bytes() for p in self.root.iterdir()}
        with patch.object(a, "save", side_effect=AssertionError("DB mutation")), patch.object(a, "discover_symbols", side_effect=AssertionError("network")):
            report = lab.run_lab(training, validation, root=self.root)
        self.assertTrue(report["complete"], report["reason"])
        self.assertEqual(report["evidence"]["record_ids"], training)
        self.assertLess(report["evidence"]["as_of"], 7000)
        self.assertFalse(report["assessment"]["criteria_met"])
        self.assertFalse(report["assessment"]["real_trading_ready"])
        for row in report["validation"]:
            self.assertEqual(len({row[k]["coverage"]["stream_sha256"] for k in ("fixed","learned","stress")}), 1)
            self.assertEqual(row["stress"]["execution_scenario"], "stress")
            self.assertEqual(row["stress"]["execution_settings"]["entry_delay"], 7)
        self.assertEqual(before, {p.name:p.read_bytes() for p in self.root.iterdir()})

    def test_invalid_overlap_or_future_training_or_partial(self):
        training = [self.capture(t) for t in (1000., 3000., 5000.)]
        earlier = self.capture(2000.)
        overlapping = self.capture(5050.)
        partial = self.capture(7000., complete=False)
        for ids, reason in (([earlier], "lab_validation_not_later"),
                            ([overlapping], "lab_overlapping_periods"),
                            ([partial], "lab_recording_not_complete")):
            report = lab.run_lab(training, ids, root=self.root)
            self.assertFalse(report["complete"])
            self.assertEqual(report["reason"], reason)
            self.assertIsNone(report["aggregates"])
            self.assertIsNone(report["evidence"])
        with self.assertRaises(r.RecordingError):
            lab.run_lab(training, [training[0]], root=self.root)
        with self.assertRaises(r.RecordingError):
            lab.run_lab([True, 2, 3], [5], root=self.root)
        report = lab.run_lab(training,[earlier],root=self.root,max_seconds=1e-15)
        self.assertFalse(report["complete"])
        self.assertIsNone(report["aggregates"])

    def test_veto_threshold_uses_only_confirmed_negative_training(self):
        # Mock the single replay validity predicate to isolate the rule;
        # real replay coverage is exercised separately above.
        def evidence(i, trades, net):
            return dict(record_id=i, started=i*100., source_finished_at=i*100.+50,
                        adaptive_enabled=False,research_enabled=False,execution_scenario="standard",
                        coverage=dict(first_receipt=i*100.,last_receipt=i*100.+50),
                        statistics=dict(by_strategy={"trend":dict(trades=trades,net=net,
                                      expense_sensitivity=dict(covered_trades=trades,stress_net=net-1))}))
        rows=[evidence(i,14,-.5) for i in (1,2,3)]
        with patch.object(lab,"_valid",return_value=True):
            self.assertEqual(lab.train_vetoes(rows)["strategies"]["trend"]["status"],"veto")
            mixed=copy.deepcopy(rows)
            mixed[0]["statistics"]["by_strategy"]["trend"]["net"]=.01
            self.assertEqual(lab.train_vetoes(mixed)["strategies"]["trend"]["status"],"monitor")
            fewer=[evidence(i,10,-.5) for i in (1,2,3)]
            self.assertEqual(lab.train_vetoes(fewer)["strategies"]["trend"]["status"],"insufficient")

    def test_replay_only_stress_and_delayed_confirmation(self):
        state=a.new_state(30,1000.,mode="replay")
        state["portfolio"]=replay_portfolio("stress").snapshot()
        state["execution_scenario"]="stress"
        state["status"]="running"
        now=1000.
        with self.assertRaises(ValueError):
            a.Session(state,lambda:now,persist=lambda *_:None)
        session=a.Session(state,lambda:now,persist=lambda *_:None,stop_event=threading.Event(),replay=True)
        fixed=Decision("LONG","trend",.001,.005,.001,"candidate",stressed_cost=.003,stressed_score=.001,target_move=.003)
        with patch.object(a,"evaluate",return_value=fixed):
            session.quote(q(now,100))
            self.assertIsNotNone(session.pending)
            now=1005.
            session.quote(q(now,100))
            self.assertIsNone(session.portfolio.position)
            now=1010.
            session.quote(q(now,100))
            self.assertIsNotNone(session.portfolio.position)
        self.assertEqual(session.portfolio.params["fee_rate"],.001)
        self.assertEqual(session.portfolio.params["slippage"],.0004)
        self.assertLessEqual(session.portfolio.position["notional"],25)
        self.assertGreaterEqual(state["events"][-1]["observed_at"]-state["events"][-1]["decision_at"],7)

    def test_api_guard(self):
        client=TestClient(app)
        self.assertEqual(client.get("/autonomous/lab").status_code,200)
        self.assertEqual(client.post("/autonomous/lab/run",json={}).status_code,400)
        self.assertEqual(client.post("/autonomous/lab/run",json={},headers={"X-Autonomous":"paper-only"}).status_code,422)
        with patch.object(a,"WORKER") as worker:
            worker.is_alive.return_value=True
            self.assertEqual(client.post("/autonomous/lab/run",json={"train_ids":[1,2,3],"validation_ids":[4]},
                                         headers={"X-Autonomous":"paper-only"}).status_code,409)
