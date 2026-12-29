"""Demo signals. Pure calculations over observations available at decision time."""
from collections import defaultdict
from math import isfinite
from statistics import fmean, median
from . import active140
from .intelligence130 import Evaluation
from .strategies50 import Decision

VERSION="1.8.3"

def outcomes(ledger):
    """Bounded, version-specific ranking adjustment. Does not control size."""
    groups=defaultdict(list)
    for t in ledger:
        if t.get("engine_version") not in (VERSION,"1.8.2","1.8.1","1.8.0","1.7.0","1.6.1") or t.get("net") is None:continue
        if t.get("execution_fault") or (t.get("engine_version")!=VERSION and not t.get("verified_ms")):continue
        key=(t["strategy"],t["direction"])
        if len(groups[key])<60:
            groups[key].append(float(t["net"])/(float(t["entry"])*float(t["filled"])))
    return {k:dict(n=len(v),mean=fmean(v),coverage=sum(x>0 for x in v)/len(v),adjust=max(-3.,min(3.,1000*fmean(v))) if len(v)>=20 else 0.)
            for k,v in groups.items()}

def patterns(prices):
    """Independent signed moves. Horizons are observation counts."""
    last=prices[-1]
    recent=last/prices[-3]-1
    candidates=[]
    if len(prices)>=7:
        move=last/prices[-7]-1
        if recent*move>0:candidates.append(("momentum",move,6))
    if len(prices)<16:return "warming",candidates
    w=prices[-31:]
    change=last/w[0]-1
    path=sum(abs(y/x-1) for x,y in zip(w,w[1:]))
    trend=path>0 and abs(change)/path>=.5
    regime=("up" if change>0 else "down") if trend else "range"
    mid=w[len(w)//2]
    if trend and (mid/w[0]-1)*(last/mid-1)>0 and recent*change>=0:
        candidates.append(("trend",change,len(w)-1))
    prior=w[:-2]
    if (last>max(prior) and recent>0) or (last<min(prior) and recent<0):
        candidates.append(("breakout",last/w[-6]-1,5))
    mean=fmean(prior)
    if not trend and (mean-last)*recent>0 and abs(mean-last)<abs(mean-w[-3]):
        candidates.append(("mean_reversion",mean/last-1,len(w)-1))
    return regime,candidates

def evaluate(row,profile,stamp,fee,slippage,funding=None,*,stats=None,preferred=None):
    legacy=active140.evaluate(row,profile,stamp,fee,slippage,funding)
    if profile!="active":return legacy
    original=legacy.decision
    if original.reason not in ("experimental_signal","weak_score","flow_conflict","no_momentum"):
        return legacy
    # Retain the existing fail-closed input, spread, age, cost and flow gates.
    pts=[]
    for t,b,a in row["samples"]:
        if t<stamp/1000-32:continue
        if pts and t-pts[-1][0]>3:pts=[]
        pts.append((t,(b+a)/2))
    if len(pts)<4:return legacy
    prices=[x[1] for x in pts]
    regime,ideas=patterns(prices)
    depth,flow=row["depth"],row["flow"]
    recent=prices[-1]/prices[-3]-1
    if depth*flow>0 and min(abs(depth),abs(flow))>=.2 and recent*flow>0:
        ideas.append(("order_flow",recent,2))
    details=list(legacy.details)
    cost=original.stressed_cost
    pool=[]
    noise=median(abs(y/x-1) for x,y in zip(prices,prices[1:]))
    def rank(d):
        sign=1 if d.side=="LONG" else -1
        adjustment=(stats or {}).get((d.strategy,sign),{}).get("adjust",0.)
        return d.score*100+adjustment+min(8,8*d.gross_move/max(cost,1e-9))
    if original.side!="HOLD":pool.append(original)
    for name,move,n in ideas:
        sign=1 if move>0 else -1
        side="LONG" if sign>0 else "SHORT"
        gross=min(abs(move),.025)
        align=(sign*depth,sign*flow)
        threshold=max(.00012,min(.001,noise*1.25))
        if name=="mean_reversion":threshold=max(threshold,.00025)
        score=min(100,35+25*min(1,gross/.0008)+sum(20*max(0,x) for x in align))
        reason="experimental_signal"
        if not isfinite(move) or abs(move)>=.1 or gross<threshold:reason="below_noise"
        elif min(align)<-.12 or max(align)<.15 or recent*sign<0:reason="flow_conflict"
        elif score<60:reason="weak_score"
        elif regime in ("up","down") and (regime=="up")!=(sign>0) and name!="breakout":reason="countertrend"
        details.append(dict(strategy=name,horizon=round(pts[-1][0]-pts[-n-1][0],2),side=side,
                            gross=gross,cost=cost,net=gross-cost,score=round(score,1),reason=reason))
        if reason=="experimental_signal":
            pool.append(Decision(side,name,score/100,gross,cost,reason,cost,gross-cost))
    if not pool:return Evaluation(original,regime,tuple(details))
    if len({d.side for d in pool})>1:
        return Evaluation(Decision("HOLD","",0,0,cost,"conflicting_signals",cost,0),regime,tuple(details))
    choice=next((d for d in pool if d.strategy==preferred),None) or max(pool,key=rank)
    return Evaluation(choice,regime,tuple(details))
