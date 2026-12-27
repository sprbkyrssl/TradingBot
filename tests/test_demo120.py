import os
import tempfile
import unittest
from unittest.mock import patch,Mock
from decimal import Decimal as D
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import demo120 as n, demo110 as b, stream120 as f, testnet as demo
from app.main import app
from tests.test_demo110 import contract, snap, plan

T=1700000000000
SYM="BTCUSDT"

def book(t=T,seq=10,bid="100",ask="100.02"):
    return dict(e="bookTicker",s=SYM,T=t,E=t,u=seq,b=bid,a=ask,B="100",A="100",st=1)

def depth(t=T,seq=10):
    return dict(e="depthUpdate",s=SYM,T=t,E=t,u=seq,b=[["100","20"]]*5,a=[["100.02","2"]]*5,st=1)

def trade(t=T,seq=10,maker=False):
    return dict(e="aggTrade",s=SYM,T=t,E=t,a=seq,p="100",q="2",m=maker,st=1)

def mark(t=T):
    return dict(e="markPriceUpdate",s=SYM,E=t,p="100",r="0.0001",st=1)

def row(stamp=T,side=1,weak=False):
    # Strong observed movement yields a candidate after full estimated cost.
    w=[((stamp+i*1000)/1000,100+side*(i+6)*.15,100+side*(i+6)*.15+.02) for i in range(-6,1)]
    last=w[-1]
    return dict(book=f.Book(SYM,stamp,last[1],last[2],100,100,10),
                depth=.6*side,flow=(-.6 if weak else .6)*side,
                mark=dict(symbol=SYM,time=stamp,markPrice=str(last[1]),lastFundingRate=".0001"),
                samples=w,broad=[])

class Stream(unittest.TestCase):
    def setUp(self):
        self.h=f.Hub();self.h.set_universe([SYM,"SOLUSDT"])
    def focus(self):
        self.h.accept("broad",book(),at=T)
        self.h.rotate(stamp=T)
        self.assertIn(SYM,self.h.focus)
    def test_urls_demo_only(self):
        for route in ("broad","depth","market"):
            u=f.url(route,[SYM])
            self.assertTrue(u.startswith("wss://demo-fstream.binance.com/"))
        with self.assertRaises(ValueError):f.url("depth",["evil.com/USDT"])
    def test_empty_focus_does_not_wait_90_sec(self):
        self.h.rotate(stamp=T)
        self.h.accept("broad",book(T+1000),at=T+1000)
        self.assertIn(SYM,self.h.rotate(stamp=T+1000))
    def test_broad_rejects_stale_crossed_cminvalid(self):
        self.h.accept("broad",book(T-10000),at=T)
        self.h.accept("broad",book(bid="101"),at=T)
        self.h.accept("broad",dict(book(),st=2),at=T)
        self.assertFalse(self.h.books)
    def test_ordered_and_coalesced(self):
        self.focus()
        self.h.accept("depth",book(),at=T)
        self.h.accept("depth",book(T+500,11),at=T+500)
        self.h.accept("depth",book(T+600,10),at=T+600)
        self.assertEqual(len(self.h.fast_history[SYM]),1)
        self.assertEqual(self.h.fast[SYM].seq,11)
        self.h.accept("depth",book(T+14000,12),at=T+14000)
        self.assertEqual(len(self.h.fast_history[SYM]),1)
    def test_depth_flow_and_mark(self):
        self.focus()
        self.h.accept("depth",book(T+1000),at=T+1000)
        self.h.accept("depth",depth(T+1000),at=T+1000)
        self.h.accept("market",trade(),at=T)
        self.h.accept("market",trade(T+1000,11),at=T+1000)
        self.h.accept("market",mark(T+1000),at=T+1000)
        r=self.h.view(T+1000)[SYM]
        self.assertGreater(r["depth"],.5);self.assertEqual(r["flow"],1)
        self.assertIsNotNone(r["book"]);self.assertIsNotNone(r["mark"])
        self.assertIsNone(self.h.view(T+6000)[SYM]["book"])
    def test_generation_and_disconnect_clear(self):
        self.focus()
        self.h.accept("depth",book(),at=T,generation=self.h.generation-1)
        self.assertFalse(self.h.fast)
        self.h.accept("depth",book(),at=T,generation=self.h.generation)
        self.assertTrue(self.h.fast)
        self.h.reset("depth");self.assertFalse(self.h.fast)
    def test_watchlist_bounded(self):
        syms=[f"TEST{i}USDT" for i in range(100)];self.h.set_universe(syms)
        for sym in syms:self.h.accept("broad",dict(book(),s=sym),at=T)
        self.assertEqual(len(self.h.rotate(stamp=T)),24)

