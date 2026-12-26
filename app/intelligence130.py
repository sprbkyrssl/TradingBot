"""Independent, cost-aware research signals. No networking or execution."""
from dataclasses import dataclass
from math import isfinite
from statistics import fmean
from .strategies50 import Decision

@dataclass(frozen=True)
class Evaluation:
    decision: Decision
    regime: str
    details: tuple
    alternative: Decision | None = None

def evaluate(row, profile, stamp, fee, slippage, funding=None):
    """Evaluate actual observations on independent horizons; no synthetic bars.

    Magnitudes are conditional observed-move proxies, not predicted returns.
    All executable ideas must clear the existing stressed expense gate and
    direction/flow checks. Alternative ideas are for shadow measurement only.
    """
    def stop(reason, cost=0., regime="unknown", details=(), alt=None):
        return Evaluation(Decision("HOLD","",0.,0.,cost,reason,cost,0.),regime,tuple(details),alt)
    if not row or not row.get("book"):return stop("stale_book")
    if not row.get("mark"):return stop("stale_mark")
    b=row["book"]; now=stamp/1000
    try:
        if not 0<=stamp-b.stamp<=3000:return stop("stale_book")
        spread=(b.ask-b.bid)/b.mid
        fund=abs(float(row["mark"]["lastFundingRate"] if funding is None else funding))
        fee=float(fee);slippage=float(slippage)
        if not all(isfinite(x) for x in (spread,fund,fee,slippage)) or min(spread,fee,slippage)<0:return stop("invalid_cost")
        cost=spread+2*1.25*(fee+slippage)+fund
        if spread>.001:return stop("wide_spread",cost)
        edge=.0006 if profile=="turbo" else .0005
        pts=[]
        for t,bid,ask in row["samples"]:
            if not all(isfinite(x) for x in (t,bid,ask)) or not 0<bid<=ask or t>now:return stop("invalid_price",cost)
            if pts and t<=pts[-1][0]:return stop("invalid_price",cost)
            if pts and t-pts[-1][0]>3:pts=[]
            if t>=now-300:pts.append((t,(bid+ask)/2))
        if len(pts)<5 or now-pts[-1][0]>3:return stop("warming_price",cost)
        end,current=pts[-1]
        def window(h):
            w=[(t,p) for t,p in pts if end-h<=t<=end]
            return w if len(w)>=max(5,int(h*.45)) and w[-1][0]-w[0][0]>=h*.65 else []
        def change(w):return w[-1][1]/w[0][1]-1
        recent=current/pts[-3][1]-1
        horizons=(6,) if profile=="turbo" else (6,15) if profile=="scalping" else (6,15,30,60,120,300)
        ideas=[];details=[]
        def add(name,move,h):
            if isfinite(move) and 0<abs(move)<.1:
                ideas.append((name,"LONG" if move>0 else "SHORT",min(.025,abs(move)),h))
        for h in horizons:
            w=window(h)
            if not w:
                details.append(dict(strategy="scalping" if h<=15 else "momentum",horizon=h,reason="warming"));continue
            move=change(w)
            if move*recent>0:add("scalping" if h<=15 else "momentum",move,h)
            else:details.append(dict(strategy="scalping" if h<=15 else "momentum",horizon=h,reason="no_momentum"))
        w=window(60)
        regime="unknown"
        if w:
            prices=[p for _,p in w];delta=change(w);path=sum(abs(y/x-1) for x,y in zip(prices,prices[1:]))
            regime="trend" if path and abs(delta)/path>=.55 else "range"
            if profile=="adaptive":
                prior=[p for t,p in w if t<=end-10]
                if len(prior)>=15:
                    mean=fmean(prior);gap=mean/current-1
                    if gap*recent>0 and abs(mean/pts[-3][1]-1)>abs(gap):add("mean_reversion",gap,60)
                    hi,lo=max(prior),min(prior)
                    if current>hi and recent>0:add("breakout",(hi-lo)/lo,60)
                    if current<lo and recent<0:add("breakout",-(hi-lo)/lo,60)
                first=fmean(prices[:len(prices)//3]);middle=fmean(prices[len(prices)//3:2*len(prices)//3])
                if (middle/first-1)*(current/middle-1)>0 and (current/middle-1)*recent>0:add("trend",current/first-1,60)
        depth,flow=row.get("depth"),row.get("flow")
        flow_ok=depth is not None and flow is not None and all(isfinite(float(v)) and abs(v)<=1 for v in (depth,flow))
        accepted=[];alternatives=[]
        for name,side,gross,h in ideas:
            direction=1 if side=="LONG" else -1
            reason="candidate"
            d=Decision(side,name,gross-cost,gross,cost,"candidate",cost,gross-cost)
            if gross<=cost+edge:reason="cost_buffer"
            elif not flow_ok:reason="warming_flow"
            elif direction*depth<.12 or direction*flow<.15:reason="flow_conflict"
            if reason=="candidate":accepted.append(d)
            elif reason=="flow_conflict":alternatives.append(d)
            details.append(dict(strategy=name,horizon=h,side=side,gross=gross,cost=cost,net=gross-cost,reason=reason))
        alt=max(alternatives,key=lambda d:d.score,default=None)
        if not accepted:
            reason="flow_conflict" if alternatives else "warming_flow" if any(x["reason"]=="warming_flow" for x in details) else "cost_buffer" if ideas else "no_momentum" if any(x["reason"]=="no_momentum" for x in details) else "warming_price"
            return stop(reason,cost,regime,details,alt)
        if len({d.side for d in accepted})>1:return stop("conflicting_signals",cost,regime,details,alt)
        return Evaluation(max(accepted,key=lambda d:d.score),regime,tuple(details),alt)
    except (TypeError,ValueError,KeyError,OverflowError,ZeroDivisionError):
        return stop("invalid_signal")

class Shadow:
    """At most one paper observation per symbol in flight; never sends orders."""
    def __init__(self):
        self.pending={}
    def update(self, rows, evaluations, stamp):
        completed=[]
        for sym,(start,side,entry,cost,strategy) in list(self.pending.items()):
            age=stamp-start
            if age<30000:continue
            self.pending.pop(sym)
            b=rows.get(sym,{}).get("book")
            if age>45000 or not b or not 0<=stamp-b.stamp<=3000:
                completed.append((start,stamp,sym,strategy,side,None,"missing_exit"));continue
            exit_price=b.bid if side=="LONG" else b.ask
            # Conservative: executable quote-to-quote return minus full
            # stressed cost (includes spread again); no fills are assumed.
            net=(1 if side=="LONG" else -1)*(exit_price/entry-1)-cost
            completed.append((start,stamp,sym,strategy,side,net,"observed"))
        for sym,e in evaluations.items():
            b=rows[sym].get("book")
            if e.alternative and b and sym not in self.pending and len(self.pending)<24:
                d=e.alternative
                self.pending[sym]=(stamp,d.side,b.ask if d.side=="LONG" else b.bid,d.stressed_cost,d.strategy)
        return completed
