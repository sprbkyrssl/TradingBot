import os
import tempfile
import time
import unittest
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import execution as ex, testnet as demo
from app.main import app


class Execution(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(os.environ, BQA_DB=folder.name+'/test.sqlite'))
        self.engine = ex.Engine()
        self.enterContext(patch.object(ex, 'engine', self.engine))
        self.paper = SimpleNamespace(mode='running', analysis_status='ready', auto=True, halt=None, positions={}, problem='')
        self.enterContext(patch.object(ex.paper, 'load', return_value=(0,self.paper)))
        self.enterContext(patch.object(demo,'credentials',return_value=('fake','secret')))
        self.mode = self.enterContext(patch.object(demo,'signed',return_value={'dualSidePosition':False}))
        self.snapshot = dict(positions=[],margin_balance='100',margin_orders='0',available='100')
        self.enterContext(patch.object(demo,'account_data',return_value=self.snapshot))
        self.enterContext(patch.object(demo,'public',side_effect=self.public))
        self.transport = patch.object(demo,'_send',side_effect=self.send)
        self.transport.start()
        self.addCleanup(self.transport.stop)
        self.posts = []
        self.protection = []
        self.leverage = 2
        self.fault = None
        demo.control('enable')

    def public(self, route, **kw):
        if route == 'premiumIndex':
            return dict(symbol='ETHUSDT',markPrice='10',time=int(time.time()*1000))
        return dict(symbols=[dict(symbol='ETHUSDT',quoteAsset='USDT',contractType='PERPETUAL',
            status='TRADING',timeInForce=['FOK'],orderTypes=['LIMIT','MARKET','STOP_MARKET','TAKE_PROFIT_MARKET'],filters=[
            dict(filterType='PRICE_FILTER',tickSize='.01',minPrice='.01',maxPrice='10000'),
            dict(filterType='MIN_NOTIONAL',notional='5'),
            *[dict(filterType=t,minQty='.01',maxQty='500',stepSize='.01')
              for t in ['LOT_SIZE','MARKET_LOT_SIZE']]])])

    def send(self, method, path, pair, data, *, expect_list):
        if method == 'GET':
            if path == ex.CONFIG:
                return [dict(symbol=data['symbol'],leverage=self.leverage)]
            if path == ex.OPEN:
                return [dict(clientAlgoId=k) for k in self.protection]
            self.assertEqual(data['origClientOrderId'], self.entry['clientOrderId'])
            return self.entry
        if method == 'DELETE':
            self.protection.remove(data['clientAlgoId'])
            return {'code':200}
        self.posts.append(data)
        if path == ex.ALGO:
            if self.fault == 'protection':
                raise TimeoutError()
            self.protection.append(data['clientAlgoId'])
            return dict(clientAlgoId=data['clientAlgoId'],algoStatus='NEW')
        if data['type']=='MARKET':
            self.snapshot['positions']=[]
            return dict(status='FILLED')
        self.entry = dict(clientOrderId=data['newClientOrderId'],status='FILLED',executedQty=data['quantity'])
        if self.fault == 'expired':
            return dict(self.entry,status='EXPIRED',executedQty='0')
        self.snapshot['positions']=[dict(symbol=data['symbol'],amount=D(data['quantity'])*(1 if data['side']=='BUY' else -1))]
        if self.fault == 'timeout':
            raise TimeoutError()
        return self.entry

    def signal(self, direction=1, age=0):
        self.paper.positions['ETHUSDT']=dict(d=direction,q=D(9),hours=4,
            expires=ex.paper.now_ms()+14400000-age,stop=D(10)-direction*D('.1'),target=D(10)+direction*D('.2'))

    def test_roundtrip(self):
        self.engine.start()
        self.signal()
        self.engine.cycle()
        self.engine.cycle()
        self.assertEqual([x['type'] for x in self.posts],['LIMIT','STOP_MARKET','TAKE_PROFIT_MARKET'])
        entry=self.posts[0]
        self.assertEqual(entry['timeInForce'],'FOK')
        self.assertLessEqual(D(entry['quantity'])*D(entry['price']),25)
        self.assertNotIn('identity',demo.status()['automation']['trades'][0])
        self.paper.positions.clear()
        self.engine.cycle()
        self.assertEqual(self.posts[-1]['type'],'MARKET')
        self.assertTrue(all(x['side']=='SELL' and x['reduceOnly']=='true' for x in self.posts[1:]))
        self.engine.cycle()
        self.assertFalse(self.protection or ex.records())

    def test_restart_and_close_short(self):
        self.engine.start()
        self.signal(-1)
        self.engine.cycle()
        self.assertEqual(self.posts[0]['side'],'SELL')
        with self.assertRaises(HTTPException):
            demo.control('stop')
        recovered=ex.Engine()
        self.assertFalse(recovered.running)
        recovered.start(flatten=True)
        for _ in range(3):
            recovered.cycle()
        self.assertFalse(recovered.running)
        self.assertEqual(self.posts[-1]['side'],'BUY')

    def test_unknown_entry_no_retry(self):
        self.engine.start()
        self.signal()
        self.fault='timeout'
        with self.assertRaises(TimeoutError):
            self.engine.cycle()
        self.engine.cycle()
        self.engine.cycle()
        self.engine.cycle()
        self.assertEqual([x['type'] for x in self.posts],['LIMIT','MARKET'])

    def test_missing_protection(self):
        self.engine.start()
        self.signal()
        self.engine.cycle()
        self.protection.pop()
        self.engine.cycle()
        self.assertEqual(self.posts[-1]['type'],'MARKET')

    def test_failed_protection(self):
        self.engine.start()
        self.signal()
        self.fault='protection'
        with self.assertRaises(TimeoutError):
            self.engine.cycle()
        self.assertEqual(self.posts[-1]['reduceOnly'],'true')

    def test_expired_once(self):
        self.engine.start()
        self.signal()
        self.fault='expired'
        self.engine.cycle()
        self.engine.cycle()
        self.assertEqual(len(self.posts),1)

    def test_paused_and_old(self):
        self.engine.start()
        self.signal(age=60000)
        self.engine.cycle()
        self.paper.mode='paused'
        self.signal()
        self.engine.cycle()
        self.assertFalse(self.posts)

    def test_leverage(self):
        self.engine.start()
        self.signal()
        self.leverage=3
        with self.assertRaises(HTTPException):
            self.engine.cycle()
        self.assertFalse(self.posts)

    def test_foreign_or_hedged(self):
        self.snapshot['positions']=[dict(symbol='BTCUSDT',amount='1')]
        with self.assertRaises(HTTPException):
            self.engine.start()
        self.snapshot['positions']=[]
        self.mode.return_value={'dualSidePosition':True}
        with self.assertRaises(HTTPException):
            self.engine.start()

    def test_activation_headers(self):
        client=TestClient(app)
        url='/testnet/execution/start'
        headers={'X-BQA-Demo':'testnet'}
        self.assertEqual(client.post(url,headers=headers).status_code,403)
        self.assertFalse(self.engine.running)
        headers['X-BQA-Execution']='demo-only'
        self.assertTrue(client.post(url,headers=headers).json()['automation']['running'])
        self.assertFalse(self.posts)

    def test_stale_analysis(self):
        self.engine.start()
        self.signal()
        self.paper.analysis_status='error'
        self.engine.cycle()
        self.assertFalse(self.posts)

    def test_close_blocks_entries_when_offline(self):
        self.engine.start()
        self.signal()
        self.engine.cycle()
        with patch.object(demo,'credentials',side_effect=TimeoutError()):
            with self.assertRaises(TimeoutError):
                self.engine.start(flatten=True)
        self.assertFalse(self.engine.running)
        self.assertTrue(ex.records())

    def test_transport_demo_only(self):
        self.transport.stop()
        with patch.object(demo,'clock',return_value=123), patch.object(demo.http.client,'HTTPSConnection') as https:
            response=https.return_value.getresponse.return_value
            response.status=200
            response.read.return_value=b'{"code":200}'
            ex.exchange(('fake','secret'),'DELETE',ex.ALGO,clientAlgoId='example')
            self.assertEqual(https.call_args.args[0],'demo-fapi.binance.com')
            self.assertTrue(https.return_value.request.call_args.args[1].startswith('/fapi/v1/algoOrder?'))
            with self.assertRaises(HTTPException):
                ex.exchange(('fake','secret'),'POST','/unexpected')
            self.assertEqual(https.call_count,1)

    def test_daily_halt_closes_and_survives_restart(self):
        self.engine.start()
        self.signal()
        self.engine.cycle()
        self.snapshot['margin_balance']='98.50'
        self.engine.cycle()
        self.assertEqual(self.posts[-1]['reduceOnly'],'true')
        self.assertTrue(self.engine.flatten)
        self.engine.cycle()
        self.engine.cycle()
        self.snapshot['margin_balance']='100'
        with self.assertRaises(HTTPException):
            ex.Engine().start()

    def test_recovery_cycle_before_entry(self):
        self.engine.start()
        self.signal()
        with patch.object(demo,'account_data',side_effect=HTTPException(502,'offline')):
            self.engine.tick()
        self.assertTrue(self.engine.recovering)
        self.engine.retry_after=0
        self.engine.tick()
        self.assertFalse(self.posts)
        self.engine.tick()
        self.assertEqual(len(self.posts),3)

    def test_loss_reserve(self):
        self.engine.start()
        self.signal()
        self.snapshot['margin_balance']='98.99'
        with self.assertRaises(HTTPException):
            self.engine.cycle()
        self.assertFalse(self.posts)

    def test_drawdown_latch(self):
        risk=ex.demo_risk
        risk.observe(dict(margin_balance='100'),1)
        self.assertEqual(risk.observe(dict(margin_balance='98'),2)['halt'],'daily')
        self.assertIsNone(risk.observe(dict(margin_balance='98'),risk.DAY)['halt'])
        self.assertEqual(risk.observe(dict(margin_balance='95'),risk.DAY+1)['halt'],'drawdown')
        self.assertEqual(risk.observe(dict(margin_balance='105'),2*risk.DAY)['halt'],'drawdown')

    def test_adaptive_demo_cycle(self):
        from collections import deque
        from app.risk import Bar
        from app.paper import STEP, MIN, Paper, paper_report
        at = 100000*STEP+5*MIN
        self.enterContext(patch.object(ex.paper,'now_ms',return_value=at))
        account = Paper()
        account.control('adaptive',at-2*MIN)
        account.analysis_status='ready'
        ex.paper.load.return_value=(0,account)
        self.engine.start()
        symbol = 'ETHUSDT'
        plan = dict(side='SHORT',p_up=.43,threshold=.55,examples=30)
        raw = dict(trading=False,as_of_ms=at-5*MIN,generated_ms=at-MIN,hours={})
        self.assertIsNone(paper_report(account,raw))
        raw['research21'] = dict(completed_ms=at,technical22={symbol:dict(study30=dict(plan=plan))})
        history = deque([Bar(open=10,high='10.05',low='9.95',close=10)]*43,maxlen=43)
        report = paper_report(account,raw)
        account.admit(report,{symbol:D(10)},{symbol:history},at)
        self.assertEqual(account.positions[symbol]['expires'],at+12*3600000)
        self.assertEqual(Paper.decode(account.encode()).source,'adaptive')
        self.engine.cycle()
        self.engine.cycle()
        self.assertEqual([x['type'] for x in self.posts],['LIMIT','STOP_MARKET','TAKE_PROFIT_MARKET'])
        self.assertEqual(self.posts[0]['side'],'SELL')
        account.cursor=at+12*3600000-MIN
        account.minute(account.cursor,{symbol:history[-1]})
        self.assertFalse(account.positions)
        self.engine.cycle()
        self.assertEqual(self.posts[-1]['side'],'BUY')
        self.assertEqual(self.posts[-1]['reduceOnly'],'true')
        self.engine.cycle()
        self.assertFalse(ex.records())

    def test_source_lock(self):
        self.engine.start()
        self.signal()
        self.paper.positions['ETHUSDT']['source']='adaptive'
        self.engine.cycle()
        self.assertFalse(self.posts)
