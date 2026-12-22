"""Per-symbol 12h research. All scores use completed outcomes only."""
from bisect import bisect_right
from collections import Counter
from math import isfinite

STEP = 14400000
METHODS = ('EMA', 'MACD', 'RSI', 'combined')


def signals(row):
    def direction(value):
        return 'LONG' if value > 0 else 'SHORT' if value < 0 else 'HOLD'
    return dict(EMA=direction(row['ema_gap']), MACD=direction(row['macd_hist']),
                RSI=direction(row['rsi']-50), combined=row['signals']['combined'])


def outcome(side, entry, exit_price, funding):
    sign = 1 if side == 'LONG' else -1
    gross = sign*(exit_price-entry)/entry
    cost = .0007*(entry+exit_price)/entry
    charge = sign*funding/entry
    net = gross-cost-charge
    if not isfinite(net):
        raise ValueError('Invalid return')
    loss = None
    if net < 0:
        loss = 'direction' if gross < 0 else 'costs' if gross < cost else 'funding'
    return dict(net=net, gross=gross, costs=cost, funding=charge, loss=loss, side=side)


def summary(trades):
    return dict(n=len(trades), wins=sum(t['net']>0 for t in trades),
                losses=dict(Counter(t['loss'] for t in trades if t['loss'])),
                **{k:sum(t[k] for t in trades) for k in ('gross','costs','funding','net')})


def choose(history, current):
    choices = []
    for method,side in current.items():
        if side == 'HOLD':
            continue
        sample = [step[method] for step in history[-100:]
                  if method in step and step[method]['side']==side]
        n = len(sample)
        if n < 20:
            continue
        mean = sum(t['net'] for t in sample)/n
        if mean <= 0:
            continue
        score = (1+sum(t['net']>0 for t in sample))/(n+2)
        if score > .5:
            choices.append((mean,method,score,n))
    if not choices:
        return dict(side='HOLD', reason='Нет метода с 20 примерами, положительным средним и долей побед выше 50%')
    mean,method,score,n = max(choices)
    return dict(side=current[method],method=method,score=score,n=n,mean=mean)


def study(df, rows, rates, origin, *, learner=None):
    prices = df[['open','close']].values.tolist()
    times = [r['fundingTime'] for r in rates]
    history = []
    # 100 warm-up decisions + 300 scored decisions ending on the latest close.
    last = len(rows)-1
    if last < 1249 or len(prices)!=len(rows):
        raise ValueError('Incomplete study')
    for i in range(last-1200,last,3):
        current = signals(rows[i])
        plan = choose(history,current)
        opened = origin+(i+1)*STEP
        left = bisect_right(times,opened)
        right = bisect_right(times,opened+3*STEP-1)
        charge = 0.
        for r in rates[left:right]:
            mark = float(r['markPrice'])
            if not isfinite(mark) or mark<=0:
                raise ValueError('Invalid funding mark')
            charge += float(r['fundingRate'])*mark
        trades = {m:outcome(side,prices[i+1][0],prices[i+3][1],charge)
                  for m,side in current.items() if side!='HOLD'}
        if plan['side']!='HOLD':
            trades['selected'] = trades[plan['method']]
        if learner is not None:
            learner.observe(rows[i],prices[i+1][0],prices[i+3][1],charge)
        history.append(trades)
    def aggregate(block):
        return {m:summary([x[m] for x in block if m in x]) for m in (*METHODS,'selected')}
    return dict(plan=choose(history,signals(rows[last])), total=aggregate(history[100:]),
                periods=[aggregate(history[i:i+100]) for i in (100,200,300)])
