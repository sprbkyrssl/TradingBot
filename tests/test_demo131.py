import unittest
from unittest.mock import patch,Mock,MagicMock
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import connection131 as c, demo120 as n, demo110 as b, testnet as demo
from app.main import app
from tests import test_demo120
from tests.test_demo110 import plan

class Connectivity(unittest.TestCase):
    def setUp(self):
        self.c=c.Connection()
        self.enterContext(patch.object(demo,"enabled",return_value=True))
        self.enterContext(patch.object(demo,"credentials",return_value=("fake","secret")))
        self.clock=self.enterContext(patch.object(c,"now",return_value=100000))

    def test_unchecked_no_network(self):
        with patch.object(demo,"account_data") as call:
            self.assertEqual(self.c.view()["state"],"unchecked")
            call.assert_not_called()

    def test_authenticated_read_only_and_poll(self):
        f=Mock()
        with patch.object(demo,"account_data",return_value={}) as call:
            self.assertEqual(self.c.probe(f)["state"],"verified")
            self.assertEqual(self.c.view()["state"],"verified")
            self.c.probe(f)
            call.assert_called_once_with(("fake","secret"))
            self.clock.return_value=135000
            self.c.probe(f);self.assertEqual(call.call_count,2)

    def test_rate_limit_not_bypassed(self):
        with patch.object(demo,"account_data",side_effect=HTTPException(429,"Rate limit")) as call:
            self.assertEqual(self.c.probe(Mock())["state"],"error")
            self.clock.return_value=150000
            self.c.probe(Mock(),True)
            call.assert_called_once()

    def test_failure_recovers(self):
        with patch.object(demo,"account_data",side_effect=[HTTPException(403,"Rejected"),{}]):
            self.assertEqual(self.c.probe(Mock())["error"]["http_status"],403)
            self.clock.return_value=131000
            self.assertEqual(self.c.probe(Mock())["state"],"verified")
            self.assertIsNone(self.c.view()["error"])

    def test_stale_and_disabled(self):
        self.c.success()
        self.clock.return_value=200001
        self.assertEqual(self.c.view()["state"],"stale")
        self.assertEqual(self.c.view(False)["state"],"disabled")

    def test_wrong_identity_no_signed_request(self):
        with patch.object(demo,"account_data") as call:
            self.assertEqual(self.c.probe(Mock(side_effect=HTTPException(409,"Wrong key")))["state"],"error")
            call.assert_not_called()

    def test_unexpected_error_no_secret(self):
        with patch.object(demo,"account_data",side_effect=RuntimeError("PRIVATE-SECRET")):
            self.assertNotIn("PRIVATE-SECRET",str(self.c.probe(Mock())))

    def test_numeric_exchange_code_only(self):
        conn=MagicMock()
        conn.getresponse.return_value.status=400
        conn.getresponse.return_value.read.return_value=b'{"code":-1021,"msg":"secret-data"}'
        with patch.object(demo,"clock",return_value=123),patch.object(demo.http.client,"HTTPSConnection",return_value=conn):
            with self.assertRaises(HTTPException) as ex:demo.signed(demo.ACCOUNT,("fake","secret"))
        self.assertIn("-1021",ex.exception.detail)
        self.assertNotIn("secret-data",ex.exception.detail)

class Lifecycle(unittest.TestCase):
    setUp=test_demo120.Engine.setUp
    def test_saved_running_paused_at_startup(self):
        b.put_state(dict(mode="running",halt="retained",identity="fake"))
        self.e.startup()
        self.assertTrue(self.e.stop_entries.is_set())
        self.assertEqual(b.state()["mode"],"paused")
        self.assertEqual(b.state()["halt"],"retained")
    def test_shutdown_preserves_positions_and_closing(self):
        b.put_state(dict(mode="running",halt=None,identity="fake"))
        t=plan();b.save(t,"pending","intent",create=True)
        with patch.object(demo,"_send") as call:self.e.shutdown()
        call.assert_not_called()
        self.assertEqual(b.state()["mode"],"paused")
        self.assertEqual(b.trades()[0]["id"],t["id"])
        self.assertTrue(self.e.stop_entries.is_set())
        with self.assertRaises(HTTPException):self.e.control("start")
        b.put_state(dict(mode="closing",halt="retained",identity="fake"))
        self.e.shutdown()
        self.assertEqual(b.state()["mode"],"closing")
    def test_pause_status_independent_of_api(self):
        b.put_state(dict(mode="paused",identity="fake",allocated="1000",used="0"))
        with patch.object(demo,"enabled",return_value=True):
            self.e.connection.success()
            s=self.e.status()
            self.assertEqual(s["mode"],"paused")
            self.assertEqual(s["connection"]["state"],"verified")
            self.assertEqual(s["message"],"Пауза входов")
    def test_route_protected_and_ui(self):
        client=TestClient(app)
        self.assertEqual(client.get("/demo131").status_code,200)
        html=client.get("/demo131").text
        self.assertIn("apiBadge",html);self.assertIn("/demo120/connection/check",html)
        self.assertNotIn("await call('/testnet/ping')",html)
        self.assertEqual(client.post("/demo120/connection/check").status_code,403)
        self.assertEqual(client.post("/demo120/connection/check",headers={"X-BQA-Demo":"testnet"}).status_code,403)
        with patch.object(n.engine,"check_connection",return_value={"state":"verified"}) as call:
            with patch.object(n.engine.shutting_down,"is_set",return_value=False):
                r=client.post("/demo120/connection/check",headers={"X-BQA-Demo":"testnet","X-BQA-Execution":"demo-only"})
            self.assertEqual(r.json()["state"],"verified")
            call.assert_called_once_with(True)

if __name__=="__main__":unittest.main()
