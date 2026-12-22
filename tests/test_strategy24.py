import json
import unittest
from unittest.mock import patch
from app.strategy24 import choose, outcome, study, STEP
from app.strategy22 import series
from evaluate8 import ROOT, START, frame


class SelectionTests(unittest.TestCase):
    def test_costs_and_direction(self):
        self.assertEqual(outcome('LONG',100,99,0)['loss'],'direction')
        self.assertEqual(outcome('LONG',100,100.1,0)['loss'],'costs')
        self.assertEqual(outcome('LONG',100,101,1)['loss'],'funding')
        self.assertGreater(outcome('SHORT',100,99,1)['net'],.018)

    def test_gate_and_window(self):
        good = {'EMA':outcome('LONG',100,102,0)}
        bad = {'EMA':outcome('LONG',100,50,0)}
        side = {'EMA':'LONG'}
        self.assertEqual(choose([good]*19,side)['side'],'HOLD')
        self.assertEqual(choose([good]*20+[bad],side)['side'],'HOLD')
        self.assertEqual(choose([good]*20,{'EMA':'SHORT'})['side'],'HOLD')
        self.assertEqual(choose([good]*20+[{}]*100,side)['side'],'HOLD')
        self.assertAlmostEqual(choose([good]*20,side)['score'],21/22)

    def test_no_future_outcomes(self):
        bars,rates = json.loads((ROOT/'raw8/DOTUSDT.json').read_text())
        df = frame('DOTUSDT',bars,rates)
        def replay():
            plans=[]
            def watch(history,signals):
                plans.append(choose(history,signals))
                return plans[-1]
            with patch('app.strategy24.choose',watch):
                result = study(df,series(df),rates,START)
            self.assertEqual(len(plans),401)
            self.assertEqual(result['total']['EMA']['n'],300)
            for m,v in result['total'].items():
                self.assertAlmostEqual(v['net'],sum(p[m]['net'] for p in result['periods']))
            return plans
        first = replay()
        df.loc[2700:,'close'] *= 1.2
        for rate in rates:
            if rate['fundingTime']>START+2700*STEP:
                rate['fundingRate']='0.1'
        second = replay()
        self.assertEqual(first[:301],second[:301])
        self.assertNotEqual(first[301:],second[301:])
