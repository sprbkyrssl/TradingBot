import unittest
from decimal import Decimal as D
from fastapi.testclient import TestClient
from app.main import app
from app.risk import Account,Rules,Replay,Tick,Signal,replay
from replay9 import sample,STEP

def candle(p=100,**updates):
    return dict(open=p,low=p-1,high=p+1,close=p)|updates


def setup(**rules):
    a=Account(Rules(**rules))
    for i in range(43):
        a.tick(Tick(ms=i*STEP,bars={'A':candle(100+i%2),'B':candle(100+i%2),'C':candle(100+i%3)}))
    return a


def advance(a,bar=None,signals=(),kill=False):
    a.tick(Tick(ms=a.ms,bars={'A':bar or candle(),'B':candle(),'C':candle()},
                signals=[Signal(symbol=s,side=d,hours=24) for s,d in signals],kill=kill))


class Risk(unittest.TestCase):
    def test_risk_and_slots(self):
        a=setup()
        advance(a,signals=[('A','LONG'),('B','SHORT'),('C','LONG'),('B','LONG')])
        self.assertEqual(len(a.positions),2)
        self.assertEqual([e['reason'] for e in a.events if e['event']=='reject'],['correlation','slots'])
        self.assertTrue(all(e['risk']<=D('.50') for e in a.events if e['event']=='entry'))

    def test_stop_first(self):
        for side in ['LONG','SHORT']:
            a=setup()
            advance(a,candle(high=120,low=80),[('A',side)])
            self.assertEqual(a.events[-1]['reason'],'stop')
            self.assertGreaterEqual(a.cash,D('49.5'))
            self.assertGreater(a.fees,0)
            self.assertGreater(a.slippage,0)

    def test_target(self):
        for side in ['LONG','SHORT']:
            a=setup()
            advance(a,candle(high=120) if side=='LONG' else candle(low=80),[('A',side)])
            self.assertEqual(a.events[-1]['reason'],'target')
            self.assertAlmostEqual(a.cash-D(50),2*a.events[0]['risk'])

    def test_trailing(self):
        a=setup()
        advance(a,candle(high=104,close=103),[('A','LONG')])
        self.assertGreater(a.positions['A']['stop'],a.events[0]['stop'])

    def test_gap(self):
        a=setup()
        advance(a,signals=[('A','LONG')])
        advance(a,candle(92))
        self.assertEqual(a.events[-1]['reason'],'gap_stop')
        self.assertLess(a.cash,D('49.5'))

    def test_kill(self):
        a=setup()
        advance(a,signals=[('A','SHORT')])
        advance(a,kill=True)
        self.assertFalse(a.positions)
        for _ in range(7):
            advance(a,signals=[('A','LONG')])
        self.assertEqual(a.events[-1]['reason'],'kill')

    def test_daily(self):
        a=setup()
        advance(a,signals=[('A','LONG')])
        advance(a,candle(85))
        self.assertEqual(a.halt,'daily')
        advance(a,signals=[('A','LONG')])
        self.assertEqual(a.events[-1]['reason'],'daily')
        while a.ms%86400000:
            advance(a)
        advance(a,signals=[('A','LONG')])
        self.assertIn('A',a.positions)

    def test_drawdown(self):
        a=setup()
        advance(a,signals=[('A','LONG')])
        advance(a,candle(50))
        self.assertEqual(a.halt,'drawdown')
        self.assertFalse(a.positions)

    def test_funding(self):
        for side,sign in [('LONG',-1),('SHORT',1)]:
            a=setup()
            advance(a,candle(funding='.001'),[('A',side)])
            self.assertEqual(a.funding,0)
            advance(a,candle(funding='.001'))
            self.assertEqual(a.funding,sign*a.positions['A']['q']*D('.1'))

    def test_validation(self):
        with self.assertRaises(ValueError):
            Rules(leverage=3)
        with self.assertRaises(ValueError):
            Replay(ticks=[dict(ms=i*STEP,bars={'A':candle()}) for i in [0,2]])

    def test_leverage(self):
        a=setup(atr_multiple='.01',leverage=1)
        advance(a,signals=[('A','LONG')])
        e=a.events[0]
        self.assertLess(e['qty']*e['fill'],D(50))

    def test_sample(self):
        req=sample()
        result=replay(req)
        self.assertEqual(result['net'],sum(e['net'] for e in result['events'] if e['event']=='exit'))
        with TestClient(app) as c:
            data=c.post('/risk/replay',json=req.model_dump(mode='json')).raise_for_status().json()
            self.assertAlmostEqual(float(result['net']),float(data['net']))
            self.assertFalse(data['trading'])
