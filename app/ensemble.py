"""Research-only probability pool. Each decision is made before outcomes are added."""
from collections import defaultdict
import numpy as np

NAMES=('technical','futures','forest','arima')


class Pool:
    def __init__(self):
        self.history=defaultdict(list)

    def observe(self,due,regime,probs,labels):
        p=np.asarray(probs,float)
        y=np.asarray(labels,float)
        if (p.shape!=(len(y),4) or not len(y) or not np.all((p>=0)&(p<=1))
                or not np.isin(y,[0,1]).all()):
            raise ValueError('Invalid observations')
        group=self.history[regime]
        if group and due<=group[-1][0]:
            raise ValueError('Duplicate or unordered settlement')
        group.append((due,((p-y[:,None])**2).mean(axis=0)))

    def decide(self,now,regime,probs):
        p=np.asarray(probs,float)
        if p.shape!=(4,) or not np.all((p>=0)&(p<=1)):
            raise ValueError('Expected four probabilities')
        past=[err for t,err in self.history[regime] if t<=now][-120:]
        w=np.zeros(4)
        reasons=[]
        if len(past)<20:
            reasons.append('insufficient_dates')
        else:
            w=np.maximum(.25-np.mean(past,axis=0),0)
            if w.sum():
                w/=w.sum()
            else:
                reasons.append('no_edge')
        active=p[w>0]
        combined=float(w@p) if len(active) else .5
        spread=float(np.ptp(active)) if len(active)>1 else None
        if len(active)<2:
            reasons.append('too_few_models')
        elif spread>.15:
            reasons.append('disagreement')
        if abs(combined-.5)<.05-1e-12:
            reasons.append('low_confidence')
        if np.sum((active-.5)*(combined-.5)>0)<2:
            reasons.append('no_consensus')
        label='HOLD' if reasons else ('LONG' if combined>.5 else 'SHORT')
        return dict(as_of_ms=int(now),regime=regime,dates=len(past),p_up=combined,
                    confidence=200*abs(combined-.5),disagreement=spread,
                    votes=dict(zip(NAMES,p.tolist())),weights=dict(zip(NAMES,w.tolist())),
                    decision=label,reasons=reasons or ['consensus'])
