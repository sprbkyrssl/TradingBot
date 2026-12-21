"""Metrics and equity ledger for Phase 9 account simulations."""
import json
import math
from collections import Counter
from pathlib import Path
from statistics import fmean, stdev
from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from .risk import Account

router=APIRouter(prefix='/backtest')


def divide(n,d):
    return n/d if d else None


def metrics(curve,pnls):
    gains=sum(x for x in pnls if x>0)
    losses=-sum(x for x in pnls if x<0)
    streak=worst=0
    for x in pnls:
        streak=streak+1 if x<0 else 0
        worst=max(worst,streak)
    peak=curve[0]
    dd=pct=0.
    for value in curve:
        peak=max(peak,value)
        dd=max(dd,peak-value)
        pct=max(pct,(peak-value)/peak)
    changes=[b/a-1 for a,b in zip(curve,curve[1:]) if a>0]
    excess=fmean(changes)*math.sqrt(365*6) if changes else 0
    std=stdev(changes) if len(changes)>1 else 0
    downside=math.sqrt(fmean(min(0,v)**2 for v in changes)) if changes else 0
    net=curve[-1]-curve[0]
    return dict(trades=len(pnls),final=curve[-1],net=net,total_return=net/curve[0],
                win_rate=divide(sum(x>0 for x in pnls),len(pnls)),
                profit_factor=divide(gains,losses),expected_value=divide(sum(pnls),len(pnls)),
                sharpe=divide(excess,std),sortino=divide(excess,downside),
                max_drawdown=dd,max_drawdown_fraction=pct,recovery=divide(net,dd),
                consecutive_losses=worst)


def simulate(ticks,signals,rules,start):
    a=Account(rules)
    curve=[float(a.cash)]
    for tick in ticks:
        a.tick(tick.model_copy(update={'signals':signals.get(tick.ms,[])}))
        if tick.ms>=start:
            curve.append(float(a.last))
    for s in list(a.positions):
        a.close(s,a.marks[s],'end')
    a.guard(a.marks)
    curve[-1]=float(a.cash)
    exits=[e for e in a.events if e['event']=='exit']
    pnl=[float(e['net']) for e in exits]
    if not math.isclose(sum(pnl),float(a.cash-rules.capital),abs_tol=1e-8):
        raise ArithmeticError('Cash ledger mismatch')
    m=metrics(curve,pnl)
    m.update(fees=float(a.fees),funding=float(a.funding),slippage=float(a.slippage),
             halt=a.halt,guard_drawdown=float(a.max_dd),signals=sum(map(len,signals.values())),
             rejected=dict(Counter(e['reason'] for e in a.events if e['event']=='reject')),
             exits=dict(Counter(e['reason'] for e in exits)))
    return m,curve,a.events


@router.get('/report')
def report():
    return json.loads(Path(__file__).with_name('backtest.json').read_text())


@router.get('/chart',response_class=HTMLResponse)
def chart():
    return Path(__file__).with_name('backtest.html').read_text()
