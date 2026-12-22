import tempfile
import unittest
from decimal import Decimal
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import autonomous50 as a
from app.main import app
from app.market50 import Quote
from app.strategies50 import Decision

def quote(symbol, t, price):
    p=Decimal(str(price))
    return Quote(symbol,int(t*1000),p,p,Decimal(10),Decimal(10))

class TestAutonomous(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory()
        self.env=patch.dict('os.environ',BQA_DB=self.dir.name+'/data.sqlite')
        self.env.start()
        a.STOP.clear()
        self.t=1000.
        self.state=a.new_state(30,self.t)
        self.state['status']='running'
        self.session=a.Session(self.state,lambda:self.t)

    def tearDown(self):
        a.STOP.clear()
        self.env.stop()
        self.dir.cleanup()

    def inject(self,symbol,price,t):
        self.t=t
        self.session.quote(quote(symbol,t,price))

    def test_signal_and_preserve_position_after_reconnect(self):
        for i in range(13):
            self.inject('BTCUSDT',100+i*.07,1000+i*5)
        self.assertIsNotNone(self.session.portfolio.position)
        symbol=self.session.portfolio.position['symbol']
        self.session.feed_status({'state':'reconnecting'})
        self.assertEqual(self.session.history,{})
        stored=a.load()
        self.assertEqual(stored['portfolio']['position']['symbol'],symbol)
        self.session=a.Session(stored,lambda:self.t)
        self.session.state['close_requested']=True
        self.inject('ETHUSDT',120,1070)
        self.assertIsNotNone(self.session.portfolio.position)
        self.inject('BTCUSDT',101,1075)
        self.assertIsNone(self.session.portfolio.position)
        self.assertEqual(a.load()['status'],'done')
        self.assertEqual(a.load()['portfolio']['trades'],1)
        response=TestClient(app).get('/autonomous/export')
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.json()['events']),2)
        self.assertFalse(response.json()['export_truncated'])
        self.assertEqual(response.json()['statistics']['overall']['trades'],1)
        self.assertEqual(response.json()['statistics']['expense_sensitivity']['covered_trades'],1)
        self.assertEqual(TestClient(app).get('/autonomous/analytics').json()['statistics']['overall']['trades'],1)

    def test_flat_and_deadline_without_entry(self):
        for i in range(25):
            self.inject('BTCUSDT',100,1000+i*5)
        self.assertIsNone(self.session.portfolio.position)
        self.inject('BTCUSDT',100,2800)
        self.assertEqual(a.load()['status'],'done')
        self.assertEqual(a.load()['portfolio']['balance'],50)

    def test_stale_quote_ignored(self):
        self.t=1100.
        self.session.quote(quote('BTCUSDT',1000,100))
        self.assertEqual(self.session.state['received'],0)

    def test_api_guard_and_duration(self):
        client=TestClient(app)
        self.assertEqual(client.get('/autonomous').status_code,200)
        self.assertEqual(client.post('/autonomous/control?action=start').status_code,400)
        self.assertEqual(client.post('/autonomous/control?action=start&minutes=31',
                        headers={'X-Autonomous':'paper-only'}).status_code,422)

    def test_recovery_required(self):
        p=self.session.portfolio
        self.assertTrue(p.open('BTCUSDT','SHORT',100,100,1000,1000))
        self.session.checkpoint()
        client=TestClient(app)
        self.assertEqual(client.post('/autonomous/control?action=start',
                       headers={'X-Autonomous':'paper-only'}).status_code,409)
        self.assertTrue(client.get('/autonomous/status').json()['position_quote_stale'])

    def fixed(self, side="LONG"):
        return Decision(side, "trend", .0005, .004, .0014, "candidate",
                        stressed_cost=.0021, stressed_score=.0005, target_move=.003)

    def test_wait_for_next_quote_and_reject_pre_decision_fill(self):
        with patch.object(a,"evaluate",return_value=self.fixed()):
            self.inject("BTCUSDT",100,1000)
            self.assertIsNotNone(self.session.pending)
            self.assertIsNone(self.session.portfolio.position)
            # New symbol quote received after selection but timestamp from before it.
            self.t=1001.
            self.session.quote(quote("BTCUSDT",999.9,100))
            self.assertIsNone(self.session.portfolio.position)
            self.inject("BTCUSDT",100.1,1005)
            self.assertIsNotNone(self.session.portfolio.position)
            event=self.state["events"][-1]
            self.assertGreater(event["quote_time"],event["signal_quote_time"])
            self.assertGreaterEqual(event["quote_time"],event["decision_at"])
            self.assertGreaterEqual(event["observed_at"],event["quote_time"])
            # Exit, then a cached/retroactive quote cannot create a fill.
            self.inject("BTCUSDT",101,1010)
            exit=self.state["events"][-1]
            self.assertEqual(exit["event"],"exit")
            self.t=1011
            self.session.quote(quote("ETHUSDT",1009.5,100))
            self.assertIsNone(self.session.portfolio.position)
            self.session.clear_pending()
            self.inject("ETHUSDT",100.1,1015)
            self.assertIsNone(self.session.portfolio.position)
            self.assertEqual(self.session.pending["symbol"],"ETHUSDT")
            self.inject("ETHUSDT",100.2,1020)
            entries=[e for e in self.state["events"] if e["event"]=="entry"]
            self.assertEqual(len(entries),2)
            self.assertGreater(entries[-1]["quote_time"],exit["quote_time"])
            self.assertGreaterEqual(entries[-1]["observed_at"],exit["observed_at"])

    def test_confirmation_changed_signal_rejected(self):
        with patch.object(a,"evaluate",return_value=self.fixed()):
            self.inject("BTCUSDT",100,1000)
        with patch.object(a,"evaluate",return_value=self.fixed("SHORT")):
            self.inject("BTCUSDT",100,1005)
        self.assertIsNone(self.session.portfolio.position)
        self.assertEqual(self.session.reasons["signal_changed"],1)

    def test_disconnect_cancels_pending_and_rewarms(self):
        with patch.object(a,"evaluate",return_value=self.fixed()):
            self.inject("BTCUSDT",100,1000)
            self.assertIsNotNone(self.session.pending)
            self.session.feed_status({"state":"reconnecting"})
            self.assertIsNone(self.session.pending)
            self.assertEqual(self.session.decisions,{})
            self.inject("BTCUSDT",100,1005)
            self.assertIsNone(self.session.portfolio.position)

    def test_rank_does_not_count_same_quote_repeatedly(self):
        with patch.object(a,"evaluate",return_value=self.fixed()):
            self.inject("BTCUSDT",100,1000)
            self.session.rank(1001,True)
            self.session.rank(1002,True)
        self.assertEqual(self.state["evaluated"],1)

    def test_stop_cancels_pending_no_entry(self):
        with patch.object(a,"evaluate",return_value=self.fixed()):
            self.inject("BTCUSDT",100,1000)
            self.state["close_requested"]=True
            self.inject("BTCUSDT",100,1005)
        self.assertIsNone(self.session.portfolio.position)
        self.assertIsNone(self.session.pending)
        self.assertEqual(self.state["status"],"done")

    def test_pending_expiration_no_retroactive_fill(self):
        with patch.object(a,"evaluate",return_value=self.fixed()):
            self.inject("BTCUSDT",100,1000)
            self.inject("BTCUSDT",100,1013)
        self.assertIsNone(self.session.portfolio.position)
        self.assertEqual(self.session.reasons["pending_expired"],1)

    def test_full_statistics_even_if_export_is_truncated(self):
        import json
        from contextlib import closing
        p=self.session.portfolio
        entry=p.open("BTCUSDT","LONG",100,100,1000,1000)
        exit=p.mark("BTCUSDT",101,101,1005,1005,force=True)
        self.state["event_count"]=5002
        self.session.checkpoint()
        with closing(a.connect()) as db,db:
            db.executemany("INSERT INTO autonomous50_events VALUES (?,?,?)",
                           ((self.state["id"],i+1,json.dumps(entry if i%2==0 else exit))
                            for i in range(5002)))
        payload=TestClient(app).get("/autonomous/export").json()
        self.assertTrue(payload["export_truncated"])
        self.assertEqual(len(payload["events"]),5000)
        self.assertEqual(payload["statistics"]["overall"]["trades"],2501)
