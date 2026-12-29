"""Bounded post-only entry. Never repost after an ambiguous write."""
from . import demo110 as b
from fastapi import HTTPException
from . import fill161

def resolve(pair,t):
    key=dict(symbol=t["symbol"],origClientOrderId=t["id"])
    def read():
        result=b.signed(pair,"GET",b.ORDER,**key)
        b.require(result.get("clientOrderId")==t["id"] and result.get("symbol")==t["symbol"]
            and result.get("side")==t["side"] and result.get("type")=="LIMIT"
            and result.get("timeInForce")=="GTX" and result.get("reduceOnly") is False
            and b.num(result["origQty"])==b.num(t["qty"]) and b.num(result["price"])==b.num(t["price"]),"GTX identity")
        return result
    r=read()
    if r.get("status") in ("NEW","PARTIALLY_FILLED"):
        b.signed(pair,"DELETE",b.ORDER,**key)
        r=read()
    b.require(r.get("status") in b.old.TERMINAL,"GTX unresolved")
    return r

def submit(engine,pair,t):
    try:
        b.signed(pair,"POST",b.ORDER,symbol=t["symbol"],side=t["side"],type="LIMIT",timeInForce="GTX",
            price=t["price"],quantity=t["qty"],newClientOrderId=t["id"],newOrderRespType="ACK")
        t["response_ms"]=b.now()
        t["recovery_reason"]="gtx_ack"
        engine.stop_entries.wait(.25)
    except HTTPException as exc:
        if "(Binance code -5022)" in str(exc.detail):
            b.save(t,"done","GTX rejected without fill")
            return
        t["recovery_reason"]="gtx_transport"
    b.save(t,"pending","Сверка GTX")
    decoded=engine.lookup_entry(pair,t)
    if decoded[0] and decoded[0]<b.num(t["qty"]):
        t["original_qty"]=t["qty"]
        t["qty"]=b.fmt(decoded[0])
        t["partial_entry"]=True
    engine.accept_fill(pair,t,decoded)
