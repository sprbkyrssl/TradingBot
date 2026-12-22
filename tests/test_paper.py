import os
import tempfile
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app
from app.paper import Paper,MIN,STEP,advance,commit,load,status
from app.risk import Bar

T=10000*STEP
S='BTCUSDT'


def report(side='LONG'):
    return dict(as_of_ms=T,generated_ms=T+1000,trading=False,
                hours={'4':{S:dict(as_of_ms=T,decision=side)}})


def market(route,**kw):
    if route=='fundingRate':
        return []
    if kw['interval']=='4h':
        return [[T-i*STEP,100,101,99,100,10,T-(i-1)*STEP-1] for i in range(43,0,-1)]
    return [[t,100,101,99,100,10,t+MIN-1] for t in range(kw['startTime'],kw['endTime'],MIN)]


def account(side='LONG'):
    a=Paper()
    a.control('start',T)
    advance(a,report(side),market,T+MIN+3000)
    return a


class PaperTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(os.environ,BQA_DB=folder.name+'/test.sqlite'))

    def test_persist(self):
        a=account()
        self.assertIn(S,a.positions)
        self.assertTrue(commit(0,a))
        rev,b=load()
        self.assertEqual(a.cash,b.cash)
        self.assertEqual(a.positions,b.positions)
        self.assertEqual(a.atr(S),b.atr(S))
        advance(b,report(),market,T+2*MIN+3000)
        self.assertTrue(commit(rev,b))
        self.assertEqual(sum(e['event']=='entry' for e in status()['events']),1)

    def test_stop_wins_race(self):
        commit(0,account())
        rev,a=load()
        _,b=load()
        a.control('stop',T+MIN+10000)
        commit(rev,a)
        self.assertFalse(commit(rev,b))
        self.assertFalse(status()['positions'])

    def test_default(self):
        a=Paper()
        advance(a,report(),market,T+MIN+3000)
        self.assertFalse(a.positions)
        self.assertEqual(a.mode,'analysis')

    def test_fresh(self):
        a=Paper()
        a.control('start',T+2000)
        advance(a,report(),market,T+MIN+3000)
        self.assertFalse(a.positions)
        a.control('pause',T+3000)
        a.control('start',T+4000)
        advance(a,report(),market,T+20*MIN)
        self.assertFalse(a.positions)

    def test_hold(self):
        self.assertFalse(account('HOLD').positions)

    def test_pause(self):
        a=account()
        a.control('pause',T+MIN)
        self.assertIn(S,a.positions)
        a.minute(a.cursor,{S:Bar(open=100,low=90,high=115,close=102)})
        self.assertEqual(a.events[-1]['reason'],'stop')
        self.assertGreaterEqual(float(a.cash),49.5)

    def test_short(self):
        a=account('SHORT')
        a.minute(a.cursor,{S:Bar(open=100,low=90,high=101,close=95,funding='.001')})
        self.assertGreater(a.cash,50)
        self.assertGreater(a.funding,0)

    def test_backfill(self):
        a=account()
        advance(a,None,market,T+STEP+MIN+3000)
        self.assertFalse(a.positions)
        self.assertEqual(a.events[-1]['reason'],'expiry')

    def test_gap(self):
        a=account()
        with self.assertRaises(ValueError):
            advance(a,None,lambda *args,**kwargs:[],T+3*MIN)
        self.assertEqual(a.cursor,T+MIN)

    def test_api(self):
        with patch('app.paper.analysis'),patch('app.paper.monitor'),TestClient(app) as c:
            headers={'X-Paper':'virtual'}
            self.assertEqual(c.post('/paper/start').status_code,403)
            for cmd,mode in [('scan','analysis'),('start','running'),('pause','paused'),('stop','stopped')]:
                response=c.post('/paper/'+cmd,headers=headers).raise_for_status().json()
                self.assertEqual(response['mode'],mode)
                self.assertFalse(response['trading'])
            self.assertEqual(c.post('/paper/start',headers=headers).status_code,409)


class PaperCycle23(unittest.TestCase):
    def test_diagnostics(self):
        a = Paper()
        a.control('start',T)
        r = report('HOLD')
        r['hours']['4'][S]['reasons'] = ['low_confidence','no_consensus']
        advance(a,r,market,T+MIN+3000)
        self.assertEqual(a.events[-1]['holds'],dict(low_confidence=1,no_consensus=1))
        self.assertEqual(a.events[-1]['evaluated'],1)
        self.assertFalse(a.positions)

    def test_automatic_exits(self):
        for side in ('LONG','SHORT'):
            for reason in ('stop','target'):
                a = account(side)
                self.assertIn(S,a.positions)
                up = (side=='LONG') == (reason=='target')
                def feed(route,**kw):
                    rows = market(route,**kw)
                    for row in rows:
                        row[2 if up else 3] = 120 if up else 80
                    return rows
                advance(a,report(side),feed,T+2*MIN+3000)
                self.assertFalse(a.positions)
                self.assertEqual([e['event'] for e in a.events].count('entry'),1)
                self.assertEqual(a.events[-1]['reason'],reason)
                self.assertEqual(a.cash>50,reason=='target')
