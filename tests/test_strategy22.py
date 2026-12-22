import unittest
from importlib.util import find_spec
from app.strategy22 import classify, series, METHODS


class StrategyTests(unittest.TestCase):
    def test_symmetric(self):
        for gap,hist,rsi in [(2,1,60),(0,1,35),(0,-1,35),(0,0,50)]:
            a=classify(gap,hist,rsi,1)[1]
            b=classify(-gap,-hist,100-rsi,1)[1]
            for name in METHODS:
                self.assertEqual(b[name],{'LONG':'SHORT','SHORT':'LONG','HOLD':'HOLD'}[a[name]])
        self.assertEqual(classify(2,1,60,1)[1]['trend'],'LONG')
        self.assertEqual(classify(0,1,35,1)[1]['reversal'],'LONG')
        self.assertEqual(set(classify(2,1,60,0)[1].values()),{'HOLD'})

    @unittest.skipUnless(find_spec('pandas'),'pandas')
    def test_alignment_and_causality(self):
        import pandas as pd
        f=pd.DataFrame(dict(close=range(1,101),high=range(2,102),low=range(100)))
        rows=series(f)
        self.assertEqual(len(rows),100)
        for n in (50,67,99):
            self.assertEqual(series(f.iloc[:n])[-1],rows[n-1])

    @unittest.skipUnless(find_spec('pandas') and find_spec('sklearn'),'ML deps')
    def test_fees_and_funding(self):
        from compare22 import simulate, START, STEP
        import pandas as pd
        bars=pd.DataFrame(dict(open=[100]*4,close=[100]*4))
        signals=[dict(signals={'trend':'LONG'},regime='up',atr=1,macd_hist=1)]
        market=(bars,signals,[START+STEP,START+2*STEP,START+4*STEP],[100,.1,100])
        r=simulate({'X':market},'trend',0,4)
        self.assertAlmostEqual(r['net'],-.06)
        self.assertAlmostEqual(r['end_balance'],49.94)
