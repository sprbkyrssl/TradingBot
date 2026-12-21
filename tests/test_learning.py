import unittest
import os
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app
from app.learning import replay,verdict,drift,train,update,connect,NAMES
from app.history import save

STEP=14400000


def sample(i,y=1):
    p=.65 if i%2 else .35
    return dict(ms=i*STEP,as_of_ms=i*STEP,actual=y,known_ms=(i+1)*STEP,
                votes=dict.fromkeys(NAMES,p),p_up=.5,regime='normal',decision='HOLD',reasons=['no_edge'])


class Learning(unittest.TestCase):
    def test_rules(self):
        self.assertIsNone(verdict([(.26,.1)]*39))
        self.assertEqual(verdict([(.26,.1)]*40),'promote')
        self.assertEqual(verdict([(.26,.1)]*20+[(.2,.21)]*20),'reject')
        self.assertEqual(verdict([(.3,.25)]*20,True),'rollback')
        self.assertEqual(verdict([(.23,.25)]*20,True),'retain')

    def test_real_rollback(self):
        rows=[sample(i,i%2 if i<100 else 1-i%2) for i in range(121)]
        state,log=replay(rows,121*STEP,4)
        self.assertIn('rollback',[e['event'] for e in state['events']])
        self.assertEqual(state['active'],'base')
        self.assertEqual(log[100]['active'],'v1')

    def test_no_peeking(self):
        rows=[sample(i,i%2) for i in range(120)]
        a,log=replay(rows,120*STEP,4)
        rows[99]['actual']=1-rows[99]['actual']
        b,changed=replay(rows,120*STEP,4)
        self.assertEqual([r['shadow_p'] for r in log[:100]],[r['shadow_p'] for r in changed[:100]])
        self.assertEqual(a['versions']['v1'],b['versions']['v1'])

    def test_late(self):
        rows=[sample(i,i%2) for i in range(60)]
        rows[-1]['known_ms']=100*STEP
        state,log=replay(rows,60*STEP,4)
        self.assertIsNone(state['shadow'])
        self.assertIsNone(log[-1]['actual'])

    def test_overlap(self):
        rows=[dict(sample(i,i%2),known_ms=(i+6)*STEP) for i in range(120)]
        self.assertEqual(replay(rows,130*STEP,24)[0]['trained_dates'],20)

    def test_drift(self):
        self.assertTrue(drift([(0,.2)]*40+[(1,.2)]*20))
        self.assertFalse(drift([(0,.2)]*59))

    def test_journal(self):
        with patch.dict(os.environ,BQA_DB=':memory:'):
            db=connect()
        self.addCleanup(db.close)
        snap=dict(as_of_ms=STEP,generated_ms=STEP+1,hours={'4':{'BTCUSDT':sample(1)}})
        update(db,STEP+1,snap)
        update(db,STEP+2,snap)
        self.assertEqual(db.execute('select outcome from shadow_log').fetchall(),[(None,)])
        save(db,'BTCUSDT','4h',0,2*STEP,[[0,1,2,1,1,4,STEP-1],[STEP,1,2,1,2,4,2*STEP-1]])
        update(db,2*STEP)
        self.assertEqual(db.execute('select outcome from shadow_log').fetchall(),[(1,)])

    def test_report(self):
        with TestClient(app) as c:
            data=c.get('/learning/report').raise_for_status().json()
            self.assertFalse(data['trading'])
            self.assertEqual(len(data['hours']),4)
