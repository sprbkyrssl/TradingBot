"""Integration tests for career persistence, policy isolation and API guardrails."""
from contextlib import closing
from decimal import Decimal
import json
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import autonomous50 as a
from app.main import app
from app.market50 import Quote
from app.portfolio50 import Portfolio50
from app.strategies50 import Decision
from app.record55 import Recorder


class Integration55(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict("os.environ", BQA_DB=self.tmp.name+"/forecasts.sqlite")
        self.env.start()
        self.globals = patch.multiple(a, WORKER=None, CURRENT=None, RECORDER=None)
        self.globals.start()
        a.STOP.clear()
        self.client = TestClient(app)

    def tearDown(self):
        a.STOP.clear()
        self.globals.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_career_carries_realized_balance_experiment_is_separate(self):
        state = a.new_state(30, 1000, mode="career")
        state["portfolio"] = Portfolio50(career=True).snapshot()
        state["status"] = "running"
        t = [1000.]
        session = a.Session(state, lambda: t[0], stop_event=threading.Event())
        entry = session.portfolio.open("BTCUSDT", "LONG", 100, 100, 1000, 1000, "trend")
        session.event(entry)
        t[0] = 1005.
        exit_event = session.portfolio.mark("BTCUSDT", 101, 101, 1005, 1005)
        session.event(exit_event)
        state["status"] = "done"
        session.checkpoint()
        first = self.client.get("/autonomous/career").json()
        self.assertAlmostEqual(first["closed_balance"], 50 + exit_event["net"])
        self.assertEqual(first["trades"], 1)
        # An independent experiment must never replace career history.
        trial = a.new_state(30, 2000)
        trial["status"] = "done"
        a.save(trial)
        self.assertAlmostEqual(self.client.get("/autonomous/career").json()["closed_balance"], first["closed_balance"])
        # Call the actual control API but stub the live worker (no network).
        class DummyThread:
            def __init__(self, **kwargs): pass
            def start(self): pass
            def is_alive(self): return False
        with patch.object(a.threading, "Thread", DummyThread):
            response = self.client.post("/autonomous/control?action=start&mode=career&record_market=false",
                                        headers={"X-Autonomous":"paper-only"})
        self.assertEqual(response.status_code, 200, response.text)
        second = response.json()
        self.assertEqual(second["mode"], "career")
        self.assertAlmostEqual(second["portfolio"]["initial"], first["closed_balance"])
        self.assertEqual(second["portfolio"]["params"]["max_notional"], 25)
        self.assertAlmostEqual(second["portfolio"]["peak_equity"], first["peak_equity"])
        self.assertFalse(second["portfolio"]["position"])

    def test_career_above_50_never_increases_position_limit_or_risk(self):
        p = Portfolio50(capital=60, career=True)
        event = p.open("BTCUSDT", "LONG", 100, 100, 1000, 1000)
        self.assertLessEqual(event["notional"], 25)
        self.assertLessEqual(event["estimated_stop_loss"], .25)
        self.assertEqual(Portfolio50.restore(p.snapshot()).snapshot(), p.snapshot())
        with self.assertRaises(ValueError):
            Portfolio50(capital=60, max_notional=30, career=True)
        with self.assertRaises(ValueError):
            Portfolio50(capital=60)
        p2 = Portfolio50(capital=60, career=True)
        p2._update_equity(58.49)
        self.assertTrue(p2.halted)
        self.assertFalse(p2.lifetime_halted)
        p2._update_equity(53.9)
        self.assertTrue(p2.lifetime_halted)

    def test_replay_does_not_modify_career_or_live_journal(self):
        state = a.new_state(30,1000)
        state["status"] = "done"
        a.save(state)
        recorder = Recorder(state)
        recorder.feed({"state":"streaming"}, 1000)
        for i in range(40):
            q=Quote("BTCUSDT", (1000+5*i)*1000, Decimal("100"),Decimal("100"),Decimal("100"),Decimal("100"))
            recorder.quote(q,1000+5*i)
        recorder.stop(1200)
        recorder.finish("done", 1200)
        before=a.load()
        url=f"/autonomous/replay/{state['id']}"
        self.assertEqual(self.client.post(url).status_code,400)
        response=self.client.post(url, headers={"X-Autonomous":"paper-only"})
        self.assertEqual(response.status_code,200,response.text)
        data=response.json()
        self.assertTrue(data["paper_only"])
        self.assertEqual(data["baseline"]["portfolio"]["initial"],50)
        self.assertEqual(data["adaptive"]["portfolio"]["initial"],50)
        self.assertEqual(a.load(),before)
        self.assertFalse(a.STOP.is_set())
        self.assertEqual(self.client.get("/autonomous/career").json()["closed_balance"],50)
        self.assertEqual(self.client.get("/autonomous/research").json()["eligible_sessions"],1)

    def test_adaptive_veto_not_baseline(self):
        q=Quote("BTCUSDT",1000_000,Decimal("100"),Decimal("100"),Decimal("10"),Decimal("10"))
        d=Decision("LONG","trend",.0005,.004,.0014,"candidate")
        for adaptive in (False, True):
            state=a.new_state(30,1000,mode="replay",adaptive_enabled=adaptive)
            state["status"]="running"
            session=a.Session(state,lambda:1000.,persist=lambda *args:None,stop_event=threading.Event())
            with patch.object(a,"evaluate",return_value=d):
                session.quote(q)
            self.assertEqual(session.pending is None,adaptive)
            self.assertEqual(session.regime_counts["unknown"],1)
