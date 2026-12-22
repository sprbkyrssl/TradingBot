import tempfile
import unittest
from decimal import Decimal
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import autonomous50 as a
from app.main import app
from app.market50 import Quote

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
