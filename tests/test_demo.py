import os
import tempfile
import unittest
from unittest.mock import patch,MagicMock
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import app
from app import testnet as demo

draft=dict(symbol='ETHUSDT',side='BUY',price='1500',quantity='0.02')
info=dict(symbols=[dict(symbol='ETHUSDT',quoteAsset='USDT',status='TRADING',contractType='PERPETUAL',orderTypes=['LIMIT'],
 filters=[dict(filterType='LOT_SIZE',minQty='.001',maxQty='100',stepSize='.001'),
          dict(filterType='PRICE_FILTER',minPrice='1',maxPrice='99999',tickSize='.01'),
          dict(filterType='MIN_NOTIONAL',notional='20'),
          dict(filterType='PERCENT_PRICE',multiplierDown='.95',multiplierUp='1.05')])])
account=dict(assets=[dict(asset='USDT',walletBalance='100',availableBalance='75')],positions=[],totalOpenOrderInitialMargin='0')


class Demo(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ,BQA_DB=tmp.name+'/test.sqlite'))
        self.client=self.enterContext(TestClient(app))
        self.client.headers.update({'X-BQA-Demo':'testnet'})
        self.mark=dict(symbol='ETHUSDT',markPrice='1500',time=int(demo.time.time()*1000))
        self.enterContext(patch.object(demo,'public',side_effect=lambda route,**kw:info if route=='exchangeInfo' else self.mark))
        self.enterContext(patch.object(demo.demo_keys,'read',return_value=['test','secret']))

    def test_off(self):
        self.assertFalse(self.client.get('/testnet/status').json()['enabled'])
        self.assertEqual(self.client.get('/testnet/account').status_code,409)
        self.assertEqual(self.client.post('/testnet/check',json=draft).status_code,409)

    def test_origin(self):
        self.assertEqual(self.client.post('/testnet/mode/enable',headers={'Origin':'https://example.org'}).status_code,403)
        self.assertEqual(self.client.get('/testnet/status',headers={'X-BQA-Demo':'live'}).status_code,403)

    def test_limits(self):
        self.assertEqual(self.client.post('/testnet/preview',json=draft).status_code,200)
        for edit in [dict(quantity='.0007'),dict(quantity='.01'),dict(price='1500.001'),dict(price='1200'),
                     dict(capital='51'),dict(quantity='.04'),dict(symbol='FAKEUSDT'),dict(side='LONG'),
                     dict(url='https://example.org'),dict(price='NaN'),dict(quantity='-1')]:
            self.assertEqual(self.client.post('/testnet/preview',json=draft|edit).status_code,422,edit)

    def test_stale(self):
        self.mark['time']=0
        self.assertEqual(self.client.post('/testnet/preview',json=draft).status_code,502)

    def test_account(self):
        p=dict(symbol='BTCUSDT',positionSide='BOTH',positionAmt='-.01',notional='-400',unrealizedProfit='3')
        with patch.object(demo,'signed',return_value=account|dict(positions=[p])):
            demo.control('enable')
            self.assertEqual(demo.account()['positions'][0]['amount'],'-0.01')
            self.assertEqual(self.client.post('/testnet/check',json=draft).status_code,409)

    def test_no_balance(self):
        with patch.object(demo,'signed',return_value=account|dict(assets=[dict(asset='USDT',walletBalance='10',availableBalance='1')])):
            demo.control('enable')
            self.assertEqual(self.client.post('/testnet/check',json=draft).status_code,422)

    def test_duplicate(self):
        with patch.object(demo,'signed',side_effect=[account,{'dualSidePosition':True},{},account,{'dualSidePosition':True}]) as call:
            demo.control('enable')
            self.assertTrue(self.client.post('/testnet/check',json=draft).json()['verified'])
            self.assertEqual(call.call_args.args[0],'/fapi/v1/order/test')
            self.assertEqual(call.call_args.args[2]['positionSide'],'LONG')
            self.assertEqual(self.client.post('/testnet/check',json=draft).status_code,409)
            demo.control('stop')
            self.assertEqual(self.client.get('/testnet/account').status_code,409)

    def test_target(self):
        conn=MagicMock()
        conn.getresponse.return_value.status=200
        conn.getresponse.return_value.read.return_value=b'{}'
        with patch.object(demo,'clock',return_value=123),patch.object(demo.http.client,'HTTPSConnection',return_value=conn) as http:
            demo.signed(demo.CHECK,['fake','private'],draft)
            self.assertEqual(http.call_args.args[0],'demo-fapi.binance.com')
            self.assertEqual(conn.request.call_args.args,('POST','/fapi/v1/order/test'))
            self.assertIn('signature=',conn.request.call_args.kwargs['body'])
            with self.assertRaises(HTTPException):
                demo.signed('/fapi/v1/order',['fake','private'])
            self.assertEqual(conn.request.call_count,1)

    def test_secret_error(self):
        with patch.object(demo.demo_keys,'read',side_effect=RuntimeError('masked-key')):
            demo.control('enable')
            response=self.client.get('/testnet/account')
            self.assertNotIn('masked-key',response.text)
            self.assertEqual(response.status_code,409)

    def test_snapshot(self):
        demo.control('enable')
        asset = dict(account['assets'][0], marginBalance='98', unrealizedProfit='-2')
        with patch.object(demo, 'signed', return_value=dict(account, assets=[asset])) as call:
            result = self.client.get('/testnet/account')
        call.assert_called_once_with(demo.ACCOUNT, ['test', 'secret'])
        self.assertEqual(result.headers['cache-control'], 'no-store')
        data = result.json()
        self.assertEqual(data['balance'], '100')
        self.assertEqual(data['available'], '75')
        self.assertEqual(data['margin_balance'], '98')
        self.assertEqual(data['unrealized_pnl'], '-2')
        self.assertGreater(data['synced_ms'], 0)

    def test_incomplete_snapshot(self):
        demo.control('enable')
        for payload in [dict(account, positions={}), dict(account, assets=[]),
                        dict(account, assets=[dict(account['assets'][0], marginBalance='NaN')])]:
            with patch.object(demo, 'signed', return_value=payload):
                self.assertEqual(self.client.get('/testnet/account').status_code, 502)

    def test_stop_during_snapshot(self):
        def stop_during_request(route, pair):
            demo.control('stop')
            return account
        demo.control('enable')
        with patch.object(demo, 'signed', side_effect=stop_during_request):
            self.assertEqual(self.client.get('/testnet/account').status_code, 409)

    def test_demo_account_errors(self):
        demo.control('enable')
        conn = MagicMock()
        with patch.object(demo, 'clock', return_value=123), patch.object(
                demo.http.client, 'HTTPSConnection', return_value=conn) as http:
            for remote, local in [(401, 403), (403, 403), (418, 429), (429, 429), (500, 502)]:
                conn.getresponse.return_value.status = remote
                result = self.client.get('/testnet/account')
                self.assertEqual(result.status_code, local)
                self.assertNotIn('signature', result.text)
                self.assertEqual(http.call_args.args[0], 'demo-fapi.binance.com')
                method, path = conn.request.call_args.args
                self.assertEqual(method, 'GET')
                self.assertEqual(path.split('?')[0], '/fapi/v3/account')
