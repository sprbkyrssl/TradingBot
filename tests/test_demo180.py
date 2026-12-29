import unittest,tempfile,os,sqlite3
from contextlib import closing
from unittest.mock import patch
from decimal import Decimal as D
from fastapi import HTTPException
from app import demo110 as b,demo120 as bot, risk180 as risk,learn180 as ml,observe180 as obs
from tests.test_demo120 import row
from tests.test_demo110 import plan,contract,quote,mark,signal
from tests import test_demo161 as old
T=1800000000000

class Risk(unittest.TestCase):
    def test_daily(self):
        a=[dict(closed=T,net=str(v)) for v in [-2.2,-6.49,-1.03,20]]
        self.assertTrue(risk.budget(a,T,10)["blocked"])
        self.assertFalse(risk.budget(a,T+risk.DAY,10)["blocked"])
        self.assertTrue(risk.budget([dict(state="protected",risk=1),dict(closed=T,net="-9")],T,10)["blocked"])
    def test_pair(self):
        losing=dict(symbol="HOME",net="-7.8",closed=T)
        self.assertTrue(risk.lock("HOME",1,{},[],[losing],T+1))
        self.assertFalse(risk.lock("HOME",1,{},[],[losing],T+910000))
        self.assertTrue(risk.lock("HOME",1,{},[],[losing]*2,T+910000))
    def test_corr(self):
        r=dict(samples=[(i,100+i%3,101+i%3) for i in range(30)])
        self.assertEqual(risk.lock("A",1,{"A":r,"B":r},[dict(symbol="B",direction=1)],[],T),"correlated_position")
    def test_mark(self):
        t=plan()
        m=dict(symbol=t["symbol"],time=T,markPrice=t["stop"])
        self.assertEqual(risk.mark(t,dict(mark=m),T),"trigger_too_close")
        self.assertEqual(risk.mark(t,dict(mark=m),T+3000),"mark_stale")
    def test_limits(self):
        for side in ("LONG","SHORT"):
            t=b.make_plan("BTCUSDT",contract(),quote(),mark(),signal(side),D(".0005"),D(".0001"),D(100),D(".004"),50,D(100000),management=dict(trial180=True,volatility=D(".001"),profile="active"))
            self.assertEqual(t["leverage"],5)
            self.assertLessEqual(D(t["margin"]),25)
            self.assertLessEqual(D(t["qty"])*(abs(D(t["price"])-D(t["stop"]))+D(t["price"])*D(t["cost"])),1)
    def test_market(self):
        for side,k in (("LONG",1),("SHORT",-1)):
            r=row(T,k);r.update(btc={"60":-.01*k},eth={"60":-.01*k})
            self.assertEqual(obs.features(r,signal(side))[0],"market_reversal")
    def test_persist(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,BQA_DB=d+"/test"):
            x=obs.Observer();x.step(T,{"x":row(T)},[("x",signal())],{})
            for h in obs.H:x.step(T+h*1000,{"x":row(T+h*1000)},[],{})
            with closing(sqlite3.connect(d+"/test")) as db:
                a=db.execute("select horizon,net,reverse from research180 order by horizon").fetchall()
                self.assertEqual(tuple(v[0] for v in a),obs.H)
                self.assertTrue(all(v[1]+v[2]<0 for v in a))
    def test_ml(self):
        self.assertEqual(ml.fit([])["status"],"collecting")
        data=[(i*200000,[(-1)**i]*11,(-1)**i*.01) for i in range(600)]
        m=ml.fit(data)
        self.assertEqual(m["status"],"eligible")
        self.assertLess(data[m["train"]-1][0]+62000,m["cut"])
        self.assertTrue(ml.veto(m,[-1]*11,m["last"]))
        self.assertFalse(ml.veto(m,[-1]*11,m["last"]+8*risk.DAY))

class Protection(unittest.TestCase):
    setUp=old.Recovery.setUp
    wire=old.Recovery.wire
    def setup_plan(self):
        t=self.t
        t.update(engine_version="1.8.3",qty=".6",leverage=5,margin="12",risk="1")
        self.post.update(executedQty=".6")
    def test_observe(self):
        self.setup_plan()
        self.e.observe_only=True
        with self.assertRaises(HTTPException):self.e.enter((),self.t)
        self.assertFalse(self.calls)
    def test_2021(self):
        self.setup_plan()
        self.e.observe_only=False
        def fake(pair,method,path,**kw):
            if path==b.ALGO:raise HTTPException(502,"(Binance code -2021)")
            return self.wire(pair,method,path,**kw)
        with patch.object(b,"signed",side_effect=fake),patch.object(self.e.hub,"view",return_value={"BTCUSDT":dict(mark=mark())}):
            with self.assertRaises(HTTPException):self.e.enter((),self.t)
        self.assertEqual(self.t["guard_error"],"-2021")
        self.assertEqual(b.state()["mode"],"paused")
        self.assertEqual(self.calls[-1][2]["reduceOnly"],"true")

class Streams(unittest.TestCase):
    def test_replace_only_dead_thread(self):
        from app.stream120 import Feeds
        from threading import RLock
        from types import SimpleNamespace
        feeds=Feeds(SimpleNamespace(lock=RLock()))
        feeds.run=lambda route:feeds.stop.wait(5)
        try:
            feeds.start()
            alive=feeds.threads[:]
            feeds.start()
            self.assertEqual(alive,feeds.threads)
            feeds.threads.append(SimpleNamespace(is_alive=lambda:False))
            feeds.start()
            self.assertEqual(alive,feeds.threads)
        finally:feeds.close()
