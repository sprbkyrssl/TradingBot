import json
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app
from app.ensemble import Pool
from importlib.util import find_spec


class Ensemble(unittest.TestCase):
    def setUp(self):
        self.pool=Pool()
        for t in range(20):
            self.pool.observe(t,'normal',[[.8,.7,.3,.2]],[1])

    def test_future(self):
        self.assertEqual(self.pool.decide(18,'normal',[.8]*4)['decision'],'HOLD')
        self.assertEqual(self.pool.decide(19,'normal',[.8]*4)['decision'],'LONG')
        before=self.pool.decide(19,'normal',[.8]*4)
        self.pool.observe(20,'normal',[[.8]*4],[0])
        self.assertEqual(before,self.pool.decide(19,'normal',[.8]*4))

    def test_regime(self):
        self.assertEqual(self.pool.decide(30,'volatile',[.8]*4)['dates'],0)

    def test_weights(self):
        r=self.pool.decide(30,'normal',[.2,.21,.9,.9])
        self.assertEqual(r['decision'],'SHORT')
        self.assertEqual(r['weights']['forest'],0)
        self.assertAlmostEqual(sum(r['weights'].values()),1)

    def test_disagreement(self):
        r=self.pool.decide(25,'normal',[.95,.6,.1,.2])
        self.assertIn('disagreement',r['reasons'])
        self.assertEqual(r['decision'],'HOLD')

    def test_invalid(self):
        with self.assertRaises(ValueError):
            self.pool.decide(25,'normal',[float('nan')]*4)
        with self.assertRaises(ValueError):
            self.pool.observe(19,'normal',[[.8]*4],[1])

    def test_api(self):
        with TestClient(app) as c:
            r=c.get('/ensemble/report').raise_for_status().json()
            self.assertFalse(r['trading'])
            for h,d in r['hours'].items():
                self.assertEqual(d['n'],sum(d['counts'].values()))

    @unittest.skipUnless(all(find_spec(k) for k in ('pandas','sklearn','joblib')),'ML deps')
    def test_shortlist_replay(self):
        from scan8 import current
        from evaluate8 import NEW,ROOT
        r=json.loads((ROOT/'app'/'ensemble_report.json').read_text())
        a=current(NEW+['ABSENT'],r['as_of_ms'],ROOT/'raw8')
        self.assertEqual(a['missing'],{'ABSENT':'incomplete_history'})
        for h,d in r['hours'].items():
            for s in NEW:
                self.assertEqual(a['hours'][h][s]['decision'],d['latest'][s]['decision'])
                self.assertAlmostEqual(a['hours'][h][s]['p_up'],d['latest'][s]['p_up'])

    @unittest.skipUnless(all(find_spec(k) for k in ('pandas','sklearn','joblib')),'ML deps')
    def test_research_selection(self):
        from scan8 import additional
        scan={'excluded':[dict(symbol='BADUSDT',reason='wide_spread')]+[
            dict(symbol=s,reason='below_cutoff') for s in
            ('BTCUSDT','../BTCUSDT','AUSDT','AUSDT','BUSDT','CUSDT','DUSDT')]}
        self.assertEqual(additional(scan,['BTCUSDT']),['AUSDT','BUSDT','CUSDT'])
        self.assertEqual(len(additional(scan,[str(i) for i in range(8)])),1)

    def test_observation_only(self):
        from app.paper import Paper, STEP
        account=Paper()
        account.control('start',STEP)
        report=dict(as_of_ms=STEP,generated_ms=STEP,trading=False,hours={},
                    research21={'hours':{'4':{'ETHUSDT':{'decision':'LONG'}}}})
        account.admit(report,{}, {},STEP)
        self.assertFalse(account.positions)
        self.assertEqual(account.events[-1]['candidates'],0)

    @unittest.skipUnless(all(find_spec(k) for k in ('pandas','sklearn','joblib')),'ML deps')
    def test_primary_survives_research_error(self):
        import scan8
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from contextlib import ExitStack
        import os
        with ExitStack() as stack:
            folder=Path(stack.enter_context(TemporaryDirectory()))
            stack.enter_context(patch.dict(os.environ,BQA_DB=str(folder/'test.sqlite')))
            scan=dict(stale=False,as_of_ms=scan8.STEP,ranked=[dict(symbol='BTCUSDT')])
            stack.enter_context(patch.object(scan8,'latest',return_value=scan))
            stack.enter_context(patch.object(scan8,'collect'))
            stack.enter_context(patch.object(scan8,'current',return_value={'hours':{'4':{}}}))
            stack.enter_context(patch.object(scan8,'persist'))
            target=folder/'ensemble_current.json'
            def fail(*args):
                self.assertEqual(json.loads(target.read_text())['hours'],{'4':{}})
                raise TimeoutError()
            stack.enter_context(patch.object(scan8,'research',side_effect=fail))
            scan8.main()
            result=json.loads(target.read_text())
            self.assertTrue(result['research21']['error'])
            self.assertEqual(result['hours'],{'4':{}})
