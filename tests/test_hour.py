import tempfile
import unittest
from unittest.mock import patch
from decimal import Decimal as D
from fastapi.testclient import TestClient
from app.main import app
from app import hour


class HourTest(unittest.TestCase):
    def test_cycles(self):
        for minutes in (5,15):
            events=[]
            clock=[0]
            def wait(n):
                clock[0]+=n
            def quote(*args):
                return D(100),D(99 if len(events)%2 else 101),D(100),D(101)
            balance,n=hour.run(None,'BTCUSDT',minutes,lambda:clock[0],wait,quote,events.append)
            self.assertEqual((clock[0],n,events[-1]['side']),(3600,60//minutes,'END'))
            self.assertEqual([e['side'] for e in events[:2]],['LONG','SHORT'])
            self.assertLess(balance,50)
            self.assertTrue(all(D(e['net'])<0 for e in events[1:]))

    def test_api(self):
        client=TestClient(app)
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ',BQA_DB=tmp+'/test.sqlite'), patch.object(hour.httpx,'Client'), patch.object(hour,'run') as run:
            run.side_effect=lambda *a,**kw:kw['notify'](dict(side='END'))
            self.assertEqual(client.get('/hour').status_code,200)
            url='/hour/control?action=start'
            self.assertEqual(client.post(url).status_code,400)
            self.assertEqual(client.post(url,headers={'X-Hour':'virtual'}).status_code,200)
            hour.worker.join(5)
            s=client.get('/hour/status').json()
            self.assertEqual(s['status'],'done')
            self.assertEqual(s['events'],[dict(side='END')])
