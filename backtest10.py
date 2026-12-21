"""Reproduce the Phase 10 comparison using archived votes and public bars."""
from collections import defaultdict
from pathlib import Path
from decimal import Decimal as D
from statistics import fmean
import json
from app.risk import Rules,Tick,Signal
from app.backtest import simulate
from collect8 import STEP,START,END
from collect10 import NEW10

ROOT=Path(__file__).resolve().parent
BEGIN=START+2101*STEP
PRIOR=['LINKUSDT','AVAXUSDT','DOTUSDT']


def get_signal(row,method):
    if method=='ensemble':
        return row['decision']
    p=fmean(row['votes'].values())
    return 'LONG' if p>=.55 else 'SHORT' if p<=.45 else 'HOLD'


def read_group(names,raw,source):
    ticks={t:{} for t in range(BEGIN-43*STEP,END,STEP)}
    schedules={k:defaultdict(list) for k in ['ensemble','equal','momentum','cash']}
    for s in sorted(names):
        bars,rates=json.loads((ROOT/raw/(s+'.json')).read_text())
        funding=defaultdict(D)
        for r in rates:
            funding[r['fundingTime']//STEP*STEP]+=D(r['fundingRate'])
        if len(bars)!=3000 or any(b[0]!=START+i*STEP or b[6]!=b[0]+STEP-1 for i,b in enumerate(bars)):
            raise ValueError('Discontinuous bars')
        for i,b in enumerate(bars):
            t=b[0]
            if t in ticks:
                ticks[t][s]=dict(open=b[1],high=b[2],low=b[3],close=b[4],funding=funding[t])
            if 2100<=i<2994 and (i-2100)%6==0:
                change=D(b[4])/D(bars[i-6][4])-1
                if abs(change)>=D('.02'):
                    schedules['momentum'][t+STEP].append(Signal(symbol=s,side='LONG' if change>0 else 'SHORT',hours=24))
    for h in [4,24,168,720]:
        rows=json.loads((ROOT/source/f'{h}.json').read_text())
        expected={(t,s) for t in range(BEGIN,END-h*3600000+1,h*3600000) for s in names}
        for row in sorted(rows,key=lambda r:r['symbol']):
            t,s=row['as_of_ms'],row['symbol']
            expected.remove((t,s))
            for method in ('ensemble','equal'):
                side=get_signal(row,method)
                if side!='HOLD':
                    schedules[method][t].append(Signal(symbol=s,side=side,hours=h))
        if expected:
            raise ValueError('Missing forecasts')
    return [Tick(ms=t,bars=bars) for t,bars in ticks.items()],schedules


def scenarios(schedules):
    for name,signals in schedules.items():
        yield name,signals,Rules()
        if name!='cash':
            for n in (0,2,3):
                yield name+f'_cost{n}',signals,Rules(fee=D('.0005')*n,slip=D('.0002')*n)
    signals=schedules['ensemble']
    for key in ('LONG','SHORT',4,24,168,720):
        yield str(key),{t:[s for s in group if s.side==key or s.hours==key] for t,group in signals.items()},Rules()
    for v in ('1.5','3'):
        yield 'stop'+v,signals,Rules(atr_multiple=v)
        yield 'target'+v,signals,Rules(reward=v)


def uncertainty(curve):
    """Post hoc circular block bootstrap of marked-to-market P&L."""
    import numpy as np
    delta=np.diff(curve)
    n=len(delta)
    rng=np.random.default_rng(10)
    out={}
    for block in (42,84):
        sums=[]
        for _ in range(50):
            start=rng.integers(n,size=(100,(n+block-1)//block))
            idx=((start[:,:,None]+np.arange(block))%n).reshape(100,-1)[:,:n]
            sums.extend(delta[idx].sum(axis=1))
        out[str(block//6)]=np.quantile(sums,[.025,.975]).tolist()
    return out


def main():
    out=ROOT/'data'/'backtest'
    out.mkdir(exist_ok=True,parents=True)
    report=dict(trading=False,start=BEGIN,end=END,step=STEP,groups={})
    for name,names,raw,source in [('prior',PRIOR,'raw8','data/ensemble'),('fresh',NEW10,'raw10','data/new10')]:
        ticks,schedules=read_group(names,raw,source)
        results={}
        for case,signals,rules in scenarios(schedules):
            m,curve,events=simulate(ticks,signals,rules,BEGIN)
            if case=='ensemble':
                m['bootstrap_net95']=uncertainty(curve)
                m['net_by_symbol']={s:sum(float(e['net']) for e in events if e['event']=='exit' and e['symbol']==s) for s in names}
            results[case]=m
            (out/f'{name}-{case}.json').write_text(json.dumps(dict(curve=curve,events=events),default=str,allow_nan=False))
            print(name,case,m['trades'],round(m['net'],4),m['halt'],flush=True)
        report['groups'][name]=dict(symbols=names,results=results)
    (ROOT/'app'/'backtest.json').write_text(json.dumps(report,indent=2,allow_nan=False))


    curves={g:{k:json.loads((out/f'{g}-{k}.json').read_text())['curve']
               for k in d['results']} for g,d in report['groups'].items()}
    html=(ROOT/'docs/chart.tpl').read_text().replace('REPORT_JSON',json.dumps(report)).replace('CURVES_JSON',json.dumps(curves))
    (ROOT/'app/backtest.html').write_text(html)


if __name__=='__main__':
    main()
