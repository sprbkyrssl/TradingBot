import os
import tempfile
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app

class API(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, BQA_DB=tmp.name+"/database.sqlite"))
        self.client = self.enterContext(TestClient(app))
        self.key = dict(model="demo", symbol="BTCUSDT", hours=4, issued=1000)
        self.forecast = dict(self.key, entry=100, predicted=.01, band=.005)
        self.result = dict(self.key, close_time=15400, closing=99)

    def test_roundtrip(self):
        c = self.client
        self.assertFalse(c.get("/health").json()["trading"])
        self.assertEqual(c.post("/forecasts", json=self.forecast).status_code,201)
        self.assertEqual(c.post("/forecasts", json=self.forecast).status_code,409)
        self.assertEqual(c.post("/results", json=self.result).status_code,200)
        self.assertEqual(c.post("/results", json=self.result).status_code,409)
        url="/review?model=demo&symbol=BTCUSDT&hours=4"
        self.assertEqual(c.get(url).json()["directions"],{"LONG → SHORT":1})
        self.assertEqual(c.get(url.replace("demo","other")).json()["settled"],0)

    def test_invalid(self):
        for change in [dict(entry=0),dict(hours=5),dict(issued=9999999999),dict(api_key="x")]:
            self.assertEqual(self.client.post("/forecasts",json=self.forecast|change).status_code,422)
        self.assertEqual(self.client.post("/results",json=self.result|dict(close_time=1)).status_code,422)
