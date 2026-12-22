"""Causal, per-instrument online model. No order or account access."""
from math import exp, tanh, isfinite
from .strategy24 import outcome, summary

THRESHOLDS = (.52, .55, .58)


def features(row):
    atr = row['atr']
    if not all(isfinite(row[k]) for k in ('atr','ema_gap','macd_hist','rsi')) or atr < 0:
        raise ValueError('Invalid features')
    if not atr:
        return (1.,0.,0.,0.)
    return (1., tanh(row['ema_gap']/atr), tanh(4*row['macd_hist']/atr),
            tanh((row['rsi']-50)/20))


def optimize(history):
    # Compare thresholds over equal elapsed time, including inactive intervals.
    recent = history[-100:]
    options = []
    for threshold in THRESHOLDS:
        sample = [r['trade'] for r in recent if r['confidence'] >= threshold]
        stressed = sum(t['net']-t['costs'] for t in sample)
        if len(sample)>=20 and stressed>0:
            options.append((stressed,threshold,len(sample)))
    return max(options,default=None)


class Learner:
    def __init__(self):
        self.weights = [0.]*4
        self.history = []

    def predict(self, row):
        x = features(row)
        p = 1/(1+exp(-sum(a*b for a,b in zip(x,self.weights))))
        best = optimize(self.history)
        plan = dict(p_up=p, side='HOLD', threshold=None, examples=0)
        if row['atr']==0:
            plan['reason']='Нулевая волатильность'
        elif best is None:
            plan['reason']='Нет порога с 20 входами и плюсом при двойных расходах'
        else:
            stressed, threshold, n = best
            plan.update(threshold=threshold,examples=n,stress=stressed)
            if max(p,1-p)<threshold:
                plan['reason']='Оценка ниже порога'
            else:
                plan.update(side='LONG' if p>.5 else 'SHORT',reason='Порог пройден')
        return plan

    def observe(self,row,entry,close,funding):
        plan = self.predict(row)
        p = plan['p_up']
        y = int(close>entry)
        side = 'LONG' if p>.5 else 'SHORT'
        trade = outcome(side,entry,close,funding)
        self.history.append(dict(confidence=max(p,1-p) if row['atr'] else 0.,
                                 trade=trade,plan=plan,brier=(p-y)**2))
        # Regularized logistic gradient after the entire forecast horizon.
        self.weights = [.995*w+.05*(y-p)*v for w,v in zip(self.weights,features(row))]

    def report(self,row):
        def metrics(block):
            actual = [r['trade'] for r in block if r['plan']['side']!='HOLD']
            fixed = [r['trade'] for r in block if r['confidence']>=.55]
            return dict(n=len(block),brier=sum(x['brier'] for x in block)/len(block),
                        fixed=summary(fixed),adaptive=summary(actual))
        scored = self.history[100:]
        return dict(plan=self.predict(row),total=metrics(scored),
                    periods=[metrics(scored[i:i+100]) for i in range(0,len(scored),100)])
