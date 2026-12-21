"""Offline walk-forward evaluation on the bundled BTCUSDT 4h series."""
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path
import numpy as np
from app.models import N,STEP,HORIZONS,forecast


def metrics(rows):
    err,prob,outcome,covered,width,volerr=map(np.array,zip(*rows))
    bins=[]
    for i in range(10):
        mask=np.minimum((prob*10).astype(int),9)==i
        if mask.any():
            bins.append(dict(count=int(mask.sum()),mean_p=float(prob[mask].mean()),
                             actual=float(outcome[mask].mean())))
    return dict(n=len(rows),mae=float(np.mean(np.abs(err))),
                brier=float(np.mean((prob-outcome)**2)),coverage80=float(covered.mean()),
                mean_width=float(width.mean()),vol_mae=float(volerr.mean()),
                calibration=bins,ece=sum(b['count']*abs(b['mean_p']-b['actual']) for b in bins)/len(rows))


def paired_ci(delta):
    """Exploratory circular block bootstrap, not adjusted for model selection."""
    n=len(delta)
    size=max(2,round(n**(1/3)))
    rng=np.random.default_rng(61)
    means=[]
    for _ in range(10):
        starts=rng.integers(n,size=(100,(n+size-1)//size))
        idx=((starts[:,:,None]+np.arange(size))%n).reshape(100,-1)[:,:n]
        means.extend(delta[idx].mean(axis=1))
    return np.quantile(means,[.025,.975]).tolist()


def evaluate(prices,hours):
    k=hours//4
    results={}
    for i in range(N-1,len(prices)-k,k):
        models=forecast(prices[i-N+1:i+1],(hours,))['by_hours'][str(hours)]
        start,end=prices[i],prices[i+k]
        realized=math.sqrt(sum(math.log(prices[t]/prices[t-1])**2 for t in range(i+1,i+k+1)))
        for name,m in models.items():
            results.setdefault(name,[]).append((
                m['return_median']-(end/start-1),m['p_up'],float(end>start),
                m['low80']<=end<=m['high80'],(m['high80']-m['low80'])/start,
                abs(m['log_sigma']-realized)))
    summary={}
    base=np.abs(np.array(results['flat'])[:,0])
    for name,rows in results.items():
        delta=np.abs(np.array(rows)[:,0])-base
        summary[name]=dict(**metrics(rows),mae_delta_ci95=paired_ci(delta))
    return summary


if __name__=='__main__':
    path=Path(__file__).resolve().parent/'samples'/'BTCUSDT.sqlite'
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        rows=db.execute("SELECT start_ms,close FROM candles WHERE symbol='BTCUSDT' AND interval='4h' ORDER BY start_ms").fetchall()
    if any(b[0]-a[0]!=STEP for a,b in zip(rows,rows[1:])):
        raise ValueError('Gap in evaluation history')
    report={str(h):evaluate([x[1] for x in rows],h) for h in HORIZONS}
    print(json.dumps(report,indent=2,allow_nan=False))
