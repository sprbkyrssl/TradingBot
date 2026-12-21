import json
import sqlite3
import unittest
from pathlib import Path
import numpy as np
from fastapi import HTTPException
from app.models import N,forecast,predict,integrated,STEP
from evaluate import evaluate,metrics


class Models(unittest.TestCase):
    def test_flat(self):
        f=forecast([100]*N)
        self.assertIsNone(f['hurst'])
        for models in f['by_hours'].values():
            self.assertEqual(len(models),11)
            for m in models.values():
                self.assertAlmostEqual(m['price_median'],100)
                self.assertAlmostEqual(m['p_up'],.5)

    def test_bounds_and_reproducibility(self):
        x=np.exp(np.random.default_rng(4).normal(0,.01,N).cumsum())
        a=forecast(x)
        self.assertEqual(a,forecast(x))
        json.dumps(a,allow_nan=False)
        self.assertLess(a['garch_alpha']+a['garch_beta'],1)
        for models in a['by_hours'].values():
            for m in models.values():
                self.assertTrue(0<=m['p_up']<=1)
                self.assertTrue(0<m['low80']<=m['price_median']<=m['high80'])

    def test_variance(self):
        self.assertAlmostEqual(integrated((2,.1,.8,3),2),3+2.9)

    def test_invalid(self):
        for p in ([1]*(N-1),[1]*(N-1)+[0],[1]*(N-1)+[float('nan')]):
            with self.assertRaises(ValueError):
                forecast(p)

    def test_nonoverlap(self):
        m=evaluate([1]*(N+13),24)['flat']
        self.assertEqual(m['n'],2)
        self.assertEqual(m['mae'],0)

    def test_scores(self):
        m=metrics([(0,.75,1,True,1,0),(0,.25,0,False,1,0)])
        self.assertAlmostEqual(m['brier'],.0625)
        self.assertAlmostEqual(m['ece'],.25)
        self.assertEqual(m['coverage80'],.5)

    def test_cutoff(self):
        path=Path(__file__).resolve().parents[1]/'samples'/'BTCUSDT.sqlite'
        src=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        src.backup(db)
        src.close()
        t=1797500000000
        a=predict(db,'BTCUSDT',t)
        self.assertEqual(a['anchor_ms'],t//STEP*STEP)
        db.execute('UPDATE candles SET close=1 WHERE end_ms>=?',(t,))
        self.assertEqual(a,predict(db,'BTCUSDT',t))
        with self.assertRaises(HTTPException):
            predict(db,'UNKNOWN',t)
