import json
import tempfile
import unittest
from unittest.mock import patch
from app.history import connect, save
from app.journal30 import record
from app.strategy24 import study, STEP
from app.strategy22 import series
from app.strategy30 import Learner, optimize
from evaluate8 import ROOT, START, frame

ROW = dict(atr=1.,ema_gap=.2,macd_hist=.1,rsi=53)


class Learning30(unittest.TestCase):
    def test_gradient_and_flat(self):
        m = Learner()
        self.assertEqual(m.predict(ROW)['p_up'],.5)
        m.observe(ROW,100,101,0)
        self.assertGreater(m.predict(ROW)['p_up'],.5)
        m.observe(ROW,100,99,0)
        self.assertLess(m.predict(ROW)['p_up'],.5)
        self.assertEqual(m.predict(dict(ROW,atr=0))['side'],'HOLD')

    def test_stress_window(self):
        good = dict(confidence=.6,trade=dict(net=.01,costs=.001))
        weak = dict(confidence=.53,trade=dict(net=.001,costs=.002))
        self.assertIsNone(optimize([good]*19))
        self.assertIsNone(optimize([weak]*100))
        self.assertIsNone(optimize([good]*20+[weak]*100))
        self.assertEqual(optimize([weak]*30+[good]*20)[1],.58)

    def test_causality_and_accounting(self):
        bars,rates = json.loads((ROOT/'raw8/DOTUSDT.json').read_text())
        df = frame('DOTUSDT',bars,rates)
        def replay():
            m = Learner()
            rows = series(df)
            study(df,rows,rates,START,learner=m)
            r = m.report(rows[-1])
            self.assertEqual(r['total']['n'],300)
            self.assertAlmostEqual(r['total']['adaptive']['net'],
                sum(x['adaptive']['net'] for x in r['periods']))
            return [h['plan'] for h in m.history]
        first = replay()
        df.loc[2700:,'close'] *= 1.1
        second = replay()
        self.assertEqual(first[:301],second[:301])
        self.assertNotEqual(first[301:],second[301:])

    def test_journal_first_write_and_delayed_score(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ',BQA_DB=tmp+'/t.sqlite'):
            db = connect()
            self.addCleanup(db.close)
            plan = dict(p_up=.75,side='LONG')
            report = dict(X=dict(study30=dict(plan=plan)))
            anchor = 100*STEP
            self.assertEqual(record(db,report,anchor,anchor+1)['n'],1)
            plan.update(p_up=.1,side='HOLD')
            self.assertEqual(record(db,report,anchor,anchor+2)['signals'],1)
            with self.assertRaises(ValueError):
                record(db,report,anchor,anchor+STEP)
            bars = [[anchor+i*STEP,100,110,90,105,1,anchor+(i+1)*STEP-1] for i in (1,2,3)]
            save(db,'X','4h',anchor+STEP,anchor+4*STEP,bars)
            def tick(i):
                return record(db,{},anchor+i*STEP,anchor+i*STEP)
            self.assertEqual(tick(3)['done'],0)
            self.assertEqual(tick(4)['brier'],.0625)
            self.assertEqual(tick(5)['done'],1)
