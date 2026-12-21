import unittest
from unittest.mock import patch
import httpx
from fastapi import HTTPException
from app.market import Market, detail, snapshot, STEP

now = 2*STEP+1000
oi = dict(symbol="X",openInterest="10",time=now)
bars = [[i*STEP,"1","3","1","2","9",(i+1)*STEP-1] for i in range(3)]
info = dict(symbols=[dict(symbol=s,quoteAsset="USDT",status="TRADING",contractType=t)
                     for s,t in [('X','PERPETUAL'),('Y','PERPETUAL'),('Z','QUARTER')]])
prices = [dict(symbol="X",lastPrice="2",volume="7",quoteVolume="14",closeTime=now)]
marks = [dict(symbol="X",markPrice="2",lastFundingRate="-0.001",time=now)]


class TestMarket(unittest.TestCase):
    def test_universe(self):
        a=snapshot(info,prices,marks,now)
        self.assertEqual(a['skipped'],['Y'])
        self.assertEqual(a['contracts'][0]['last_funding_rate'],-.001)

    def test_bad(self):
        for bad in [dict(lastPrice='nan'),dict(closeTime=1),dict(volume=-1)]:
            with self.assertRaises(ValueError):
                snapshot(info,[prices[0]|bad],marks,now)

    def test_closed(self):
        self.assertEqual(len(detail('X',oi,bars,now)['candles_4h']),2)

    def test_gap(self):
        for rows in [bars[::2],bars[:1],bars[::-1],[]]:
            with self.assertRaises(ValueError):
                detail('X',oi,rows,now)

    def test_pause(self):
        for code in [418,429]:
            m=Market()
            with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(code,headers={'Retry-After':'95'}))) as c:
                for _ in range(2):
                    with self.assertRaises(HTTPException):
                        m.get(c,'https://example.org')
                self.assertEqual(len(m.calls),1)

    @patch('app.market.time.sleep')
    def test_retry(self,sleep):
        m=Market()
        codes=iter([503,200])
        with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(next(codes),json={}))) as c:
            self.assertEqual(m.get(c,'https://example.org'),{})
            self.assertEqual(len(m.calls),2)

    @patch('app.market.time.time',return_value=now/1000)
    def test_cache(self,clock):
        m=Market()
        limit=dict(rateLimitType="REQUEST_WEIGHT",interval="MINUTE",intervalNum=1,limit=2400)
        with patch.object(m,'get',side_effect=[info|dict(rateLimits=[limit]),prices,marks,{'serverTime':now},oi,bars]) as get:
            self.assertEqual(m.load(None,'X'),m.load(None,'X'))
            self.assertEqual(get.call_count,6)
