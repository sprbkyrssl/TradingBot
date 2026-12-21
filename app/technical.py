"""Technical features for a fixed 500-bar window. No trade decisions."""
import math
import statistics as st
from contextlib import closing
from fastapi import APIRouter, HTTPException, Query
from .history import STEPS, connect, window

router = APIRouter()
SIZE = 500


def smooth(values, n, alpha=None):
    alpha = 2/(n+1) if alpha is None else alpha
    out = [st.fmean(values[:n])]
    for v in values[n:]:
        out.append(out[-1]+alpha*(v-out[-1]))
    return out


def wilder(values):
    return smooth(values,14,1/14)


def rsi(close):
    delta = [b-a for a,b in zip(close,close[1:])]
    gains = wilder([max(x,0) for x in delta])
    losses = wilder([max(-x,0) for x in delta])
    return [100*g/(g+l) if g+l else 50 for g,l in zip(gains,losses)]


def directional(high,low,close):
    tr,plus,minus = [],[],[]
    for i in range(1,len(close)):
        tr.append(max(high[i],close[i-1])-min(low[i],close[i-1]))
        u,d = high[i]-high[i-1],low[i-1]-low[i]
        plus.append(u if u>max(d,0) else 0)
        minus.append(d if d>max(u,0) else 0)
    dx = [100*abs(p-m)/(p+m) if p+m else 0 for p,m in zip(wilder(plus),wilder(minus))]
    return wilder(tr)[-1],wilder(dx)[-1]


def pivots(values,sign):
    return [i for i in range(len(values)-100,len(values)-2)
            if all(sign*(values[i]-values[i+j])>0 for j in (-2,-1,1,2))]


def structure(high,low,osc):
    tops,bottoms = pivots(high,1),pivots(low,-1)
    div = []
    for points,prices,sign,label in [(tops,high,1,'bearish'),(bottoms,low,-1,'bullish')]:
        if len(points)>=2:
            a,b = points[-2:]
            if sign*(prices[b]-prices[a])>0 and sign*(osc[b]-osc[a])<0:
                div.append(dict(type=label,bars_ago=len(high)-1-b))
    state = 'insufficient_pivots'
    if min(len(tops),len(bottoms))>=2:
        h = high[tops[-1]]-high[tops[-2]]
        l = low[bottoms[-1]]-low[bottoms[-2]]
        state = 'HH_HL' if min(h,l)>0 else 'LH_LL' if max(h,l)<0 else 'mixed'
    return state,div


def features(rows,iv):
    if len(rows)!=SIZE:
        raise ValueError('Expected 500 bars')
    step = STEPS[iv]
    for i,b in enumerate(rows):
        if (b['start_ms']%step or b['end_ms']!=b['start_ms']+step-1
            or (i and b['start_ms']!=rows[i-1]['start_ms']+step)
            or not all(math.isfinite(b[k]) for k in ('open','high','low','close','volume'))
            or not 0<b['low']<=min(b['open'],b['close'])<=max(b['open'],b['close'])<=b['high']
            or b['volume']<0):
            raise ValueError('Invalid OHLCV or gap')
    h,l,c,v = ([b[k] for b in rows] for k in ('high','low','close','volume'))
    emas = {str(n):smooth(c,n)[-1] for n in (20,50,100,200)}
    trend = ('up' if c[-1]>emas['20']>emas['50']>emas['200'] else
             'down' if c[-1]<emas['20']<emas['50']<emas['200'] else 'mixed')
    rs = rsi(c)
    raw = []
    for i in range(len(rs)-5,len(rs)):
        a = rs[i-13:i+1]
        raw.append(100*(rs[i]-min(a))/(max(a)-min(a)) if max(a)>min(a) else None)
    ks = [st.fmean(raw[i:i+3]) if None not in raw[i:i+3] else None for i in range(3)]
    line = [a-b for a,b in zip(smooth(c,12)[14:],smooth(c,26))]
    signal = smooth(line,9)[-1]
    mid,width = st.fmean(c[-20:]),2*st.pstdev(c[-20:])
    atr,adx = directional(h,l,c)
    vol = sum(v[-20:])
    vwap = sum((h[i]+l[i]+c[i])*v[i]/3 for i in range(-20,0))/vol if vol else None
    obv = [0.]
    for i in range(1,SIZE):
        obv.append(obv[-1]+v[i]*((c[i]>c[i-1])-(c[i]<c[i-1])))
    state,div = structure(h,l,[None]*14+rs)
    return dict(end_ms=rows[-1]['end_ms'],close=c[-1],trend=trend,ema=emas,rsi14=rs[-1],
                macd=dict(line=line[-1],signal=signal,histogram=line[-1]-signal),
                bollinger20=dict(lower=mid-width,middle=mid,upper=mid+width),
                atr14=atr,adx14=adx,vwap20=vwap,obv500=obv[-1],obv_change20=obv[-1]-obv[-21],
                stoch_rsi=dict(k=ks[-1],d=st.fmean(ks) if None not in ks else None),
                support20=min(l[-21:-1]),resistance20=max(h[-21:-1]),
                structure=state,rsi_divergences=div)


def analyze(db,symbol,cutoff):
    frames = {}
    for iv in STEPS:
        try:
            frames[iv] = features(window(db,symbol,iv,cutoff,SIZE),iv)
        except (HTTPException, ValueError, TypeError, ArithmeticError) as exc:
            raise HTTPException(409,f'{symbol} {iv}: need 500 valid consecutive closed bars') from exc
    trends = {x['trend'] for x in frames.values()}
    return dict(symbol=symbol,as_of_ms=cutoff,frames=frames,
                alignment=next(iter(trends)) if len(trends)==1 else 'mixed')


@router.get('/technical/{symbol}')
def technical(symbol:str,as_of_ms:int=Query(ge=0,le=253402300799999)):
    with closing(connect()) as db:
        return analyze(db,symbol,as_of_ms)


def batch(db,report):
    cutoff = report['as_of_ms']
    results,missing = [],[]
    for item in report['ranked']:
        symbol = item['symbol']
        try:
            results.append(analyze(db,symbol,cutoff))
        except HTTPException as exc:
            missing.append(dict(symbol=symbol,reason=exc.detail))
    return dict(as_of_ms=cutoff,results=results,missing=missing)


@router.get('/technical')
def shortlist():
    from .scanner import latest
    scan = latest()
    with closing(connect()) as db:
        return dict(**batch(db,scan),stale=scan['stale'])
