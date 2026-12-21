import json
import os
import unittest
from unittest.mock import patch

from app.adaptive import Trust, breakdown
from app.learning import replay, update, connect
from app.history import save
from tests.test_learning import STEP, sample


class Adaptive(unittest.TestCase):
    def test_weight_window_and_version(self):
        t=Trust()
        row=dict(active='v1',p_up=.5,active_p=.8,actual=1)
        for _ in range(19):
            t.settle([row]*6)
        self.assertEqual(t.predict(row)['p'],.5)
        t.settle([row])
        self.assertEqual(t.predict(row)['p'],.8)
        self.assertEqual(t.state('v2')['weight'],0)
        for _ in range(61):
            t.settle([dict(row,actual=0)])
        self.assertEqual(t.state('v1'),dict(version='v1',weight=0,dates=60))

    def test_delayed_labels_and_no_future(self):
        rows=[sample(i,i%2) for i in range(150)]
        _,original=replay(rows,150*STEP,4)
        self.assertGreater(original[128]['adaptive19']['weight'],0)
        rows[128]['actual']=1-rows[128]['actual']
        _,changed=replay(rows,150*STEP,4)
        self.assertEqual([r['adaptive19'] for r in original[:129]],
                         [r['adaptive19'] for r in changed[:129]])
        rows[119]['known_ms']=200*STEP
        _,late=replay(rows,150*STEP,4)
        self.assertEqual(late[120]['adaptive19']['dates'],19)
        self.assertEqual(late[120]['adaptive19']['weight'],0)

    def test_bias_and_pending(self):
        r=dict(sample(1),symbol='BTCUSDT',adaptive_p=.75,active_p=.8)
        d=breakdown([r,dict(r,actual=None)])
        self.assertEqual((d['pending'],d['n'],d['adjusted']),(1,1,1))
        self.assertEqual(d['symbols']['BTCUSDT']['bias'],-.25)
        self.assertEqual(d['adaptive'],.0625)
        self.assertEqual(d['worst'][0]['decision'],'HOLD')
        self.assertIsNone(d['regimes']['volatile']['adaptive'])

    def setUp(self):
        with patch.dict(os.environ,BQA_DB=':memory:'):
            self.db=connect()
        self.addCleanup(self.db.close)

    def snap(self,i):
        return dict(as_of_ms=i*STEP,generated_ms=i*STEP+1,hours={'4':{'BTCUSDT':sample(i)}})

    def live(self):
        return json.loads(self.db.execute('SELECT state FROM shadow_state WHERE h=4').fetchone()[0])['live19']

    def test_first_write_and_settlement(self):
        snap=self.snap(1)
        update(self.db,STEP+1,snap)
        self.assertEqual(self.live()['pending'],1)
        snap['hours']['4']['BTCUSDT']['p_up']=.9
        update(self.db,STEP+2,snap)
        self.assertEqual(self.live()['latest'][0]['adaptive_p'],.5)
        save(self.db,'BTCUSDT','4h',0,2*STEP,[[0,1,2,1,1,4,STEP-1],[STEP,1,2,1,2,4,2*STEP-1]])
        update(self.db,2*STEP+1,self.snap(2))
        update(self.db,2*STEP+2)
        self.assertEqual(self.live()['n'],1)
        self.assertEqual(self.live()['pending'],1)
        self.assertEqual(self.live()['adaptive'],.25)
        self.assertEqual(self.live()['latest'][0]['ms'],2*STEP)

    def test_old_journal_never_backfilled(self):
        update(self.db,2*STEP,self.snap(1))
        self.assertFalse(self.live()['latest'])
        update(self.db,2*STEP+1,self.snap(2))
        self.db.execute('DROP TABLE issued19')
        update(self.db,2*STEP+2,self.snap(2))
        self.assertEqual(self.live()['pending'],0)
        self.assertFalse(self.live()['latest'])
