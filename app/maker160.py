"""Managed passive *exits* only. Exchange protection stays in place."""
from decimal import Decimal as D
from fastapi import HTTPException
from . import demo110 as base

def eligible(t,reason,row,stamp):
    rates=t.get("commission_rates") or {}
    book=(row or {}).get("book")
    return bool(reason in ("fee_efficient_profit","passive_profit") and t.get("profile")=="active"
                and t.get("gtx_supported") and not t.get("maker_id")
                and rates.get("maker") is not None and D(rates["maker"])<D(rates["taker"])
                and book and book.symbol==t["symbol"] and 0<=stamp-book.stamp<=1000
                and 0<book.bid<book.ask and stamp+5000<t["expires"])

def owned(order,active):
    return any(t.get("state")=="maker_pending" and t.get("maker_id")
               and order.get("clientOrderId")==t["maker_id"] and order.get("symbol")==t["symbol"]
               and order.get("side")==t["reverse"] and order.get("reduceOnly") is True
               and order.get("type")=="LIMIT" and order.get("timeInForce")=="GTX"
               for t in active)

def submit(engine,pair,t,amount,book):
    base.require(t["state"]=="protected" and not t.get("maker_id") and not t.get("exit_id")
                 and amount==t["direction"]*D(t["filled"]),"Maker position mismatch")
    price=D(str(book.ask if amount>0 else book.bid))
    t.update(maker_id=t["id"]+"mx",maker_price=base.fmt(price),maker_started=base.now())
    base.save(t,"maker_pending","Passive reduce-only exit")
    try:
        result=base.signed(pair,"POST",base.ORDER,symbol=t["symbol"],side=t["reverse"],
            type="LIMIT",timeInForce="GTX",price=t["maker_price"],quantity=t["filled"],
            reduceOnly="true",newClientOrderId=t["maker_id"],newOrderRespType="ACK")
    except HTTPException as exc:
        if exc.status_code==502 and "(Binance code -5022)" in str(exc.detail):
            t["maker_result"]="POST_ONLY_REJECTED"
            base.save(t,"protected","Post-only rejected")
            return engine.close_position(pair,t,amount,"maker_rejected_fallback")
        raise
    base.require(result.get("clientOrderId")==t["maker_id"],"Maker ACK mismatch")
    if result.get("status")=="NEW":engine.stop_entries.wait(.4)
    resolve(engine,pair,t)

def resolve(engine,pair,t):
    """After restart/timeout, query the journaled ID. Never resubmit GTX."""
    key=dict(symbol=t["symbol"],origClientOrderId=t["maker_id"])
    def query():
        result=base.signed(pair,"GET",base.ORDER,**key)
        base.require(result.get("clientOrderId")==t["maker_id"] and result.get("symbol")==t["symbol"]
                     and result.get("side")==t["reverse"] and result.get("reduceOnly") is True
                     and result.get("timeInForce")=="GTX" and result.get("type")=="LIMIT"
                     and base.num(result["origQty"])==D(t["filled"]),"Maker identity mismatch")
        return result
    result=query()
    if result["status"] in ("NEW","PARTIALLY_FILLED"):
        base.signed(pair,"DELETE",base.ORDER,**key)
        result=query()
    base.require(result["status"] in base.old.TERMINAL,"Maker outcome unresolved")
    filled=base.num(result["executedQty"])
    base.require(0<=filled<=D(t["filled"]),"Invalid maker fill")
    t.update(maker_result=result["status"],maker_filled=base.fmt(filled),maker_ack=base.now())
    base.save(t,"maker_pending","Maker terminal, verifying position")
    residual=base.snapshot(pair)["positions"].get(t["symbol"],{}).get("amount",D(0))
    if not residual:
        t["exit_reason"]="maker_profit" if filled==D(t["filled"]) else "concurrent_exchange_exit"
        base.save(t,"closing","Flat, awaiting fill reconciliation")
        return
    base.require(residual==t["direction"]*(D(t["filled"])-filled),"Maker residual mismatch")
    t["remaining"]=base.fmt(abs(residual))
    engine.close_position(pair,t,residual,"maker_partial_fallback" if filled else "maker_unfilled_fallback")
