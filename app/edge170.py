"""Active Demo economics. All inputs are available as of the decision."""
from collections import defaultdict,deque
from statistics import median
from math import isfinite
from decimal import Decimal as D
import os

def contexts(history,stamp):
    # Broad book midpoints, sampled once per second; no synthetic interpolation.
    if not history or not 0<=stamp/1000-history[-1][0]<=9:return {}
    last=sum(history[-1][1:])/2
    result={}
    for seconds in (60,300,900):
        cutoff=stamp/1000-seconds
        if history[0][0]>cutoff+5:continue
        for t,b,a in reversed(history):
            if t<=cutoff+5:
                if t>=cutoff-10:result[str(seconds)]=last/((a+b)/2)-1
                break
    return result

def assess(r,d,stats=None):
    sign=1 if d.side=="LONG" else -1
    trend=r.get("trend",{});btc=r.get("btc",{})
    aligned=sum(sign*x>.0004 for x in trend.values())
    opposed=sum(sign*x<-.0004 for x in trend.values())
    market=sign*r.get("breadth",0)
    history=(stats or {}).get((d.strategy,sign),{})
    n=history.get("n",0)
    # Observed displacement is an upper bound on the continuation proxy.
    # Shrink toward observed net returns when reliable experience is available.
    projected=d.gross_move*min(1.,.70+.10*aligned-.12*opposed+.05*market)
    weight=min(.5,n/100)
    cost=float(d.stressed_cost)
    edge=(1-weight)*(projected-cost)+weight*history.get("mean",0.)
    reason="pass"
    book=r.get("book")
    if not book or min(book.bid_qty*book.bid,book.ask_qty*book.ask)<150:reason="thin_book"
    elif sign*btc.get("300",0)<-.004 and market<-.35:reason="btc_market_conflict"
    elif opposed>=2 and d.strategy!="mean_reversion":reason="multi_timeframe_conflict"
    elif d.strategy=="breakout" and (sign*r["flow"]<=0 or sign*r["depth"]<=0):reason="unconfirmed_breakout"
    elif not isfinite(edge) or edge<=.0002 or projected<=cost:reason="net_edge_insufficient"
    return dict(reason=reason,edge=edge,projected=projected,cost=cost,trend=trend,btc=btc,
                breadth=r.get("breadth"),observations=n,coverage=history.get("coverage"))

def plan(t,r,d,stats):
    from . import demo110 as b
    info=assess(r,d,stats)
    b.require(info["reason"]=="pass",info["reason"])
    rates=t["commission_rates"];book=r["book"]
    px=D(t["price"]);qty=D(t["qty"]);direction=t["direction"]
    t.update(economics=info,entry_type="FOK")
    if (os.getenv("BQA_DEMO_GTX_ENTRY")=="1" and t["gtx_supported"] and rates["maker"] is not None
        and D(rates["maker"])<D(rates["taker"]) and d.strategy not in ("breakout","momentum")
        and 0<=b.now()-book.stamp<=750 and book.ask>book.bid):
        passive=D(str(book.bid if direction>0 else book.ask))
        if (direction*(px-passive)>=0 and direction*(passive-D(t["stop"]))>0
            and D(10)<=passive*qty/t["leverage"]<=min(D(100),D(t["reserved"]))):
            t.update(entry_type="GTX",price=b.fmt(passive),margin=b.fmt(passive*qty/t["leverage"]))
    entry=D(t["price"])
    fee=max(b.FEE_FLOOR,D(rates["taker"]))
    fee_in=D(rates["maker"]) if t["entry_type"]=="GTX" else fee
    minimum=fee_in+fee+2*b.SLIP+D(t["funding_estimate"])
    info.update(minimum=float(minimum),fee_goal=float((fee_in+fee)/D(".1")),
                projected_net_usdt=float(entry*qty)*info["edge"])
    b.require(direction*(D(t["target"])/entry-1)>minimum,"target_below_cost")

class Shadow:
    """Deduplicated forward observations. No simulated fills or future labels."""
    def __init__(self):
        self.waiting={}
        self.results=defaultdict(lambda:deque(maxlen=500))
        self.report=[]
    def step(self,stamp,rows,ideas):
        for key,(start,mid,cost,gate) in list(self.waiting.items()):
            sym,name,sign,horizon=key
            age=stamp-start-horizon*1000
            if age<0:continue
            book=rows.get(sym,{}).get("book")
            if book and 0<=stamp-book.stamp<=1500 and age<=2000:
                self.results[name,sign,horizon,gate].append(sign*(book.mid/mid-1)-cost)
            elif age<=2000:continue
            del self.waiting[key]
        for sym,d in ideas:
            r=rows[sym];book=r.get("book")
            if not book:continue
            gate=assess(r,d)["reason"]
            for h in (60,180,300):
                self.waiting.setdefault((sym,d.strategy,1 if d.side=="LONG" else -1,h),(stamp,book.mid,d.stressed_cost,gate))
        self.report=[dict(strategy=k[0],direction=k[1],seconds=k[2],gate=k[3],n=len(v),
                      mean=sum(v)/len(v),positive=sum(x>0 for x in v)/len(v)) for k,v in self.results.items()]
