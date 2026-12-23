import copy
import tempfile
import time
import unittest
from unittest.mock import patch
from contextlib import closing
from fastapi.testclient import TestClient
from app import autonomous50 as a, release100 as rel, testnet as demo, execution as ex
from app.history import connect
from app.main import app
from app.policy55 import POLICY_VERSION, STRATEGIES


def qualified():
    return dict(paper_only=True, complete=True, train_ids=[1,2,3], validation_ids=[4,5],
                assessment={"criteria_met":True,"gates":{"sample":True}},
                evidence=dict(policy_version=POLICY_VERSION,source="offline_baseline_replay",as_of=100.,
                              strategies={s:{"status":"veto" if s=="trend" else "monitor"} for s in STRATEGIES}),
                validation=[{k:dict(complete=True, source_finished_at=t,coverage={"last_receipt":t,"stream_sha256":"abc"})
                             for k in ("fixed","learned","stress")} for t in (200.,300.)])


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.env=patch.dict("os.environ",BQA_DB=self.tmp.name+"/db.sqlite")
        self.env.start()
        self.client=TestClient(app)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_persistent_dedup_integrity_and_limits(self):
        r=qualified()
        rid=rel.store_report(r)
        self.assertEqual(rel.store_report(copy.deepcopy(r)),rid)
        self.assertEqual(rel.get_report(rid),r)
        self.assertEqual(len(rel.summaries()),1)
        self.assertEqual(self.client.get("/autonomous/lab/reports/"+rid).json(),r)
        with patch.object(rel,"MAX_REPORTS",1):
            with self.assertRaises(rel.ReleaseError):
                rel.store_report(dict(r,complete=False))
            self.assertEqual(rel.store_report(r),rid)
        with closing(connect()) as db,db:
            db.execute("UPDATE lab100_reports SET payload=? WHERE id=?",(b"{}",rid))
        self.assertEqual(self.client.get("/autonomous/lab/reports/"+rid).status_code,404)
        self.assertFalse(rel.summaries()[0]["criteria_met"])

    def test_lab_api_saves_server_result_not_user_payload(self):
        r=qualified()
        with patch.object(a,"run_lab",return_value=r):
            x=self.client.post("/autonomous/lab/run",json={"train_ids":[1,2,3],"validation_ids":[4,5]},
                               headers={"X-Autonomous":"paper-only"})
        self.assertEqual(x.status_code,200)
        self.assertTrue(x.json()["saved"])
        self.assertEqual(rel.get_report(x.json()["saved_report_id"]),r)
        self.assertEqual(self.client.post("/autonomous/lab/run",json={"train_ids":[],"validation_ids":[],"criteria_met":True},
                         headers={"X-Autonomous":"paper-only"}).status_code,422)

    def test_forward_requires_candidate_recording_and_experiment(self):
        r=qualified()
        rid=rel.store_report(r)
        bad=rel.store_report(dict(r,complete=False))
        h={"X-Autonomous":"paper-only"}
        base="/autonomous/control?action=start&adaptive=true&research_enabled=true&lab_report_id="
        self.assertEqual(self.client.post(base+rid+"&mode=career",headers=h).status_code,422)
        self.assertEqual(self.client.post(base+rid+"&record_market=false",headers=h).status_code,422)
        self.assertEqual(self.client.post(base+bad,headers=h).status_code,409)
        trial=self.client.get("/autonomous/readiness/"+rid).json()
        self.assertTrue(trial["forward_allowed"])
        self.assertFalse(trial["criteria_met"])
        self.assertFalse(trial["real_trading_ready"])
        with patch.object(a.threading,"Thread") as thread, patch.object(a,"WORKER",None), patch.object(a,"CURRENT",None):
            thread.return_value.is_alive.return_value=True
            x=self.client.post(base+rid,headers=h)
            self.assertEqual(x.status_code,200,x.text)
            s=a.load()
            self.assertEqual(s["policy_mode"],"forward")
            self.assertEqual(s["evidence"],r["evidence"])
            self.assertEqual(s["mode"],"experiment")
            self.assertEqual(s["portfolio"]["initial"],50)
            self.assertFalse(s["portfolio"]["params"].get("career",False))
        self.assertEqual(self.client.get("/autonomous/readiness/"+rid).json()["valid_trials"],0)

    def test_review_requires_all_trials_and_independent_completed_time(self):
        report=qualified();rid=rel.store_report(report)
        def trial(i):
            start=1000+i*30000;end=start+28800
            s=dict(id=i,lab_report_id=rid,evidence=report["evidence"],engine_version=rel.VERSION,
                   mode="experiment",policy_mode="forward",paper_only=True,status="done",started=start,
                   deadline=end,finished_at=end,event_count=80,recording={"complete":True,"disconnects":0})
            stats={"session_audit":{"closed_ledger_matches":True,"open_position":False,"risk_halt":False},
                   "overall":{"trades":40,"net":1.,"expense_sensitivity":{"stress_net":.5,"covered_trades":40}}}
            return s,stats,80
        runs=[trial(i) for i in (0,1,2)]
        x=rel.forward_review(rid,report,runs,now=100000.)
        self.assertTrue(x["criteria_met"])
        self.assertFalse(x["real_trading_ready"])
        self.assertFalse(x["demo_autonomous_enabled"])
        self.assertFalse(rel.forward_review(rid,report,runs[:-1],now=100000.)["criteria_met"])
        self.assertFalse(rel.forward_review(rid,report,runs+[runs[0]],now=100000.)["criteria_met"])
        self.assertFalse(rel.forward_review(rid,report,runs,now=100000.,overflow=True)["criteria_met"])
        runs[0][0]["finished_at"]-=1
        self.assertFalse(rel.forward_review(rid,report,runs,now=100000.)["criteria_met"])

    def test_page_and_demo_guard_read_only(self):
        self.assertEqual(self.client.get("/autonomous/readiness").status_code,200)
        self.assertEqual(self.client.post("/testnet/preflight").status_code,403)
        h={"X-BQA-Demo":"testnet"}
        self.assertEqual(self.client.post("/testnet/preflight",headers=h).status_code,409)
        snapshot=dict(positions=[],margin_orders="0",available="100",margin_balance="100",synced_ms=123)
        with patch.object(demo,"require_on"), patch.object(demo,"credentials",return_value=("fake","secret")), \
             patch.object(demo,"signed",return_value={"dualSidePosition":False}) as signed, \
             patch.object(demo,"account_data",return_value=snapshot), patch.object(ex,"records",return_value=[]), \
             patch.object(ex.demo_risk,"status",return_value={"halt":None}), \
             patch.object(demo,"_send",side_effect=AssertionError("unexpected raw request")), \
             patch.object(ex.engine,"running",False), patch.object(ex.engine,"flatten",False):
            r=self.client.post("/testnet/preflight",headers=h)
            self.assertTrue(r.json()["checks_passed"])
            self.assertTrue(r.json()["read_only"])
            self.assertFalse(r.json()["autonomous_demo_enabled"])
            signed.assert_called_once_with(demo.MODE,("fake","secret"))
            self.assertFalse(ex.engine.running)
