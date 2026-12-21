import json
import unittest
from fastapi.testclient import TestClient
from app.main import app
from app.backtest import metrics,report
from backtest10 import ROOT,get_signal,uncertainty


class Backtest(unittest.TestCase):
    def test_cash(self):
        m=metrics([50]*4,[])
        for key in ['sharpe','sortino','recovery','win_rate','profit_factor','expected_value']:
            self.assertIsNone(m[key])
        self.assertEqual(m['net'],0)

    def test_peak(self):
        m=metrics([50,55,53,51,52],[5,-2,-2,1])
        self.assertEqual(m['consecutive_losses'],2)
        self.assertEqual(m['max_drawdown'],4)
        self.assertAlmostEqual(m['max_drawdown_fraction'],4/55)
        self.assertEqual(m['profit_factor'],1.5)
        self.assertEqual(m['expected_value'],.5)
        self.assertEqual(m['recovery'],.5)
        self.assertEqual(m['win_rate'],.5)

    def test_no_target(self):
        row=dict(decision='HOLD',votes={'a':.7,'b':.5})
        for method in ('ensemble','equal'):
            self.assertEqual(get_signal(row|dict(actual=1),method),get_signal(row|dict(actual=0),method))

    def test_bootstrap(self):
        self.assertEqual(uncertainty([50]*100)['7'],[0,0])

    def test_ledger(self):
        data=report()
        for g,group in data['groups'].items():
            self.assertEqual(len(group['results']),23)
            for name,m in group['results'].items():
                r=json.loads((ROOT/'data/backtest'/f'{g}-{name}.json').read_text())
                self.assertEqual(len(r['curve']),900)
                self.assertAlmostEqual(r['curve'][-1],m['final'])
                self.assertAlmostEqual(sum(float(x['net']) for x in r['events'] if x['event']=='exit'),m['net'])
                self.assertEqual(sum(m['rejected'].values())+m['trades'],m['signals'])

    def test_routes(self):
        with TestClient(app) as c:
            self.assertFalse(c.get('/backtest/report').raise_for_status().json()['trading'])
            self.assertIn('canvas',c.get('/backtest/chart').raise_for_status().text)
