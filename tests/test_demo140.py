import os
import tempfile
import unittest
from unittest.mock import patch
from decimal import Decimal as D
from fastapi import HTTPException
from app import active140 as a, demo120 as engine, demo110 as b, stream120 as f
from tests.test_demo110 import contract, quote, mark, snap
from tests.test_demo120 import row, book, depth, SYM, T

def small(stamp, side=1):
    r=row(stamp,side)
    r["samples"]=[((stamp+i*1000)/1000,100+side*(i+6)*.012,100+side*(i+6)*.012+.02) for i in range(-6,1)]
    t,bid,ask=r["samples"][-1]
    r["book"]=f.Book(SYM,stamp,bid,ask,100,100,42)
    r["mark"]["markPrice"]=str((bid+ask)/2)
    return r

class Active(unittest.TestCase):
    def test_negative_edge_directional_only(self):
        for direction in (-1,1):
            r=small(T,direction)
            d=a.evaluate(r,"active",T,.0005,.0005).decision
            self.assertEqual(d.side,"LONG" if direction==1 else "SHORT")
            self.assertLess(d.stressed_score,0)
            self.assertEqual(a.evaluate(r,"turbo",T,.0005,.0005).decision.side,"HOLD")
            self.assertGreaterEqual(d.score,.60)
    def test_fail_closed(self):
        for field,value,reason in [("book",None,"stale_book"),("mark",None,"stale_mark"),("flow",None,"warming_flow"),("depth",-.8,"flow_conflict")]:
            r=small(T);r[field]=value
            self.assertEqual(a.evaluate(r,"active",T,.0005,.0005).decision.reason,reason)
        r=small(T);r["samples"]=[(t,100,100.01) for t,_,_ in r["samples"]]
        self.assertEqual(a.evaluate(r,"research",T,.0005,.0005).decision.side,"HOLD")
    def test_plan_preserves_cost_and_limits(self):
        for direction in (-1,1):
            r=small(b.now(),direction)
            d=a.evaluate(r,"active",b.now(),.0005,.0005).decision
            args=(SYM,contract(),quote(),mark(),d,D(".0005"),D(".0001"),D(15),D(".004"),50,D(100000))
            p=b.make_plan(*args,experimental=True)
            self.assertEqual(p["leverage"],5)
            self.assertTrue(D(10)<=D(p["margin"])<=D("12.5"))
            self.assertLess(D(p["edge"]),0)
            self.assertLessEqual(D(p["reserved"]),15)
            with self.assertRaises(HTTPException): b.make_plan(*args)
            with self.assertRaises(HTTPException): b.make_plan(*args[:7],D(9),*args[8:],experimental=True)
    def test_actual_depth_fallback_and_reset(self):
        h=f.Hub();h.set_universe([SYM]);h.accept("broad",book(),at=T);h.rotate(stamp=T)
        h.accept("depth",book(),at=T)
        h.accept("depth",depth(T+4000,12),at=T+4000)
        r=h.view(T+4000)[SYM]
        self.assertEqual(r["book"].stamp,T+4000)
        self.assertEqual(r["samples"][0][0],(T+4000)/1000)
        h.reset("depth");self.assertIsNone(h.view(T+4000)[SYM]["book"])
        h.set_focus_limit(100);self.assertEqual(h.focus_limit,64)
        h.set_focus_limit(1);self.assertEqual(h.focus_limit,24)
    def test_full_guarded_entry_and_protection(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,BQA_DB=tmp+"/db.sqlite"):
            e=engine.Engine();e.profile="active";e.meta={SYM:contract()}
            pair=("fake","fake");s=dict(baseline="1000",peak="1000")
            stamp=b.now();r=row(stamp)
            d=a.evaluate(r,"active",stamp,.0005,.0005).decision
            q=r["book"].wire();m=r["mark"]
            cfg=[dict(symbol=SYM,marginType="ISOLATED",isAutoAddMargin=False,leverage=5,maxNotionalValue="100000")]
            def signed(pair,method,path,**kw):
                if path==b.COMMISSION:return {"takerCommissionRate":".0005"}
                if path==b.BRACKET:return [dict(symbol=SYM,brackets=[dict(initialLeverage=50,maintMarginRatio=".004",notionalFloor="0",notionalCap="100000")])]
                if path==b.CONFIG:return cfg
                if path==b.LEVERAGE:cfg[0]["leverage"]=kw["leverage"];return dict(leverage=kw["leverage"])
                if path==b.ORDER:
                    self.assertEqual(kw["timeInForce"],"FOK")
                    self.assertEqual(b.trades()[0]["state"],"pending")
                    return dict(clientOrderId=kw["newClientOrderId"],status="FILLED",executedQty=kw["quantity"],avgPrice=kw["price"],orderId=1)
                if path==b.ALGOS:
                    return guards(b.trades()[0])
                if path==b.ALGO:
                    self.assertEqual(kw["reduceOnly"],"true")
                    return dict(clientAlgoId=kw["clientAlgoId"],algoStatus="NEW")
                self.fail("unexpected call "+path)
            info={k:dict(connected=True,last=stamp) for k in ("broad","depth","market")}
            with patch.object(b,"signed",side_effect=signed) as send,patch.object(b,"public",side_effect=lambda path,**kw:q if path=="ticker/bookTicker" else m),patch.object(b,"snapshot",return_value=snap()),patch.object(e.hub,"status",return_value=dict(streams=info)),patch.object(e.hub,"view",return_value={SYM:r}):
                e.prepare_entry(pair,s,snap(),[],D(15),{-1:D(0),1:D(0)},SYM,q,m,d,D(".0001"))
            t=b.trades()[0]
            self.assertEqual(t["state"],"protected");self.assertEqual(t["engine_version"],"1.7.0")
            self.assertTrue(t["experimental"]);self.assertIn("details",t["features"])
            self.assertEqual(sum(x.args[2]==b.ALGO for x in send.call_args_list),2)


def guards(t):
    return [dict(clientAlgoId=t["id"]+k,symbol=t["symbol"],side=t["reverse"],quantity=t["qty"],
        orderType=kind,triggerPrice=t[k],reduceOnly=True,workingType="MARK_PRICE",algoStatus="NEW")
        for k,kind in (("stop","STOP_MARKET"),("target","TAKE_PROFIT_MARKET"))]
