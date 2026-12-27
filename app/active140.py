"""Demo-only experimental signal selection. No orders, network or learning claims."""
from math import isfinite
from . import intelligence130
from .strategies50 import Decision

EXPERIMENTAL = frozenset(("active", "research"))

def evaluate(row, profile, stamp, fee, slippage, funding=None):
    if profile not in EXPERIMENTAL:
        return intelligence130.evaluate(row, profile, stamp, fee, slippage, funding)
    def hold(reason, cost=0., details=()):
        return intelligence130.Evaluation(Decision("HOLD","",0.,0.,cost,reason,cost,0.),"experimental",tuple(details))
    if not row or not row.get("book"): return hold("stale_book")
    if not row.get("mark"): return hold("stale_mark")
    try:
        b=row["book"]; now=stamp/1000
        if not 0<=stamp-b.stamp<=3000: return hold("stale_book")
        if not 0<=stamp-int(row["mark"]["time"])<=9000: return hold("stale_mark")
        spread=(b.ask-b.bid)/b.mid
        fund=abs(float(row["mark"]["lastFundingRate"] if funding is None else funding))
        fee,slippage=float(fee),float(slippage)
        if not all(isfinite(x) for x in (spread,fund,fee,slippage)) or min(spread,fee,slippage)<0: return hold("invalid_cost")
        cost=spread+2*1.25*(fee+slippage)+fund
        if spread>.001: return hold("wide_spread",cost)
        if cost>.01: return hold("high_cost",cost)
        depth,flow=row.get("depth"),row.get("flow")
        if any(x is None or not isfinite(x) or abs(x)>1 for x in (depth,flow)): return hold("warming_flow",cost)
        pts=[]
        for t,bid,ask in row["samples"]:
            if not all(isfinite(x) for x in (t,bid,ask)) or not 0<bid<=ask or t>now: return hold("invalid_price",cost)
            if pts and t<=pts[-1][0]: return hold("invalid_price",cost)
            if pts and t-pts[-1][0]>3: pts=[]
            if t>=now-32: pts.append((t,(bid+ask)/2))
        if len(pts)<4 or now-pts[-1][0]>3: return hold("warming_price",cost)
        end,mid=pts[-1]; recent=mid/pts[-3][1]-1
        moves=[]
        for h in (3,6,15,30):
            w=[(t,p) for t,p in pts if end-h<=t<=end]
            if len(w)>=max(3,int(h*.45)) and end-w[0][0]>=h*.65:
                moves.append((h,mid/w[0][1]-1))
        if not moves: return hold("warming_price",cost)
        direction=1 if recent>0 else -1
        confirmed=[(h,m) for h,m in moves if direction*m>=.00012]
        if not confirmed or direction*recent<=0: return hold("no_momentum",cost)
        if any(direction*m<-.00025 for _,m in moves) or direction*depth<-.12 or direction*flow<-.12:
            return hold("flow_conflict",cost)
        if max(direction*depth,direction*flow)<.15: return hold("flow_conflict",cost)
        h,move=max(confirmed,key=lambda x:abs(x[1]))
        score=min(100, 35+25*min(1,abs(move)/.0008)+20*max(0,direction*depth)+20*max(0,direction*flow))
        side="LONG" if direction==1 else "SHORT"
        gross=min(.025,abs(move))
        reason="experimental_signal" if score >= (60 if profile=="active" else 55) else "weak_score"
        details=(dict(strategy="scalping",horizon=h,side=side,gross=gross,cost=cost,net=gross-cost,score=round(score,1),depth=depth,flow=flow,spread=spread,reason=reason),)
        if reason!="experimental_signal": return hold(reason,cost,details)
        d=Decision(side,"scalping",score/100,gross,cost,reason,cost,gross-cost)
        return intelligence130.Evaluation(d,"experimental",details)
    except (ValueError,TypeError,KeyError,ArithmeticError):
        return hold("invalid_signal")
