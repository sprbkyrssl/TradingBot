import unittest, os
from unittest.mock import Mock, patch
from types import SimpleNamespace as NS
from fastapi import HTTPException
from app import demo110 as b, edge170 as e, intelligence160 as intel
from app.stream120 import Book
from tests import test_demo161 as old
from tests.test_demo140 import guards
from tests.test_demo110 import plan
from reconcile170 import check

class Entry(unittest.TestCase):
    setUp=old.Recovery.setUp
    def wire(self,pair,method,path,**kw):
        if path==b.ORDER and method=="DELETE":
            self.calls.append((method,path,kw))
            self.r["status"]="CANCELED"
            return {}
        if path==b.ALGOS:return guards(self.t)
        return old.Recovery.wire(self,pair,method,path,**kw)
    def setup_gtx(self,qty="0"):
        self.t.update(engine_version="1.7.0",entry_type="GTX")
        self.r.update(timeInForce="GTX",type="LIMIT",price=self.t["price"],origQty=self.t["qty"],
                      reduceOnly=False,status="NEW" if qty=="0" else "PARTIALLY_FILLED",executedQty=qty)
    def test_cancel(self):
        self.setup_gtx()
        self.e.enter((),self.t)
        self.assertEqual(self.t["state"],"done")
        self.assertEqual([x[0] for x in self.calls],["POST","GET","DELETE","GET"])
    def test_partial(self):
        self.setup_gtx("5")
        self.e.enter((),self.t)
        self.assertEqual(self.t["state"],"protected")
        self.assertEqual(self.t["filled"],"5")
        self.assertTrue(self.t["partial_entry"])
    def test_unknown(self):
        self.setup_gtx()
        self.r["symbol"]="OTHER"
        with self.assertRaises(Exception):self.e.enter((),self.t)
        self.assertEqual(b.state()["mode"],"paused")
        self.assertEqual(b.trades()[0]["state"],"pending")
        self.assertNotIn("DELETE",[x[0] for x in self.calls])
    def test_explicit(self):
        self.t["engine_version"]="1.7.0"
        self.post=HTTPException(502,"(Binance code -1111)")
        self.e.enter((),self.t)
        self.assertEqual(self.t["state"],"done")
        self.assertEqual(len(self.calls),1)
    def test_missing(self):
        self.t["engine_version"]="1.7.0"
        with patch.object(b,"signed",side_effect=[HTTPException(502,"unknown"),HTTPException(502,"(Binance code -2013)")]):
            with self.assertRaises(HTTPException):self.e.enter((),self.t)
        self.assertEqual(b.trades()[0]["lookup_error"],-2013)
        self.assertEqual(b.state()["mode"],"paused")

class Economic(unittest.TestCase):
    def setUp(self):
        self.r=dict(book=Book("BTCUSDT",b.now(),99.99,100.01,10,10,1))
        self.d=NS(strategy="trend",side="LONG",gross_move=.007,stressed_cost=.002)
    def test_weak(self):
        self.d.gross_move=.002
        self.assertEqual(e.assess(self.r,self.d)["reason"],"net_edge_insufficient")
    def test_opposed(self):
        self.r.update(btc={"300":-.01},breadth=-.8)
        self.assertEqual(e.assess(self.r,self.d)["reason"],"btc_market_conflict")
        self.d.side="SHORT"
        self.assertEqual(e.assess(self.r,self.d)["reason"],"pass")
    def test_warm(self):
        history=[(i,100,100) for i in range(901)]
        self.assertEqual(len(e.contexts(history,900000)),3)
        self.assertFalse(e.contexts(history,910000))
    def test_compatible(self):
        t=dict(engine_version="1.6.1",net="1",entry="100",filled="1",strategy="trend",direction=1,verified_ms=1)
        self.assertEqual(intel.outcomes([t,t|dict(execution_fault="unknown"),t|dict(verified_ms=None)])["trend",1]["n"],1)
    def test_price(self):
        t=plan()
        t.update(gtx_supported=True,commission_rates={"maker":".0002","taker":".0005"})
        with patch.dict(os.environ,BQA_DEMO_GTX_ENTRY="1"):e.plan(t,self.r,self.d,{})
        self.assertEqual(t["entry_type"],"GTX")
        t.update(target=t["price"])
        with self.assertRaises(Exception):e.plan(t,self.r,self.d,{})
    def test_shadow(self):
        s=e.Shadow()
        start=b.now()
        s.step(start,{"BTCUSDT":self.r},[("BTCUSDT",self.d)])
        self.assertFalse(s.report)
        s.step(start+60000,{"BTCUSDT":dict(book=Book("BTCUSDT",start+60000,101,101,10,10,2))},[])
        self.assertEqual(s.report[0]["n"],1)
        self.assertGreater(s.report[0]["mean"],0)

