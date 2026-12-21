import unittest
import importlib.util
import json
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app


class MLReport(unittest.TestCase):
    def test_api(self):
        with TestClient(app) as c:
            report=c.get('/ml/report').raise_for_status().json()
            self.assertEqual(len(report['hours']),4)
            for h,run in report['hours'].items():
                self.assertEqual(len(run['final']['models']),9)
                selected=min((name for name in run['final']['models'] if name not in ('flat','arima')),
                             key=lambda name:sum(f['models'][name]['brier'] for f in run['validation']))
                self.assertEqual(run['candidate'],selected)
                self.assertEqual(run['final']['models']['flat']['brier'],.25)


@unittest.skipUnless(all(importlib.util.find_spec(name) for name in
    ('pandas','sklearn','joblib')), 'optional ML dependencies')
class ML(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import train_ml
        cls.m=train_ml
        cls.frames=train_ml.load()

    def test_split(self):
        for h in self.m.HORIZONS:
            k=h//4
            for f in self.m.FOLDS:
                a,b,c=self.m.splits(k,f)
                self.assertLess(a[-1]+k,b[0])
                self.assertLess(b[-1]+k,c[0])
                self.assertLess(c[-1]+k,f[2])
                self.assertTrue((self.m.np.diff(c)==k).all())

    def test_features_causal(self):
        f=self.frames[1].copy()
        original=self.m.features(f)
        f.loc[3000:,'close']*=10
        self.m.pd.testing.assert_frame_equal(original.iloc[:3000],self.m.features(f).iloc[:3000])

    def test_alignment(self):
        self.assertEqual(len(self.frames),3)
        self.assertEqual(len(self.frames[0]),6576)

    def test_scores(self):
        n=self.m.np
        r=self.m.scores(n.array([True,False]),n.array([.8,.2]))
        self.assertAlmostEqual(r['brier'],.04)
        self.assertAlmostEqual(r['ece'],.2)

    @unittest.skipUnless(all(importlib.util.find_spec(k) for k in
        ('xgboost','lightgbm','catboost')), 'optional boosting packages')
    def test_algorithms(self):
        self.assertEqual(len(self.m.models()),7)
