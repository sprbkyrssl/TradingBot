"""Research forecasts. Hours are measured from the last closed 4h boundary."""
from contextlib import closing
from statistics import NormalDist
import math
import numpy as np
from fastapi import APIRouter, HTTPException, Query
from .history import connect, window, STEPS

router = APIRouter()
HORIZONS = (4,24,168,720)
N = 720
STEP = STEPS['4h']
Z = NormalDist().inv_cdf(.9)


def hurst(x):
    lags = np.array([1,2,4,8,16,32])
    scales = np.array([np.std(x[k:]-x[:-k]) for k in lags])
    if min(scales)<1e-12:
        return None
    return float(np.polyfit(np.log(lags),np.log(scales),1)[0])


def garch(r):
    # Variance targeting. Select a stable pair by Gaussian quasi-likelihood.
    v = max(float(r@r/len(r)),1e-14)
    params = [(a,b) for a in (.03,.08,.15) for b in (.7,.82,.9,.96) if a+b<1]
    best = (math.inf,)
    for a,b in params:
        s,loss = v,0.
        for e in r.tolist():
            loss += math.log(s)+e*e/s
            s = (1-a-b)*v+a*e*e+b*s
        best = min(best,(loss,a,b,s))
    _,a,b,s = best
    return v,a,b,s


def integrated(fit,k):
    v,a,b,s = fit
    return max(0.,k*v+(s-v)*(1-(a+b)**k)/(1-a-b))


def distribution(price,loc,sigma):
    return dict(return_median=math.expm1(loc),price_median=price*math.exp(loc),
                p_up=NormalDist().cdf(loc/sigma) if sigma else .5,
                low80=price*math.exp(loc-Z*sigma),high80=price*math.exp(loc+Z*sigma),
                log_sigma=sigma)


def forecast(prices,horizons=HORIZONS):
    p=np.asarray(prices,dtype=float)
    if p.shape!=(N,) or not np.all(np.isfinite(p)&(p>0)):
        raise ValueError('Expected 720 positive closes')
    x=np.log(p)
    r=np.diff(x)
    last=float(p[-1])
    sd=float(np.std(r))
    fit=garch(r)
    h=hurst(x)
    slope=float(np.polyfit(np.arange(42),x[-42:],1)[0])
    phi=float(np.clip(r[:-1]@r[1:]/max(r[:-1]@r[:-1],1e-14),-.99,.99))
    # Local-level Kalman filter in log price units, R=1, Q=0.05.
    level,var=x[0],1.
    for y in x[1:]:
        var+=.05
        gain=var/(var+1)
        level+=gain*(y-level)
        var*=1-gain
    gap=float(np.mean(x[-42:])-x[-1])
    z=-gap/max(float(np.std(x[-42:])),1e-12)
    momentum=float(x[-1]-x[-7])
    regime='volatile' if np.std(r[-42:])>1.5*sd else (
        'trend' if abs(momentum)>sd*math.sqrt(6) else 'range')
    output={}
    for hours in horizons:
        if hours not in HORIZONS:
            raise ValueError('Invalid horizon')
        k=hours//4
        sigma=sd*math.sqrt(k)
        # Fixed dampening for extrapolating short-term features.
        weight=1-math.exp(-k/6)
        locs={'flat':0.,'linear':slope*k,
              'arima_110':float(r[-1])*phi*(1-phi**k)/(1-phi),
              'kalman':float(level-x[-1])*weight,
              'reversion':gap*(1-math.exp(-k/42)),
              'momentum':momentum*weight,
              'zscore':-math.tanh(z)*sd*weight,
              'hurst_rule':(0 if h is None else np.clip(2*h-1,-1,1))*momentum*weight,
              'regime_rule':dict(volatile=0.,trend=momentum*weight,range=gap*weight)[regime]}
        models={name:distribution(last,float(mu),sigma) for name,mu in locs.items()}
        models['garch']=distribution(last,0.,math.sqrt(integrated(fit,k)))
        rng=np.random.default_rng(600+k)
        paths=rng.choice(r,size=(2000,k)).sum(axis=1)
        lo,med,hi=np.quantile(paths,[.1,.5,.9])
        models['monte_carlo']=dict(return_median=math.expm1(med),price_median=last*math.exp(med),
            p_up=float(np.mean(paths>0)+.5*np.mean(paths==0)),low80=last*math.exp(lo),
            high80=last*math.exp(hi),log_sigma=float(paths.std()))
        output[str(hours)]=models
    return dict(last=last,hurst=h,zscore=float(z),regime=regime,
                garch_alpha=fit[1],garch_beta=fit[2],by_hours=output)


def predict(db,symbol,cutoff):
    bars=window(db,symbol,'4h',cutoff,N)
    anchor=cutoff//STEP*STEP
    if any(b['end_ms']!=anchor-(N-i-1)*STEP-1 or b['start_ms']!=anchor-(N-i)*STEP
           for i,b in enumerate(bars)):
        raise HTTPException(409,'Invalid history')
    try:
        return dict(symbol=symbol,anchor_ms=anchor,
                    **forecast([b['close'] for b in bars]))
    except (ValueError,OverflowError,TypeError) as exc:
        raise HTTPException(409,'Invalid model input') from exc


@router.get('/research/{symbol}')
def research(symbol:str,as_of_ms:int=Query(ge=0,le=253402300799999)):
    with closing(connect()) as db:
        return predict(db,symbol,as_of_ms)
