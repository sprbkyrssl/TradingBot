"""Pure position policy and measured fee efficiency. No order/network access."""
from decimal import Decimal as D
from math import isfinite
from statistics import median

FEE_SHARE=D(".10")
VERSION="1.8.0"
HORIZONS=(10,30,60,180,300)

def sizing(strength):
    # Upper bounds, never a minimum or probability calibration.
    return next((D(m),l) for s,m,l in ((96,100,50),(90,75,25),(80,50,15),(70,25,10),(0,15,5)) if strength>=s)

def volatility(row,stamp):
    """Robust observed one-second absolute returns; unavailable is None."""
    try:
        pts=[]
        for t,b,a in row["samples"]:
            if not all(isfinite(x) for x in (t,b,a)) or not 0<b<=a or not 0<=stamp/1000-t<=30:
                continue
            if pts and not 0<t-pts[-1][0]<=3:pts=[]
            pts.append((t,(b+a)/2))
        if len(pts)<5 or stamp/1000-pts[-1][0]>3:return None
        return D(str(median(abs(y[1]/x[1]-1) for x,y in zip(pts,pts[1:]))))
    except (TypeError,ValueError,KeyError,ArithmeticError):return None

def stop_distance(gross,spread,vol):
    # Never widen an existing stop; only choose initial distance.
    return min(D(".006"),max(D(".0015"),gross/2,spread*3,(vol or D(0))*6))

def target_distance(gross,stop,cost,fee):
    # Fee-share target, not promised profit or a reason to defer a safety exit.
    return max(gross,stop*(D("1.8") if gross>2*cost else D("1.5")),cost+D(".0005"),min(D(".025"),2*fee/FEE_SHARE))

def fee_metrics(rows):
    fees=D(0);movement=D(0);count=0;hit=0;unknown=0
    for t in rows:
        if t.get("net") is None:continue
        if "gross_pnl" not in t or "fees" not in t:
            unknown+=1;continue
        f=abs(D(t["fees"]));g=abs(D(t["gross_pnl"]))
        fees+=f;movement+=g;count+=1
        if g and f/g<=FEE_SHARE:hit+=1
    return dict(fees=str(fees),absolute_gross=str(movement),ratio=float(fees/movement*100) if movement else None,
                target=10,count=count,met=hit,unknown=unknown)

def quote_pnl(t,row,stamp):
    if not row or not row.get("book"):return None
    book=row["book"]
    if not 0<=stamp-book.stamp<=3000:return None
    price=D(str(book.bid if t["direction"]==1 else book.ask))
    if not price.is_finite() or price<=0:return None
    entry=D(t["entry"]);qty=D(t.get("filled",t["qty"]))
    gross=t["direction"]*(price-entry)*qty
    rates=t.get("commission_rates") or {}
    rate=D(rates.get("taker",t.get("taker_fee",".0005")))
    fees=(entry+price)*qty*rate
    # Actual entry and executable exit already price the spread. Keep
    # the stressed cost for admission and reserve, not double charging here.
    cost=max(entry,price)*qty*D(t["cost"])
    if t.get("engine_version")==VERSION:
        funding=abs(D(t.get("funding_estimate","0")))
        cost=fees+price*qty*(D(".0005")+funding)
    return gross,gross-cost,fees

def exit_reason(t,stamp,pnl,opposed_seconds):
    """Never override exchange SL/TP or account emergency controls."""
    if stamp>=t["expires"]:return "position_hard_timeout"
    if pnl is None:return None
    gross,net,fee=pnl;age=(stamp-t["opened"])/1000
    peak=D(t.get("mfe_net","0"))
    # Initial hold only applies to discretionary exits, never to safety.
    if age>=20 and opposed_seconds>=3:return "confirmed_signal_reversal"
    if age>=20 and gross>0 and fee<=gross*FEE_SHARE and net>0:return "fee_efficient_profit"
    if (t.get("engine_version")==VERSION and t.get("gtx_supported") and age>=30
        and net>=max(D(".08"),fee) and peak>net and peak-net>=peak*D(".20")
        and (t.get("commission_rates") or {}).get("maker") is not None
        and D(t["commission_rates"]["maker"])<D(t["commission_rates"]["taker"])):return "passive_profit"
    if peak>0 and net>0 and peak-net>=max(D(".03"),peak*D(".35")):
        return "adaptive_profit_trailing"
    if peak>=max(D(".03"),fee) and net<=0:return "adaptive_break_even"
    if age>=t.get("soft_hold",60) and opposed_seconds>=(2 if t.get("engine_version")==VERSION else 1):return "soft_timeout_signal_weak"
    return None
