import tempfile
import unittest
from unittest.mock import patch, MagicMock
from decimal import Decimal as D
from fastapi.testclient import TestClient
from app.main import app
from app import hour


class PulseTest(unittest.TestCase):
    def test_both_sides(self):
        for side in (1,-1):
            bot=hour.Pulse()
            for i in range(11):
                price=D(100)+side*D('.02')*i
                entry=bot.tick(i*1000,price,price)
            self.assertEqual(entry['side'],'LONG' if side==1 else 'SHORT')
            self.assertIsNone(bot.tick(11000,price,price))
            price+=side*D('.4')
            exit=bot.tick(14000,price,price)
            self.assertEqual(exit['seconds'],4)
            self.assertGreater(D(exit['net']),0)
            self.assertLess(D(exit['net']),D('.1'))
            self.assertEqual(bot.side,0)

    def test_flat(self):
        bot=hour.Pulse()
        for i in range(1801):
            self.assertIsNone(bot.tick(i*1000,D(100),D(100),i==1800))
        self.assertEqual(bot.balance,50)

    def test_stream(self):
        import json
        t=[-1]
        def receive(timeout):
            t[0]+=1
            p=str(100+min(t[0],10)*.02)
            return json.dumps(dict(s='BTCUSDT',T=t[0]*1000,b=p,a=p,u=t[0]))
        source=MagicMock()
        source.return_value.__enter__.return_value.recv.side_effect=receive
        state=dict(symbol='BTCUSDT',events=[],start=1)
        hour.stop.clear()
        with patch.object(hour,'save'):
            self.assertEqual(hour.run(state,source,lambda:max(0,t[0]),lambda:t[0]),'done')
        self.assertEqual(state['events'][-1]['reason'],'Конец теста')
        self.assertEqual(t[0],1800)
        self.assertLess(D(state['events'][-1]['net']),0)

    def test_api(self):
        client=TestClient(app)
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ',BQA_DB=tmp+'/test.sqlite'), patch.object(hour,'run',return_value='done'):
            self.assertEqual(client.get('/hour').status_code,200)
            url='/hour/control?action=start'
            self.assertEqual(client.post(url).status_code,400)
            self.assertEqual(client.post(url,headers={'X-Hour':'virtual'}).status_code,200)
            hour.worker.join(5)
            self.assertEqual(client.get('/hour/status').json()['status'],'done')

    def test_protection(self):
        for reason,target in [('Стоп','99.9'),('Откат','100.25')]:
            bot=hour.Pulse()
            for i in range(11):
                price=D(100)+D('.02')*i
                bot.tick(i*1000,price,price)
            if reason=='Откат':
                self.assertIsNone(bot.tick(11000,D('100.4'),D('100.4')))
            self.assertEqual(bot.tick(12000,D(target),D(target))['reason'],reason)

    def test_disconnect(self):
        source=MagicMock()
        source.return_value.__enter__.return_value.recv.side_effect=TimeoutError
        hour.stop.clear()
        state=dict(start=1,symbol='BTCUSDT',events=[])
        with self.assertRaises(TimeoutError):
            hour.run(state,source)
        self.assertFalse(state['events'])
