import os
import tempfile
import unittest
from decimal import Decimal as D
from unittest.mock import patch
from contextlib import closing
from fastapi import HTTPException
from app import position150 as p, demo110 as b, demo120 as e, active140, stream120
from app.history import connect
from tests.test_demo110 import quote,mark,contract
from tests.test_demo140 import small
from tests.test_demo120 import SYM,T

class PositionManagement(unittest.TestCase):
    def test_fee_share_absolute_not_net(self):
        rows=[dict(net="9",gross_pnl="10",fees="1"),dict(net="-11",gross_pnl="-10",fees="1")]
        m=p.fee_metrics(rows)
        self.assertEqual(m["ratio"],10);self.assertEqual(m["met"],2)
        self.assertIsNone(p.fee_metrics([dict(net="-1",gross_pnl="0",fees="1")])["ratio"])
        self.assertEqual(p.fee_metrics([dict(net="-1")])["unknown"],1)
    def test_sizing_and_dynamic_stop(self):
        self.assertEqual(p.sizing(74),(D(25),10))
        self.assertEqual(p.sizing(100),(D(100),50))
        self.assertEqual(p.stop_distance(D(".001"),D(".0001"),D(".0008")),D(".0048"))
        self.assertEqual(p.stop_distance(D(".01"),D(".0001"),D(".01")),D(".006"))
        self.assertEqual(p.target_distance(D(".001"),D(".0015"),D(".003"),D(".0005")),D(".01"))
    def test_experimental_size_and_global_caps(self):
        for side in (-1,1):
            d=active140.evaluate(small(b.now(),side),"active",b.now(),.0005,.0005).decision
            args=(SYM,contract(),quote(),mark(),d,D(".0005"),D(".0001"),D(100),D(".004"),50,D(100000))
            plan=b.make_plan(*args,experimental=True,management={"profile":"active","volatility":D(".0001")})
            self.assertEqual(plan["leverage"],5)
            self.assertGreater(D(plan["margin"]),D("12.5"))
            self.assertLessEqual(D(plan["reserved"]),100)
            self.assertLessEqual(D(plan["qty"])*(abs(D(plan["price"])-D(plan["stop"]))+max(D(plan["price"]),D(100))*D(plan["cost"])),D(5))
            self.assertLess(D(plan["edge"]),0)
            with self.assertRaises(HTTPException):b.make_plan(*args[:7],D(9),*args[8:],experimental=True,management={"profile":"active"})
    def test_high_signal_does_not_force_high_leverage(self):
        from app.strategies50 import Decision
        d=Decision("LONG","scalping",.99,.001,.003,"experimental_signal",.003,-.002)
        plan=b.make_plan(SYM,contract(),quote(),mark(),d,D(".0005"),D(".0001"),D(100),D(".004"),50,D(100000),experimental=True,management={"profile":"active","volatility":D(".0001")})
        self.assertEqual(plan["leverage"],5)
        self.assertLessEqual(D(plan["margin"]),100)
    def test_no_exit_on_small_initial_loss(self):
        t=dict(opened=T,expires=T+300000,soft_hold=60,mfe_net="0")
        self.assertIsNone(p.exit_reason(t,T+5000,(D("-.01"),D("-.08"),D(".07")),0))
        self.assertIsNone(p.exit_reason(t,T+65000,(D("-.01"),D("-.08"),D(".07")),0))
        self.assertEqual(p.exit_reason(t,T+300000,None,0),"position_hard_timeout")
        self.assertEqual(p.exit_reason(t,T+25000,(D("-.01"),D("-.08"),D(".07")),4),"confirmed_signal_reversal")
    def test_fee_target_and_trailing(self):
        t=dict(opened=T,expires=T+300000,soft_hold=60,mfe_net="0")
        self.assertEqual(p.exit_reason(t,T+30000,(D("1"),D(".8"),D(".1")),0),"fee_efficient_profit")
        t["mfe_net"]="0.4"
        self.assertEqual(p.exit_reason(t,T+30000,(D(".3"),D(".2"),D(".1")),0),"adaptive_profit_trailing")
        self.assertEqual(p.exit_reason(t,T+30000,(D(".05"),D("-.05"),D(".1")),0),"adaptive_break_even")
    def test_cooldown_ignores_ancient_history_not_recent(self):
        old=[dict(opened=T-86400000-i,closed=T-86400000-i,net="-1") for i in range(5)]
        new=dict(opened=T-10000,closed=T-1000,net="-1")
        self.assertIsNone(e.admission(old+[new],"active",T))
        recent=[dict(opened=T-100000-i,closed=T-5000-i,net="-1") for i in range(5)]
        self.assertEqual(e.admission(recent,"active",T),"loss_streak_cooldown")
    def test_protection_overrides_discretionary_hold(self):
        engine=e.Engine()
        t=dict(id="x",symbol=SYM,direction=1,side="BUY",qty="1",filled="1",state="protected",entry="100",opened=b.now(),expires=b.now()+300000,management_version=p.VERSION,profile="active",cost=".003")
        with patch.object(engine,"close_position") as close:
            engine.reconcile(("x","y"),t,dict(amount=D(1)),[],False)
            self.assertEqual(close.call_args.args[-1],"exchange_protection_missing")
        with patch.object(engine,"close_position") as close:
            engine.reconcile(("x","y"),t,dict(amount=D(1)),[dict(clientAlgoId="xstop"),dict(clientAlgoId="xtarget")],True)
            self.assertEqual(close.call_args.args[-1],"account_emergency")
    def test_followup_real_quote_or_missing(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,BQA_DB=tmp+"/db.sqlite"):
            engine=e.Engine()
            with closing(connect()) as db,db:
                e.schema(db)
                db.executemany("INSERT INTO demo150_followup VALUES(?,?,?,?,?,?,NULL,NULL)",[("a",SYM,1,"100",T,10),("b",SYM,-1,"100",T-10000,30)])
            engine.observe_followups({SYM:dict(book=stream120.Book(SYM,T,101,101.1,100,100,1))},T)
            with closing(connect()) as db:
                results=db.execute("SELECT trade_id,move FROM demo150_followup ORDER BY trade_id").fetchall()
            self.assertEqual(D(results[0][1]),D(".01"));self.assertIsNone(results[1][1])
    def test_stale_quote_never_generates_exit_estimate(self):
        t=dict(direction=1,entry="100",qty="1",cost=".003")
        r=dict(book=stream120.Book(SYM,T-4000,101,102,1,1,1))
        self.assertIsNone(p.quote_pnl(t,r,T))
    def test_position_worker_observes_opposition(self):
        engine=e.Engine();engine.position_view=[dict(id="x",symbol=SYM,direction=1,entry="100",qty="1",filled="1",cost=".003",taker_fee=".0005",management_version=p.VERSION,profile="active")]
        for i in range(4):
            stamp=T+i*1000
            engine.observe_positions({SYM:small(stamp,-1)},stamp)
        result=engine.position_signals["x"]
        self.assertEqual(result["signal"],"SHORT");self.assertEqual(result["opposed_since"],T)
    def test_exchange_exit_classification_and_schedule(self):
        from tests.test_demo110 import plan
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,BQA_DB=tmp+"/db.sqlite"):
            engine=e.Engine();t=plan();qty=t["qty"];stamp=b.now()
            t.update(management_version=p.VERSION,entry=t["price"],entry_order="42",filled=qty,profile="active")
            b.save(t,"protected","test",create=True)
            def fake(pair,method,path,**kwargs):
                if path==b.TRADES:return [
                    dict(qty=qty,side="BUY",commissionAsset="USDT",commission=".03",realizedPnl="0",orderId=42,price="100",time=stamp-1000),
                    dict(qty=qty,side="SELL",commissionAsset="USDT",commission=".03",realizedPnl="-1",orderId=43,price="99",time=stamp)]
                if path==b.INCOME:return []
                if path==b.ALGO and method=="GET":
                    cid=kwargs["clientAlgoId"]
                    return dict(clientAlgoId=cid,symbol=SYM,orderType="STOP_MARKET" if cid.endswith("stop") else "TAKE_PROFIT_MARKET",actualOrderId="43" if cid.endswith("stop") else "")
                self.fail((method,path))
            with patch.object(b,"signed",side_effect=fake):
                engine.finish(("x","y"),t,[])
            final=b.trades(False)[0]
            self.assertEqual(final["exit_reason"],"exchange_stop_loss")
            self.assertEqual(final["exit_price"],"99")
            self.assertEqual(D(final["net"]),D("-1.06"))
            with closing(connect()) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM demo150_followup").fetchone()[0],5)
