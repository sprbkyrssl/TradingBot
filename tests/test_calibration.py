import os
import unittest
from unittest.mock import patch
from importlib.util import find_spec
from app.calibration import Calibration, paired
from app.history import connect
from app.learning import update
from tests.test_learning import sample, STEP


def row(t=100, p=.6, regime='normal', decision='LONG'):
    return dict(as_of_ms=t, p_up=p, actual=0, decision=decision, regime=regime)


class CalibrationTests(unittest.TestCase):
    def test_time_and_regime(self):
        c=Calibration()
        c.settle(101,[row(),row()])
        self.assertEqual(c.score(row(101))['dates'],1)
        self.assertEqual(c.score(row(101,regime='volatile'))['dates'],0)
        with self.assertRaises(ValueError):
            c.score(row(100))
        with self.assertRaises(ValueError):
            c.settle(101,[row()])

    def test_shrink_and_bounds(self):
        c=Calibration()
        for t in range(130):
            c.settle(t+1,[row(t)])
        r=c.score(row(130))
        self.assertEqual(r['dates'],120)
        self.assertEqual(r['p_up'],.5)
        self.assertEqual(r['decision'],'HOLD')
        self.assertEqual(c.score(row(130,.1,decision='SHORT'))['decision'],'HOLD')

    def test_never_promote(self):
        c=Calibration()
        for t in range(20):
            c.settle(t+1,[dict(row(t),actual=1)])
        self.assertEqual(c.score(row(20))['factor'],1.)
        self.assertEqual(c.score(row(20,decision='HOLD'))['decision'],'HOLD')

    def test_matched_only(self):
        result=paired([row(),dict(row(),shadow18={'p_up':.5}),
                       dict(row(),shadow18={'p_up':.1},actual=None)])
        self.assertEqual(result,dict(n=1,dates=1,pending=1,baseline=.36,candidate=.25))

    @unittest.skipUnless(all(find_spec(k) for k in ('pandas','sklearn','joblib')),'ML deps')
    def test_scan_persists_prices_and_scores_prior_forecast(self):
        from scan8 import persist, ROOT
        from collect8 import END
        with patch.dict(os.environ,BQA_DB=':memory:'):
            db=connect()
        self.addCleanup(db.close)
        def snapshot(t):
            item=dict(sample(t//STEP),shadow18={'p_up':.5})
            return dict(as_of_ms=t,generated_ms=t+1,hours={'4':{'LINKUSDT':item}})
        update(db,END-STEP+1,snapshot(END-STEP))
        for _ in range(2):
            current=snapshot(END)
            persist(db,current,ROOT/'raw8',END+1)
            quality=current['comparison18']['4']
            self.assertEqual(quality['n'],1)
            self.assertEqual(quality['pending'],1)
            self.assertEqual(quality['candidate'],.25)
            self.assertEqual(db.execute('SELECT count(*) FROM candles').fetchone()[0],3000)
        with self.assertRaises(ValueError):
            persist(db,current,ROOT/'raw8',END+STEP)
