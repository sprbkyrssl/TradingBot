import os
import tempfile
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import app
from app import demo110 as base, demo120 as bot, risk180 as risk

class DailyLimit(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,BQA_DB=folder+"/test.db"))
        self.client=TestClient(app)
        self.headers={"X-BQA-Demo":"testnet","X-BQA-Execution":"demo-only"}
        self.post=lambda value:self.client.post("/demo120/daily-limit/"+str(value),headers=self.headers)
        self.history=[dict(net="-34.84",closed=1000,engine_version="1.7.0")]

    def test_upgrade(self):
        result=risk.budget(self.history,1001,risk.get_limit())
        self.assertEqual(result["limit"],300)
        self.assertEqual(result["remaining"],265.16)
        self.assertFalse(result["blocked"])
        self.assertTrue(risk.budget(self.history,1001,10)["blocked"])
        self.assertIn("dayLimit",self.client.get("/demo181").text)

    def test_boundary(self):
        rows=[dict(net="-299",closed=1000),dict(net="100",closed=1100)]
        self.assertFalse(risk.budget(rows,1200)["blocked"])
        rows.append(dict(state="pending"))
        self.assertTrue(risk.budget(rows,1200)["blocked"])
        self.assertFalse(risk.budget(rows,1000+risk.DAY)["blocked"])

    def test_save(self):
        base.put_state({"mode":"paused"})
        self.assertEqual(self.post(10).status_code,200)
        self.assertEqual(risk.get_limit(),10)
        self.assertEqual(self.post(300).json(),{"limit":300})
        self.assertEqual(risk.get_limit(),300)

    def test_reject(self):
        self.assertEqual(self.client.post("/demo120/daily-limit/2",headers={"X-BQA-Demo":"testnet"}).status_code,403)
        for bad in (0,-1,301,"3.5"):
            self.assertEqual(self.post(bad).status_code,422)
        for mode in ("running","closing"):
            base.put_state({"mode":mode})
            self.assertEqual(self.post(15).status_code,409)
        base.put_state({"mode":"paused"})
        with patch.object(base,"trades",return_value=[dict(state="pending")]):
            self.assertEqual(self.post(15).status_code,409)
        self.assertEqual(risk.get_limit(),300)

    def test_final_guard(self):
        self.assertEqual(self.post(10).status_code,200)
        engine=bot.Engine()
        engine.observe_only=False
        with patch.object(base,"trades",return_value=[dict(net="-9.5",closed=base.now())]),patch.object(base,"signed") as send:
            with self.assertRaises(HTTPException) as exc:
                engine.enter((),dict(engine_version="1.8.1",margin="12",risk="1",leverage=5))
            self.assertEqual(exc.exception.detail,"daily_loss_limit")
            send.assert_not_called()
