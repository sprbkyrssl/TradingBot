import unittest
from decimal import Decimal as D
from unittest.mock import patch
from app import intelligence130 as i, stream120 as f, demo120 as e, demo110 as base
from tests.test_demo120 import T,SYM,row,book
from tests import test_demo120
from fastapi.testclient import TestClient
from app.main import app

class Intelligence(unittest.TestCase):
    def test_adaptive_micro_does_not_wait_for_long_window(self):
        r=row()
        self.assertEqual(e.signal(r,"adaptive",T).reason,"warming_price")
        self.assertEqual(i.evaluate(r,"adaptive",T,D(".0005"),D(".0005")).decision.side,"LONG")
    def test_short_and_cost_gate(self):
        r=row(side=-1)
        self.assertEqual(i.evaluate(r,"adaptive",T,.0005,.0005).decision.side,"SHORT")
        self.assertEqual(i.evaluate(r,"adaptive",T,.02,.0005).decision.reason,"cost_buffer")
    def test_flow_not_bypassed(self):
        a=i.evaluate(row(weak=True),"adaptive",T,.0005,.0005)
        self.assertEqual(a.decision.reason,"flow_conflict")
        self.assertIsNotNone(a.alternative)
    def test_stale_and_missing(self):
        for k,reason in (("mark","stale_mark"),("book","stale_book")):
            r=row();r[k]=None
            self.assertEqual(i.evaluate(r,"adaptive",T,.0005,.0005).decision.reason,reason)
    def test_no_fake_warmup(self):
        r=row();r["samples"]=r["samples"][:3]+r["samples"][-1:]
        self.assertEqual(i.evaluate(r,"adaptive",T,.0005,.0005).decision.side,"HOLD")
    def test_flat_market(self):
        r=row();r["samples"]=[(t,100,100.02) for t,b,a in r["samples"]]
        self.assertEqual(i.evaluate(r,"adaptive",T,.0005,.0005).decision.reason,"no_momentum")
    def test_shadow_observed_and_missing(self):
        sh=i.Shadow();r=row(weak=True);a=i.evaluate(r,"adaptive",T,.0005,.0005)
        self.assertEqual(sh.update({SYM:r},{SYM:a},T),[])
        self.assertEqual(len(sh.pending),1)
        r2=row(T+30000)
        done=sh.update({SYM:r2},{},T+30000)
        self.assertEqual(done[0][-1],"observed");self.assertIsNotNone(done[0][-2])
        sh.update({SYM:r},{SYM:a},T)
        self.assertEqual(sh.update({}, {},T+50000)[0][-1],"missing_exit")
    def test_planned_rotation_retains_overlap(self):
        h=f.Hub();syms=[f"TEST{x}USDT" for x in range(30)];h.set_universe(syms)
        for sym in syms:h.accept("broad",dict(book(),s=sym),at=T)
        first=h.rotate(stamp=T)
        keep=first[-1]
        h.accept("depth",dict(book(),s=keep),at=T)
        for sym in syms:h.accept("broad",dict(book(T+181000,11),s=sym),at=T+181000)
        h.rotate(stamp=T+181000)
        overlap=set(first)&set(h.focus)
        self.assertGreaterEqual(len(overlap),18)
        self.assertIn(keep,overlap)
        h.reset("depth",planned=True)
        self.assertIn(keep,h.fast_history)
        self.assertEqual(h.info["depth"]["planned"],1)
        self.assertEqual(h.info["depth"]["reconnects"],0)
        h.reset("depth");self.assertFalse(h.fast_history)

class Integration(unittest.TestCase):
    setUp=test_demo120.Engine.setUp
    def test_new_page_and_version(self):
        c=TestClient(app);self.assertEqual(c.get("/demo130").status_code,200)
        s=self.e.status();self.assertEqual(s["version"],"1.3.1")
        self.assertIn("versions",s);self.assertIn("resources",s)
    def test_version_tag(self):
        t={"opened":T,"expires":T+300000}
        self.e.finalize_plan(t,i.evaluate(row(),"adaptive",T,.0005,.0005).decision)
        self.assertEqual(t["engine_version"],"1.3.1")
