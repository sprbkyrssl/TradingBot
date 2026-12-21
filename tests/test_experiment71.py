import json
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app

from importlib.util import find_spec

optional=not all(find_spec(k) for k in ('pandas','sklearn','joblib'))


class Report71(unittest.TestCase):
    def test_selection(self):
        with TestClient(app) as client:
            report=client.get('/ml/experiment71').raise_for_status().json()
        self.assertFalse(set(report['development'])&set(report['holdout']))
        for h,d in report['hours'].items():
            self.assertEqual(len(d['validation']),8)
            self.assertEqual(str(tuple(d['chosen'])),min(d['validation'],key=lambda c:sum(d['validation'][c])))
            self.assertEqual(d['final']['n'],2*((900-1)//(int(h)//4)))


@unittest.skipIf(optional,'ML dependencies')
class Research71(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import experiment71
        cls.e=experiment71
        cls.bars,cls.rates=json.loads((experiment71.ROOT/'raw71'/'BTCUSDT.json').read_text())

    def test_funding_lag(self):
        e=self.e
        before=e.frame('BTCUSDT',self.bars,self.rates)
        rates=[dict(r,fundingRate='1') if r['fundingTime']>=e.START+900*e.STEP else r for r in self.rates]
        after=e.frame('BTCUSDT',self.bars,rates)
        e.pd.testing.assert_frame_equal(e.enriched(before).iloc[:901],e.enriched(after).iloc[:901])
        self.assertNotEqual(before.funding.iloc[-1],after.funding.iloc[-1])

    def test_gap(self):
        with self.assertRaises(ValueError):
            self.e.frame('BTCUSDT',self.bars[1:],self.rates)
        with self.assertRaises(ValueError):
            self.e.frame('BTCUSDT',self.bars,self.rates[20:])

    def test_abstention(self):
        n=self.e.np
        s=self.e.summary(n.array([0,1]),n.array([.46,.51]))
        self.assertEqual(s['coverage'],0)
        self.assertIsNone(s['selective'])
        self.assertEqual(self.e.summary(n.array([0,1]),n.array([.45,.55]))['retained'],2)

    def test_time(self):
        for f in self.e.FOLDS:
            for h in self.e.HORIZONS:
                k=h//4
                a,b,c=self.e.split(f,k)
                self.assertLess(a[-1]+k,b[0])
                self.assertLess(b[-1]+k,c[0])
                self.assertLess(c[-1]+k,f[-1])
