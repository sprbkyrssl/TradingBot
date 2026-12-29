import unittest,os,tempfile,sqlite3
from unittest.mock import patch
from decimal import Decimal as D
from dataclasses import replace
from types import SimpleNamespace
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import app
from app import demo110 as b,demo120 as e,telemetry160 as log,observe180 as obs
from tests.test_demo110 import signal,contract,quote,mark
from tests.test_demo120 import row

class Demo182(unittest.TestCase):
    def setUp(self):
        self.db=self.enterContext(tempfile.TemporaryDirectory())+"/tests.db"
        self.enterContext(patch.dict(os.environ,BQA_DB=self.db))
    def refresh(self,side,gate="pass"):
        worker=e.Engine()
        worker.profile="active"
        d=signal()
        new=replace(d,side=side,strategy="trend",reason="experimental_signal")
        health=dict(streams={k:dict(connected=True,last=b.now()) for k in ("broad","depth","market")})
        with patch.object(worker.hub,'status',return_value=health),patch.object(worker.hub,'view',return_value={"X":{"book":True}}),patch.object(e.intelligence160,'evaluate',return_value=SimpleNamespace(decision=new,regime="up",details=[])),patch.object(obs,'features',return_value=(gate,[])),patch.object(e.edge170,'assess',return_value={"reason":"pass"}):
            return worker.revalidate_signal("X",d,D(".0005"),D(0))
    def test_switch(self):
        self.assertEqual(self.refresh("LONG").strategy,"trend")
    def test_reject(self):
        for side,gate in [('HOLD','pass'),('SHORT','pass'),('LONG','depth_reversal')]:
            with self.assertRaises(HTTPException):self.refresh(side,gate)
    def test_split(self):
        log.event(1,"X","initial_plan","stop_tick_outside_risk",123)
        for i in range(40):log.event(i+2,"*","blocked","stream_not_ready",0)
        with sqlite3.connect(self.db) as db:
            self.assertEqual([x["symbol"] for x in log.attempts(db)],["X"])
            self.assertEqual(len(log.recent(db)),30)
    def test_limits(self):
        for side,ref in [('LONG','99.48'),('SHORT','100.52')]:
            t=b.make_plan("BTCUSDT",contract(),quote(),dict(mark(),markPrice=ref),signal(side),D(".0005"),D(".0001"),D(100),D(".004"),50,D(100000),management=dict(trial180=True,volatility=D(".001"),profile="active"))
            self.assertLessEqual(abs(D(t['price'])-D(t['stop'])),D(t['price'])*D('.006'))
            self.assertGreater(t['direction']*(D(ref)-D(t['stop'])),D(ref)*D('.0005'))
    def test_rotated(self):
        o=obs.Observer()
        t=1800000000000
        o.step(t,{"X":row(t)},[("X",signal())],{})
        end=t+14400000
        o.step(end,{},[],{},{"X":row(end)["book"]})
        self.assertEqual(o.report[0][:3],(14400,1,1))
    def test_ui(self):
        c=TestClient(app)
        self.assertIn("checks182",c.get("/demo182").text)
        r=c.get("/demo120/status",headers={"X-BQA-Demo":"testnet"}).json()
        for k in ("routes182","attempts182","coverage182","last182"):self.assertIn(k,r)
