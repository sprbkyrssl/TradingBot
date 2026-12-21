import sqlite3
import unittest
from pathlib import Path
from fastapi import HTTPException
from app.technical import features,analyze,batch,structure,STEPS

H=STEPS['1h']


def series(slope=0):
    return [dict(start_ms=i*H,end_ms=(i+1)*H-1,open=500+slope*i,
                 high=500+slope*i,low=500+slope*i,close=500+slope*i,volume=2)
            for i in range(500)]


class Technical(unittest.TestCase):
    def test_flat(self):
        f=features(series(),'1h')
        self.assertEqual((f['rsi14'],f['adx14'],f['atr14']),(50,0,0))
        self.assertIsNone(f['stoch_rsi']['d'])

    def test_trends(self):
        for slope in [1,-1]:
            f=features(series(slope),'1h')
            self.assertEqual(f['trend'],'up' if slope==1 else 'down')
            self.assertEqual(f['obv500'],998*slope)
            self.assertEqual(f['adx14'],100)
            self.assertEqual(f['vwap20'],500+489.5*slope)
            self.assertEqual(f['ema']['200'],500+399.5*slope)

    def test_levels(self):
        f=features(series(1),'1h')
        self.assertEqual((f['support20'],f['resistance20']),(979,998))

    def test_bad(self):
        rows=series()
        rows[42]['start_ms']+=H
        with self.assertRaises(ValueError):
            features(rows,'1h')

    def test_zero_volume(self):
        self.assertIsNone(features([b|dict(volume=0) for b in series()],'1h')['vwap20'])

    def test_divergence(self):
        high,low,osc=[10]*500,[5]*500,[50]*500
        high[470],high[490],high[499]=12,14,16
        low[465],low[485]=1,2
        osc[470],osc[490]=80,60
        state,d=structure(high,low,osc)
        self.assertEqual(state,'HH_HL')
        self.assertEqual(d,[dict(type='bearish',bars_ago=9)])

    def test_no_future(self):
        sample=Path(__file__).resolve().parents[1]/'samples'/'BTCUSDT.sqlite'
        src=sqlite3.connect(sample.as_uri()+'?mode=ro',uri=True)
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        src.backup(db)
        src.close()
        t=1797500000000
        a=analyze(db,'BTCUSDT',t)
        self.assertTrue(all(x['end_ms']<t for x in a['frames'].values()))
        db.execute('UPDATE candles SET close=-1 WHERE end_ms>=?',(t,))
        self.assertEqual(a,analyze(db,'BTCUSDT',t))
        out=batch(db,dict(as_of_ms=t,ranked=[dict(symbol='BTCUSDT'),dict(symbol='UNKNOWN')]))
        self.assertEqual(out['results'],[a])
        self.assertEqual(len(out['missing']),1)
