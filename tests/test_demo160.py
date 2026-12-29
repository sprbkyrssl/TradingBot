import os
import tempfile
import unittest
from contextlib import closing
from decimal import Decimal as D
from unittest.mock import patch,Mock
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import app
from app import demo110 as b, demo120 as e, intelligence160 as i, maker160 as maker
from app import testnet as demo, position150 as policy, telemetry160 as telemetry
from app.history import connect
from tests.test_demo110 import contract, plan, snap
from tests.test_demo120 import SYM, T, row
from tests.test_demo140 import small
from replay160 import audit,tape

class Demo160(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ,BQA_DB=tmp.name+"/test.db"))
        self.engine=e.Engine();self.engine.profile="active"

    def test_strategies_both_directions(self):
        for sign in (-1,1):
            prices=[100+sign*j*.03 for j in range(31)]
            regime,ideas=i.patterns(prices)
            self.assertEqual(regime,"up" if sign==1 else "down")
            self.assertTrue({"momentum","breakout","trend"}<={k for k,_,_ in ideas})
            self.assertTrue(all(move*sign>0 for k,move,_ in ideas))
            r=small(T,sign);out=i.evaluate(r,"active",T,.0005,.0005)
            self.assertEqual(out.decision.side,"LONG" if sign==1 else "SHORT")
            self.assertIn("order_flow",[x["strategy"] for x in out.details])

    def test_range_reversion(self):
        regime,ideas=i.patterns([100,100.2,99.8]*8+[99,99.2,99.4])
        self.assertEqual(regime,"range")
        self.assertTrue(any(k=="mean_reversion" and v>0 for k,v,_ in ideas))

    def test_preserve_preferred_and_reject_reversal(self):
        r=small(T);d=i.evaluate(r,"active",T,.0005,.0005,preferred="momentum").decision
        self.assertEqual(d.strategy,"momentum")
        with patch.object(b,"now",return_value=T),patch.object(self.engine.hub,"view",return_value={SYM:small(T,-1)}),patch.object(self.engine.hub,"status",return_value=self.health(T)):
            with self.assertRaises(HTTPException) as x:self.engine.revalidate_signal(SYM,d,D(".0005"),D(0))
            self.assertIn("recheck:",x.exception.detail)

    def test_no_stale_or_missing_flow(self):
        for bad in [dict(flow=None),dict(depth=None),dict(mark=None),dict(book=None),dict(flow=float("nan")),dict(samples=[])]:
            self.assertEqual(i.evaluate(dict(small(T),**bad),"active",T,.0005,.0005).decision.side,"HOLD")
        self.assertEqual(i.evaluate(small(T),"active",T+4000,.0005,.0005).decision.side,"HOLD")

    def test_adjustment_is_bounded_and_scoped(self):
        t=dict(engine_version=i.VERSION,strategy="trend",direction=1,entry="10",filled="1",net="-1")
        self.assertEqual(i.outcomes([t]*19)[("trend",1)]["adjust"],0)
        self.assertEqual(i.outcomes([t]*20)[("trend",1)]["adjust"],-3)
        self.assertFalse(i.outcomes([dict(t,engine_version="1.5.0")]*20))

    def test_reduce_only_transport(self):
        with patch.object(demo,"require_on"),patch.object(demo,"_send") as wire:
            with self.assertRaises(HTTPException):b.signed((),"POST",b.ORDER,type="LIMIT",timeInForce="GTX",newClientOrderId="bqa11abc mx")
            with self.assertRaises(HTTPException):b.signed((),"DELETE",b.ORDER,symbol=SYM,origClientOrderId="foreign")
            with patch.object(demo,"HOST","fapi.binance.com"),self.assertRaises(HTTPException):
                b.signed((),"POST",b.ORDER,type="LIMIT",timeInForce="GTX",newClientOrderId="bqa11abcmx",reduceOnly="true")
            wire.assert_not_called()

    def position(self,side="LONG"):
        t=plan(side);t.update(management_version=i.VERSION,engine_version=i.VERSION,profile="active",
            entry="100",filled="1",qty="1",commission_rates={"maker":".0002","taker":".0005"},gtx_supported=True)
        b.save(t,"protected","test",create=True)
        return t

    def maker_response(self,t,status,qty):
        return dict(status=status,executedQty=qty,origQty="1",side=t["reverse"],symbol=SYM,clientOrderId=t["id"]+"mx",
                    reduceOnly=True,type="LIMIT",timeInForce="GTX")

    def test_gtx_fill_no_second_exit(self):
        t=self.position();book=row(b.now())["book"]
        with patch.object(b,"signed",side_effect=[self.maker_response(t,"FILLED","1")]*2) as calls,patch.object(b,"snapshot",return_value=snap()),patch.object(self.engine,"close_position") as close:
            maker.submit(self.engine,(),t,D(1),book)
            self.assertEqual(calls.call_args_list[0].kwargs["reduceOnly"],"true")
            self.assertEqual(t["exit_reason"],"maker_profit");close.assert_not_called()

    def test_partial_short_cancel_recheck_only_residual(self):
        t=self.position("SHORT")
        sequence=[self.maker_response(t,"PARTIALLY_FILLED",".2")]*2+[{},self.maker_response(t,"CANCELED",".3")]
        with patch.object(b,"signed",side_effect=sequence) as calls,patch.object(b,"snapshot",return_value=snap(positions={SYM:dict(amount=D("-.7"))})),patch.object(self.engine,"close_position") as close:
            maker.submit(self.engine,(),t,D(-1),row(b.now(),-1)["book"])
            self.assertEqual([c.args[1] for c in calls.call_args_list],["POST","GET","DELETE","GET"])
            self.assertEqual(close.call_args.args[2],D("-.7"))
            self.assertEqual(t["filled"],"1")

    def test_unknown_post_persists_and_recovers(self):
        t=self.position()
        with patch.object(b,"signed",side_effect=HTTPException(502,"timeout")),self.assertRaises(HTTPException):
            maker.submit(self.engine,(),t,D(1),row(b.now())["book"])
        saved=b.trades()[0];self.assertEqual(saved["state"],"maker_pending")
        with patch.object(b,"signed",return_value=self.maker_response(saved,"FILLED","1")) as calls,patch.object(b,"snapshot",return_value=snap()):
            self.engine.reconcile((),saved,None,[],False)
            self.assertEqual([c.args[1] for c in calls.call_args_list],["GET"])

    def test_foreign_or_ambiguous_maker_never_cancel(self):
        t=self.position();t.update(state="maker_pending",maker_id=t["id"]+"mx")
        foreign=dict(self.maker_response(t,"NEW","0"),symbol="ETHUSDT")
        self.assertFalse(maker.owned(foreign,[t]))
        with patch.object(b,"signed",return_value=foreign) as calls,self.assertRaises(HTTPException):
            maker.resolve(self.engine,(),t)
        self.assertEqual(calls.call_count,1)

    def test_unresolved_cancel_no_market(self):
        t=self.position();t.update(state="maker_pending",maker_id=t["id"]+"mx")
        with patch.object(b,"signed",return_value=self.maker_response(t,"NEW","0")),patch.object(self.engine,"close_position") as close:
            with self.assertRaises(HTTPException):maker.resolve(self.engine,(),t)
            close.assert_not_called()

    def test_emergency_never_passive(self):
        t=self.position()
        for reason in ("account_emergency","exchange_protection_missing","confirmed_signal_reversal","position_hard_timeout"):
            self.assertFalse(maker.eligible(t,reason,row(b.now()),b.now()))

    def test_execution_cost_not_double_spread(self):
        t=self.position();r=row(T)
        gross,net,fees=policy.quote_pnl(t,r,T)
        bid=D(str(r["book"].bid))
        self.assertEqual(net,gross-fees-bid*(D(".0005")+abs(D(t["funding_estimate"]))))

    def test_clock_scope_only(self):
        with patch.object(demo,"clock",return_value=T) as clock,patch.object(demo.time,"monotonic",side_effect=[1,1,2,11,11]):
            with demo.cycle_clock():
                self.assertEqual(demo.request_time(),T);self.assertEqual(demo.request_time(),T+1000)
                self.assertEqual(demo.request_time(),T)
            self.assertEqual(demo.request_time(),T)
            self.assertEqual(clock.call_count,3)

    def test_tape_audit_and_expiry(self):
        for stamp in (T-3700000,T,T+1000):telemetry.record(stamp,{SYM:small(stamp)})
        telemetry.event(T,SYM,"final_plan","risk",7)
        b.trades()
        with closing(connect()) as db:
            r=tape(db)
            self.assertEqual(r["frames"],2)
            self.assertEqual(r["observation_counts"]["v1.6_LONG"],2)
            self.assertEqual(audit(db)["recent_attempts"][0]["reason"],"risk")

    def health(self,stamp):
        return dict(eligible=1,observed=1,streams={k:dict(connected=True,last=stamp) for k in ("broad","depth","market")})

    def test_preflight_reason_persisted(self):
        x=self.engine;x.meta={SYM:contract()};x.meta_at=T
        with patch.object(b,"now",return_value=T),patch.object(x.hub,"view",return_value={SYM:row(T)}),patch.object(x.hub,"rotate"),patch.object(x.hub,"status",return_value=self.health(T)),patch.object(x.feeds,"start"),patch.object(x,"entry_terms",side_effect=HTTPException(409,"no bracket")):
            x.scan((),{},snap(),[],D(800))
        event=x.status()["entry_events"][0]
        self.assertEqual((event["stage"],event["reason"]),("commission_bracket","no bracket"))
        self.assertFalse(b.trades(False))

    def test_routes_and_read_guard(self):
        client=TestClient(app)
        self.assertIn("1.7.0",client.get("/demo160").text)
        self.assertEqual(client.get("/demo120/status").status_code,403)
        self.assertEqual(client.get("/demo150").status_code,200)

    def test_fresh_quote_required(self):
        with patch.object(self.engine.hub,"view",return_value={SYM:small(T)}),self.assertRaises(HTTPException):
            self.engine.entry_market(SYM)

    def test_cached_terms_do_not_cross_identities(self):
        with patch.object(b,"signed",side_effect=[{},[dict(symbol=SYM)],{},[dict(symbol=SYM)]]) as call:
            for pair in (("a","b"),("a","b"),("c","d")):self.engine.entry_terms(pair,SYM)
            self.assertEqual(call.call_count,4)

    def test_load_suppresses_only_fast_path_and_entries(self):
        response=Mock(status=200)
        with patch.object(demo,"_fast_after",0),patch.object(demo,"_entries_after",0):
            response.getheader=lambda k:"900" if "WEIGHT" in k else None
            demo.observe_usage(response)
            self.assertGreater(demo._fast_after,0)
            self.assertEqual(demo._entries_after,0)
            response.getheader=lambda k:"1450" if "WEIGHT" in k else None
            demo.observe_usage(response)
            self.assertGreater(demo._entries_after,0)

    def test_rejected_gtx_market_reduce_only(self):
        t=self.position()
        sequence=[HTTPException(502,"(Binance code -5022)"),dict(clientOrderId=t["id"]+"x0",status="FILLED")]
        with patch.object(b,"signed",side_effect=sequence) as calls:
            maker.submit(self.engine,(),t,D(1),row(b.now())["book"])
            args=calls.call_args.kwargs
            self.assertEqual((args["type"],args["reduceOnly"],args["quantity"]),("MARKET","true","1"))
            self.assertEqual(t["state"],"closing")

    def test_restart_residual_order(self):
        t=self.position("SHORT")
        t.update(state="maker_pending",maker_id=t["id"]+"mx")
        sequence=[self.maker_response(t,"CANCELED",".3"),dict(clientOrderId=t["id"]+"x0",status="FILLED")]
        with patch.object(b,"signed",side_effect=sequence) as calls,patch.object(b,"snapshot",return_value=snap(positions={SYM:dict(amount=D("-.7"))})):
            self.engine.reconcile((),t,None,[],True)
            self.assertEqual([x.args[1] for x in calls.call_args_list],["GET","POST"])
            args=calls.call_args.kwargs
            self.assertEqual((args["quantity"],args["side"],args["reduceOnly"]),("0.7","BUY","true"))

    def test_momentum_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,BQA_DB=tmp+"/db.sqlite"):
            e=self.engine;e.profile="active";e.meta={SYM:contract()}
            pair=("fake","fake");s=dict(baseline="1000",peak="1000")
            stamp=b.now();r=row(stamp)
            d=i.evaluate(r,"active",stamp,.0005,.0005,preferred="momentum").decision
            q=r["book"].wire();m=r["mark"]
            cfg=[dict(symbol=SYM,marginType="ISOLATED",isAutoAddMargin=False,leverage=5,maxNotionalValue="100000")]
            from tests.test_demo140 import guards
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
            self.assertEqual(t["strategy"],"momentum");self.assertTrue(t["verified_ms"]);self.assertEqual(t["state"],"protected");self.assertEqual(t["engine_version"],"1.7.0")
            self.assertTrue(t["experimental"]);self.assertIn("details",t["features"])
            self.assertEqual(sum(x.args[2]==b.ALGO for x in send.call_args_list),2)