class Offline(unittest.TestCase):
    def setUp(self):
        self.b=m=Mock()
        m.demo.HOST=m.HOST=b.HOST
        m.require=b.require
        m.num=b.num
        self.now=b.now()
        self.t=dict(id="bqa11abc",symbol="ETHWUSDT",opened=self.now-90000000)
        m.demo.clock.return_value=self.now
        m.snapshot.return_value=dict(positions={},orders=0)
        m.REGULAR,m.ALGOS,m.ORDER,m.TRADES=b.REGULAR,b.ALGOS,b.ORDER,b.TRADES
        m.demo._send.return_value=[]
        self.fills=[]
        def fake(pair,method,path,**kw):
            self.assertEqual(method,"GET")
            if path==b.ORDER:raise HTTPException(502,"(Binance code -2013)")
            return self.fills if path==b.TRADES else []
        m.signed.side_effect=fake
    def run_check(self):check(self.b,(),self.t,self.now)
    def test_flat(self):
        self.run_check()
        self.assertEqual(self.b.demo._send.call_count,2)
    def test_fills(self):
        self.fills.append({})
        with self.assertRaises(Exception):self.run_check()
    def test_position(self):
        self.b.snapshot.return_value["positions"]={"ETHWUSDT":1}
        with self.assertRaises(Exception):self.run_check()
    def test_clock(self):
        self.b.demo.clock.return_value-=5000
        with self.assertRaises(Exception):self.run_check()
    def test_wrong_endpoint(self):
        self.b.demo.HOST="invalid"
        with self.assertRaises(Exception):self.run_check()

class Incident(unittest.TestCase):
    def test_double_check_and_backup(self):
        import reconcile170 as repair
        import tempfile,sys,sqlite3,json
        from contextlib import closing
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,BQA_DB=d+"/inc.sqlite"),patch.object(sys,"path",sys.path.copy()):
            self.addCleanup(os.chdir,os.getcwd())
            root=Path.cwd()
            pair=("local-test","mock")
            b.put_state(dict(mode="paused",identity=b.identity(pair)))
            t=plan()
            t.update(engine_version="1.6.1",execution_fault="lookup_unresolved",recovery_reason="transport")
            b.save(t,"pending","unknown",create=True)
            argv=["reconcile170.py","--root",str(root)]
            with patch("updates.install161.stop_check"),patch.object(b.demo,"require_on"),patch.object(b.demo,"credentials",return_value=pair),patch.object(repair,"check") as trace,patch("time.sleep"),patch.object(sys,"argv",argv),patch("builtins.print"):
                # Keep the backup in the temporary project.
                argv[-1]=d
                try:
                    repair.main()
                    self.assertEqual(b.trades(),[t])
                    argv.append("--confirm-flat")
                    repair.main()
                    self.assertEqual(trace.call_count,4)
                    self.assertFalse(b.trades())
                    self.assertNotIn("net",b.trades(False)[0])
                    backup=next((Path(d)/".update-backups").glob("*.sqlite"))
                    with closing(sqlite3.connect(backup)) as db:
                        self.assertEqual(json.loads(db.execute("SELECT payload FROM demo110_trades").fetchone()[0]),t)
                finally:os.chdir(root)
