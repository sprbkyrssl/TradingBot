import os
import tempfile
import unittest
from decimal import Decimal as D
from unittest.mock import patch, Mock
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import demo110 as n, testnet as demo, strategies50, execution
from app.main import app


def contract(symbol="BTCUSDT"):
    def f(kind,**kw): return dict(filterType=kind,**kw)
    return dict(symbol=symbol,contractType="PERPETUAL",quoteAsset="USDT",marginAsset="USDT",status="TRADING",
                orderTypes=["LIMIT","MARKET","STOP_MARKET","TAKE_PROFIT_MARKET"],timeInForce=["FOK"],
                filters=[f("PRICE_FILTER",tickSize=".01",minPrice=".01",maxPrice="1000000"),
                         f("LOT_SIZE",minQty=".001",maxQty="100000",stepSize=".001"),
                         f("MARKET_LOT_SIZE",minQty=".001",maxQty="100000",stepSize=".001"),
                         f("MIN_NOTIONAL",notional="5"),f("PERCENT_PRICE",multiplierUp="1.05",multiplierDown=".95")])


def quote(symbol="BTCUSDT"):
    return dict(symbol=symbol,time=n.now(),bidPrice="99.99",askPrice="100.01",bidQty="100",askQty="100")


def mark(symbol="BTCUSDT"):
    return dict(symbol=symbol,time=n.now(),markPrice="100",lastFundingRate="0.0001")


def signal(side="LONG"):
    return strategies50.Decision(side,"momentum",.007,.009,.001,"candidate",.002,.007)


def plan(side="LONG",room=D(100)):
    return n.make_plan("BTCUSDT",contract(),quote(),mark(),signal(side),D(".0005"),D(".0001"),
                       room,D(".004"),50,D(100000))


def snap(equity=D(1000),positions=None,margin=D(0)):
    return dict(equity=equity,wallet=equity,available=equity-margin,positions=positions or {},
                margin=margin,orders=D(0),at=n.now())


