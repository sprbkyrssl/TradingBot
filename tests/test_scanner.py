import unittest
from app.scanner import screen, enrich, returns
from app.market import STEP
from tests.test_market import info,prices,marks,now

book=dict(symbol='X',bidPrice='100',askPrice='100.01',bidQty='10',askQty='25',time=now)
bars=[dict(start_ms=i*STEP,end_ms=(i+1)*STEP-1,volume=100,close=100+i%3) for i in range(43)]


class Scanner(unittest.TestCase):
    def test_screen(self):
        pool,excluded=screen(info,prices,marks,[book],now)
        self.assertEqual(pool[0]['depth_usdt'],1000)
        self.assertEqual(excluded,[dict(symbol='Y',reason='invalid_ticker_or_mark')])

    def test_spread(self):
        pool,excluded=screen(info,prices,marks,[book|dict(askPrice='101')],now)
        self.assertFalse(pool)
        self.assertEqual(excluded[0]['reason'],'wide_spread')

    def test_invalid(self):
        for change in [dict(time=0),dict(bidQty='nan'),dict(askPrice='90')]:
            self.assertFalse(screen(info,prices,marks,[book|change],now)[0])

    def test_cutoff(self):
        pool,excluded=screen(info,prices,marks,[book],now,0)
        self.assertFalse(pool)
        self.assertIn('below_cutoff',[x['reason'] for x in excluded])

    def test_score(self):
        x=screen(info,prices,marks,[book],now)[0][0]
        d=dict(candles_4h=bars,open_interest=100,oi_ms=now)
        r=enrich(x,d,bars)
        self.assertAlmostEqual(r['btc_corr'],1)
        self.assertEqual(r['volume_ratio'],1)
        self.assertTrue(0<=r['score']<=100)
        self.assertEqual(r['score'],round(sum(r['points'].values()),2))
        with self.assertRaises(ValueError):
            enrich(x,d,[b|dict(start_ms=b['start_ms']+STEP) for b in bars])

    def test_short(self):
        with self.assertRaises(ValueError):
            returns(bars[1:])
