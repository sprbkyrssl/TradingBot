import os
import unittest
import tempfile
from decimal import Decimal as D
from unittest.mock import patch,Mock
from fastapi import HTTPException
from app import demo110 as b,demo120 as engine,fill161 as f,testnet as demo
from tests.test_demo110 import plan
from tests.test_demo140 import guards

class Recovery(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ,BQA_DB=tmp.name+"/db"))
        self.e=engine.Engine()
        self.t=t=plan()
        t.update(engine_version="1.6.1",management_version="1.6.1",profile="active")
        self.r=dict(clientOrderId=t["id"],symbol=t["symbol"],side=t["side"],status="FILLED",
                    executedQty=t["qty"],avgPrice=t["price"],orderId=31)
        self.orders=guards(t)
        self.post=self.r.copy()
        self.calls=[]
        self.enterContext(patch.object(b,"signed",side_effect=self.wire))
        b.put_state(dict(mode="running"))

    def wire(self,pair,method,path,**k):
        self.calls.append((method,path,k))
        if path==b.ORDER:
            if method=="GET":
                self.assertEqual(k["origClientOrderId"],self.t["id"])
                return self.r
            if k.get("reduceOnly"):
                self.assertEqual(k["reduceOnly"],"true")
                return dict(clientOrderId=k["newClientOrderId"],status="FILLED")
            self.assertEqual(b.trades()[0]["state"],"pending")
            if isinstance(self.post,Exception):raise self.post
            return self.post
        if path==b.TRADES:
            return [dict(symbol=self.t["symbol"],side="BUY",qty=self.t["qty"],price=self.t["price"],orderId=31)]
        if path==b.ALGO:return dict(clientAlgoId=k["clientAlgoId"],algoStatus="NEW")
        if path==b.ALGOS:return self.orders
        self.fail(path)

    def check_recovered(self):
        self.e.enter((),self.t)
        self.assertEqual(self.t["state"],"protected")
        self.assertTrue(self.t["verified_ms"])
        self.assertEqual([m for m,p,k in self.calls if p==b.ORDER],["POST","GET"])
        self.assertEqual(len([p for m,p,k in self.calls if p==b.ALGO]),2)

    def test_malformed_quantity(self):
        del self.post["executedQty"]
        self.check_recovered()
        self.assertEqual(self.t["recovery_reason"],"executedQty")

    def test_missing_order_id(self):
        del self.post["orderId"]
        self.check_recovered()

    def test_timeout(self):
        self.post=HTTPException(502,"unknown")
        self.check_recovered()

    def test_vwap(self):
        del self.post["avgPrice"],self.r["avgPrice"]
        self.check_recovered()
        self.assertEqual(D(self.t["entry"]),D(self.t["price"]))

    def test_restart_no_second_entry(self):
        b.save(self.t,"pending","fixture",True)
        self.e.reconcile((),self.t,dict(amount=D(self.t["qty"])),[],False)
        self.assertEqual(self.t["state"],"protected")
        self.assertEqual([m for m,p,k in self.calls if p==b.ORDER],["GET"])

    def test_unknown_stays_pending_and_pauses(self):
        self.post={}
        self.r["clientOrderId"]="foreign"
        with self.assertRaises(HTTPException):self.e.enter((),self.t)
        self.assertEqual(b.state()["mode"],"paused")
        self.assertEqual(b.trades()[0]["state"],"pending")
        self.assertEqual(len(self.calls),2)

    def test_partial_guard_emergency(self):
        self.orders.pop()
        with self.assertRaises(HTTPException):self.e.enter((),self.t)
        self.assertEqual(self.t["state"],"closing")
        self.assertEqual(self.calls[-1][2]["reduceOnly"],"true")
        self.assertEqual(b.state()["mode"],"paused")

    def test_guard_fields(self):
        for key,value in dict(quantity="0",triggerPrice="0",reduceOnly=False,algoStatus="CANCELED",side="BUY",workingType="CONTRACT_PRICE").items():
            self.assertFalse(f.verified(self.t|dict(filled=self.t["qty"]),[self.orders[0]|{key:value},self.orders[1]]))

    def test_fok_expired(self):
        self.post.update(status="EXPIRED",executedQty="0")
        self.e.enter((),self.t)
        self.assertEqual(self.t["state"],"done")
        self.assertEqual(len(self.calls),1)

    def test_connection_reuse_cycle_only(self):
        with patch.object(demo.http.client,"HTTPSConnection") as factory:
            for _ in range(2):
                with demo.cycle_clock():
                    with demo.transport() as a:pass
                    with demo.transport() as c:self.assertIs(a,c)
            self.assertEqual(factory.call_count,2)
            self.assertEqual(factory.return_value.close.call_count,2)

    def test_preload_uses_only_read_routes(self):
        self.e.profile="active"
        self.e.stop_entries.clear()
        self.e.meta={"BTCUSDT":{}}
        self.e.analysis_stats=dict(at=b.now(),top=[dict(symbol="BTCUSDT")])
        with patch.object(b,"signed",side_effect=[{},[dict(symbol="BTCUSDT")]]) as req:
            self.e.prefetch(("x","y"),dict(mode="running"))
            self.e.prefetch_thread.join(2)
            self.e.entry_terms(("x","y"),"BTCUSDT")
            self.assertEqual([c.args[1] for c in req.call_args_list],["GET","GET"])

    def test_short_lookup_both_guards(self):
        self.t=plan("SHORT")
        self.t.update(engine_version="1.6.1")
        self.orders=guards(self.t)
        self.r.update(clientOrderId=self.t["id"],side="SELL",executedQty=self.t["qty"],avgPrice=self.t["price"])
        self.post={"clientOrderId":self.t["id"],"status":"NEW"}
        self.check_recovered()

    def test_disconnect_drops_connection_without_replay(self):
        with patch.object(demo.http.client,"HTTPSConnection") as factory,demo.cycle_clock():
            with self.assertRaises(TimeoutError):
                with demo.transport():raise TimeoutError()
            self.assertEqual(factory.call_count,1)
            factory.return_value.close.assert_called_once()
            with demo.transport():pass
            self.assertEqual(factory.call_count,2)

    def test_guard_failure_identified(self):
        self.orders[1]["side"]="BUY"
        with self.assertRaises(HTTPException):self.e.enter((),self.t)
        self.assertEqual(self.t["exit_reason"],"verify_guards_failed")
        self.assertEqual(self.e.status()["loss161"],{})