class Demo110(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ,BQA_DB=tmp.name+"/test.sqlite"))
        self.e=n.Engine()
        self.pair=("key","secret")
        self.s=dict(identity=n.identity(self.pair),baseline="1000",wallet="1000",started=n.now()-1000,
                    income_since=n.now()-1000,income_seen=[],income_net="0",peak="1000",halt=None,mode="running")

    def test_universe(self):
        rows=[contract(),dict(contract("ALTUSDT"),status="BREAK"),dict(contract("ETHUSDT"),marginAsset="USDC"),contract("SOLUSDT")]
        self.assertEqual(set(n.universe({"symbols":rows})),{"BTCUSDT","SOLUSDT"})

    def test_cap_and_loss_shrink(self):
        eq,used,room=n.budget(self.s,snap(),[])
        self.assertEqual((eq,used,room),(D(1000),D(0),D(800)))
        self.assertEqual(n.budget(self.s,snap(D(1500)),[])[2],D(800))
        self.assertEqual(n.budget(self.s,snap(D(600)),[])[2],D(400))
        self.assertEqual(n.budget(self.s,snap(margin=D(799)),[])[2],D(1))
        self.assertEqual(n.budget(self.s,snap(),[{"reserved":"700"}])[2],D(100))

    def test_plan_long_short(self):
        for side in ("LONG","SHORT"):
            t=plan(side)
            self.assertTrue(5<=t["leverage"]<=50)
            self.assertTrue(D(10)<=D(t["margin"])<=D(100))
            self.assertLessEqual(D(t["reserved"]),D(100))
            self.assertTrue(t["direction"]*(D(t["target"])-D(t["price"]))>0)
            self.assertTrue(t["direction"]*(D(t["price"])-D(t["stop"]))>0)

    def test_no_minimum_roundup(self):
        with self.assertRaises(HTTPException): plan(room=D(9))

    def test_stale_price_and_cost(self):
        q=quote();q["time"]-=20000
        with self.assertRaises(HTTPException):
            n.make_plan("BTCUSDT",contract(),q,mark(),signal(),D(".0005"),D(0),D(100),D(".004"),50,D(100000))
        with self.assertRaises(HTTPException):
            n.make_plan("BTCUSDT",contract(),quote(),mark(),signal(),D(".01"),D(0),D(100),D(".004"),50,D(100000))

    def test_leverage_buffer(self):
        self.assertEqual(n.choose_leverage(95,D(".0015"),D(".002"),D(".001")),50)
        self.assertLess(n.choose_leverage(95,D(".008"),D(".005"),D(".002")),50)
        self.assertLessEqual(n.choose_leverage(70,D(".0015"),D(".002"),D(".001")),20)

    def test_fifth_strategy(self):
        stamp=1000.
        samples=[(stamp-10*(11-i),100+i*.2,100+i*.2+.01) for i in range(12)]
        hold=strategies50.Decision("HOLD","",0,0,.001,"no_signal",.0015)
        with patch.object(strategies50,"evaluate",return_value=hold):
            d=n.decision(samples,stamp,D(".0005"),D(0))
        self.assertEqual((d.strategy,d.side),("scalping","LONG"))

    def test_transport_host_and_allowlist(self):
        with patch.object(demo,"require_on"),patch.object(demo,"clock",return_value=123),patch.object(demo.http.client,"HTTPSConnection") as conn:
            conn.return_value.getresponse.return_value.status=200
            conn.return_value.getresponse.return_value.read.return_value=b'{"code":200}'
            n.signed(self.pair,"POST",n.MARGIN,symbol="BTCUSDT",marginType="ISOLATED")
            self.assertEqual(conn.call_args.args[0],n.HOST)
            with self.assertRaises(HTTPException):n.signed(self.pair,"POST","/anything")
            with patch.object(demo,"HOST","fapi.binance.com"),self.assertRaises(HTTPException):
                n.signed(self.pair,"POST",n.ORDER)
            self.assertEqual(conn.call_count,1)

    def test_timeout_persists_and_duplicate_blocks(self):
        t=plan()
        with patch.object(n,"signed",side_effect=HTTPException(502,"unknown")) as send:
            with self.assertRaises(HTTPException):self.e.enter(self.pair,t)
            self.assertEqual(n.trades()[0]["state"],"pending")
            with self.assertRaises(Exception):self.e.enter(self.pair,t)
            self.assertEqual(send.call_count,1)

    def test_fill_protect_close_and_net_ledger(self):
        t=plan();qty=t["qty"]
        def fake(pair,method,path,**params):
            if method=="POST" and path==n.ORDER:
                if params.get("reduceOnly"):
                    self.assertEqual(params["side"],t["reverse"])
                    return dict(clientOrderId=params["newClientOrderId"],status="FILLED")
                return dict(clientOrderId=t["id"],status="FILLED",executedQty=qty,avgPrice=t["price"],orderId=42)
            if path==n.ALGO and method=="POST":
                self.assertEqual(params["reduceOnly"],"true")
                return dict(clientAlgoId=params["clientAlgoId"],algoStatus="NEW")
            if path==n.ALGO and method=="DELETE":return {"code":200}
            if path==n.TRADES:return [
                dict(qty=qty,side="BUY",commissionAsset="USDT",commission=".4",realizedPnl="0",orderId=42),
                dict(qty=qty,side="SELL",commissionAsset="USDT",commission=".5",realizedPnl="3",orderId=43)]
            if path==n.INCOME:return [dict(asset="USDT",income="-.1")]
            raise AssertionError((method,path))
        with patch.object(n,"signed",side_effect=fake):
            self.e.enter(self.pair,t)
            self.assertEqual(n.trades()[0]["state"],"protected")
            orders=[dict(clientAlgoId=t["id"]+k,symbol=t["symbol"]) for k in ("stop","target")]
            self.e.reconcile(self.pair,t,dict(amount=D(qty),pnl=D(0)),orders,True)
            self.assertEqual(n.trades()[0]["state"],"closing")
            self.e.reconcile(self.pair,t,None,orders,True)
            self.assertFalse(n.trades())
            self.assertEqual(D(n.trades(False)[0]["net"]),D(2))

    def test_failed_protection_requests_reduce_only(self):
        t=plan()
        def fake(pair,method,path,**params):
            if path==n.ALGO:raise HTTPException(502,"unknown")
            if params.get("reduceOnly"):return dict(clientOrderId=params["newClientOrderId"],status="FILLED")
            return dict(clientOrderId=t["id"],status="FILLED",executedQty=t["qty"],avgPrice=t["price"],orderId=42)
        with patch.object(n,"signed",side_effect=fake) as send:
            with self.assertRaises(HTTPException):self.e.enter(self.pair,t)
            self.assertEqual(n.trades()[0]["state"],"closing")
            self.assertEqual(send.call_args.kwargs["reduceOnly"],"true")

    def test_emergency_threshold_latches(self):
        n.put_state(self.s);self.e.initialized=True
        def fake(pair,method,path,**params):
            if path==demo.MODE:return {"dualSidePosition":False}
            if path==n.MULTI:return {"multiAssetsMargin":False}
            return []
        with patch.object(demo,"credentials",return_value=self.pair),patch.object(n,"signed",side_effect=fake),patch.object(n,"snapshot",return_value=snap(D(500))),patch.object(self.e,"scan") as scan:
            self.e.cycle()
            self.assertIn("500",n.state()["halt"])
            self.assertEqual(n.state()["mode"],"paused")
            scan.assert_not_called()

    def test_restart_pauses_entries(self):
        n.put_state(self.s)
        def fake(pair,method,path,**params):
            if path==demo.MODE:return {"dualSidePosition":False}
            if path==n.MULTI:return {"multiAssetsMargin":False}
            return []
        with patch.object(demo,"credentials",return_value=self.pair),patch.object(n,"signed",side_effect=fake),patch.object(n,"snapshot",return_value=snap()),patch.object(self.e,"scan") as scan:
            self.e.cycle()
            self.assertEqual(n.state()["mode"],"paused")
            scan.assert_not_called()

    def test_legacy_mutual_exclusion(self):
        n.put_state(self.s)
        with patch.object(demo,"require_on"):
            with self.assertRaises(HTTPException): execution.Engine().start()

    def test_routes_and_legacy_history(self):
        c=TestClient(app)
        self.assertEqual(c.get("/demo110").status_code,200)
        self.assertEqual(c.get("/demo110/status").status_code,403)
        h={"X-BQA-Demo":"testnet"}
        self.assertEqual(c.post("/demo110/control/start",headers=h).status_code,403)
        self.assertFalse(c.get("/demo110/status",headers=h).json()["real_trading"])
        self.assertEqual(c.post("/demo110/control/start",headers=h|{"X-BQA-Execution":"demo-only"}).status_code,409)

    def test_prepare_entry_sets_isolated_and_leverage(self):
        self.e.meta={"BTCUSDT":contract()}
        cfg={"symbol":"BTCUSDT","marginType":"CROSSED","leverage":25,"isAutoAddMargin":False,"maxNotionalValue":"100000"}
        def fake(pair,method,path,**params):
            if path==n.COMMISSION:return {"takerCommissionRate":".0005"}
            if path==n.BRACKET:return [{"symbol":"BTCUSDT","brackets":[{"initialLeverage":50,"maintMarginRatio":".004","notionalFloor":"0","notionalCap":"100000"}]}]
            if path==n.CONFIG:return [dict(cfg)]
            if path==n.MARGIN:
                cfg["marginType"]=params["marginType"];return {"code":200}
            if path==n.LEVERAGE:
                cfg["leverage"]=params["leverage"];return {"leverage":cfg["leverage"]}
            if path==n.ORDER:return dict(clientOrderId=params["newClientOrderId"],status="FILLED",executedQty=params["quantity"],avgPrice=params["price"],orderId=42)
            if path==n.ALGO:return dict(clientAlgoId=params["clientAlgoId"],algoStatus="NEW")
            raise AssertionError((method,path))
        with patch.object(n,"signed",side_effect=fake),patch.object(n,"snapshot",return_value=snap()),patch.object(n,"public",side_effect=lambda path,**kw: quote() if path=="ticker/bookTicker" else mark()):
            self.e.prepare_entry(self.pair,self.s,snap(),[],D(100),{1:D(0),-1:D(0)},"BTCUSDT",quote(),mark(),signal(),D(".0001"))
        self.assertEqual(cfg["marginType"],"ISOLATED")
        self.assertEqual(n.trades()[0]["state"],"protected")
        self.assertEqual(n.trades()[0]["leverage"],cfg["leverage"])

    def test_rate_limit_no_blind_retry(self):
        with patch.object(self.e,"cycle",side_effect=HTTPException(429,"limited")) as cycle:
            self.e.tick()
            self.assertGreater(self.e.retry,n.now()+290000)
            self.e.tick()
            self.assertEqual(cycle.call_count,1)

    def test_process_lock(self):
        with n.process_lock():
            with self.assertRaises(HTTPException):
                with n.process_lock():pass

    def test_income_transfer_latches(self):
        self.e.initialized=True;n.put_state(self.s)
        def fake(pair,method,path,**params):
            if path==demo.MODE:return {"dualSidePosition":False}
            if path==n.MULTI:return {"multiAssetsMargin":False}
            if path==n.INCOME:return [{"incomeType":"TRANSFER","asset":"USDT"}]
            return []
        with patch.object(demo,"credentials",return_value=self.pair),patch.object(n,"signed",side_effect=fake),patch.object(n,"snapshot",return_value=snap()),patch.object(self.e,"scan") as scan:
            self.e.cycle()
            self.assertIn("Посторонние",n.state()["halt"])
            scan.assert_not_called()

if __name__=="__main__":unittest.main()