class Signals(unittest.TestCase):
    def test_turbo_long_and_short(self):
        for direction in (1,-1):
            d=n.signal(row(side=direction),"turbo",T)
            self.assertEqual(d.side,"LONG" if direction==1 else "SHORT")
            self.assertGreater(d.score,0)
    def test_cost_filter(self):
        self.assertEqual(n.signal(row(),"turbo",T,fee=D(".02")).reason,"cost_buffer")
    def test_flow_conflict(self):
        self.assertEqual(n.signal(row(weak=True),"turbo",T).reason,"flow_conflict")
    def test_stale_and_warmup(self):
        self.assertEqual(n.signal(row(),"turbo",T+4000).reason,"stale_stream")
        r=row();r["samples"]=r["samples"][:2]
        self.assertEqual(n.signal(r,"turbo",T).reason,"warming_price")
    def test_fee_and_attempt_rate(self):
        self.assertEqual(n.admission([dict(opened=T-i*1000) for i in range(30)],"turbo",T),"order_rate")
        self.assertEqual(n.admission([dict(opened=T-120000,closed=T-1000,fees="15")],"turbo",T),"hourly_fee_budget")
        self.assertIsNone(n.admission([],"turbo",T))
    def test_loss_streak(self):
        rows=[dict(opened=T-120000,closed=T-i*1000,net="-1") for i in range(5)]
        self.assertEqual(n.admission(rows,"turbo",T),"loss_streak_cooldown")
    def test_exit_net_not_gross(self):
        t=dict(entry="100",filled="5",qty="5",direction=1,cost=".003")
        self.assertLess(n.net_exit(t,f.Book(SYM,T,100.1,100.2,5,5,1),T),0)
        self.assertGreater(n.net_exit(t,f.Book(SYM,T,101,101.1,5,5,2),T),0)
        self.assertIsNone(n.net_exit(t,f.Book(SYM,T,101,101.1,5,5,2),T+5000))

class Engine(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ,BQA_DB=tmp.name+"/db.sqlite"))
        self.e=n.Engine()
    def test_profile_persistence_and_mode_guard(self):
        self.assertEqual(n.get_profile(),"adaptive")
        self.e.select_profile("turbo");self.assertEqual(n.get_profile(),"turbo")
        b.put_state(dict(mode="running",identity="x",baseline="1000",wallet="1000"))
        with self.assertRaises(HTTPException):self.e.select_profile("adaptive")
    def test_history_and_equity_preserved(self):
        t=plan();t.update(net="1.20",fees=".3",gross_pnl="1.5",funding="0",closed=b.now())
        b.save(t,"done","test",create=True)
        b.put_state(dict(mode="paused",identity="x",baseline="1000",wallet="1000",allocated="1001.2",used="0"))
        self.e.on_snapshot(b.state(),snap(),[])
        s=self.e.status()
        self.assertEqual(s["closed_count"],1);self.assertEqual(D(s["net"]),D("1.2"))
        self.assertEqual(n.equity_series()[0]["equity"],1001.2)
        self.assertEqual(len(b.trades(False)),1)
    def test_signal_revalidation_requires_connected(self):
        with self.assertRaises(HTTPException):self.e.revalidate_signal(SYM,n.signal(row(),"turbo",T),D(".0005"),D(0))
    def test_protected_only_net_exit(self):
        t=plan();t.update(profile="turbo",state="protected",entry="100",filled=t["qty"],cost=".003")
        p=dict(amount=D(t["qty"]),pnl=D(2))
        orders=[dict(clientAlgoId=t["id"]+k) for k in ("stop","target")]
        fresh=f.Book(SYM,b.now(),102,102.01,100,100,12)
        with patch.object(self.e.hub,"view",return_value={SYM:dict(book=fresh,flow=.5,depth=.5)}),patch.object(self.e,"close_position") as close:
            self.e.reconcile(("a","b"),t,p,orders,False)
            close.assert_called_once()
        with patch.object(self.e.hub,"view",return_value={SYM:dict(book=fresh,flow=.5,depth=.5)}),patch.object(self.e,"close_position") as close:
            self.e.reconcile(("a","b"),t,p,orders[:1],False)
            self.assertIn("потеря защиты",close.call_args.args[-1])
    def test_stream_scan_to_guarded_entry(self):
        self.e.profile="turbo";self.e.meta={SYM:contract()};self.e.meta_at=b.now()
        stamp=b.now();self.e.hub.set_universe([SYM])
        info={k:dict(connected=True,last=stamp) for k in ("broad","depth","market")}
        with patch.object(self.e.feeds,"start"),patch.object(self.e.hub,"rotate"),patch.object(self.e.hub,"view",return_value={SYM:row(stamp)}),patch.object(self.e.hub,"status",return_value=dict(eligible=1,observed=1,streams=info)),patch.object(self.e,"prepare_entry") as enter:
            self.e.scan(("fake","fake"),{},snap(),[],D(800))
            enter.assert_called_once()
            self.assertEqual(enter.call_args.args[4],D(25))
            self.assertEqual(enter.call_args.args[6],SYM)
            self.assertEqual(self.e.stats["candidates"],1)
        info["market"]["connected"]=False
        with patch.object(self.e.feeds,"start"),patch.object(self.e.hub,"rotate"),patch.object(self.e.hub,"view",return_value={SYM:row(stamp)}),patch.object(self.e.hub,"status",return_value=dict(eligible=1,observed=1,streams=info)),patch.object(self.e,"prepare_entry") as enter:
            self.e.scan(("fake","fake"),{},snap(),[],D(800))
            enter.assert_not_called()
            self.assertIn("stream_not_ready",self.e.stats["reasons"])
 
    def test_routes_single_engine_and_headers(self):
        self.assertIs(b.engine,n.engine)
        client=TestClient(app)
        self.assertEqual(client.get("/demo120").status_code,200)
        self.assertEqual(client.get("/demo110").status_code,200)
        self.assertEqual(client.get("/demo120/status").status_code,403)
        headers={"X-BQA-Demo":"testnet"}
        self.assertEqual(client.post("/demo120/profile/turbo",headers=headers).status_code,403)
        self.assertEqual(client.get("/demo120/equity?hours=2",headers=headers).status_code,409)
        self.assertFalse(client.get("/demo120/status",headers=headers).json()["real_trading"])

if __name__=="__main__":unittest.main()
