"""Strict, offline decoding. Never store the raw signed response."""
from decimal import Decimal, InvalidOperation

class Incomplete(ValueError):
    pass

def field(row,key):
    if not isinstance(row,dict) or row.get(key) in (None,""):
        raise Incomplete(key)
    return row[key]

def amount(row,key):
    try:
        v=Decimal(str(field(row,key)))
        if v.is_finite() and 0<=v<=Decimal("1e22"):return v
    except InvalidOperation:pass
    raise Incomplete(key)

def decode(t,row):
    if not isinstance(row,dict):raise Incomplete("response")
    for k,expected in (("clientOrderId",t["id"]),("symbol",t["symbol"]),("side",t["side"]),("type","LIMIT")):
        if (k=="clientOrderId" or k in row) and field(row,k)!=expected:raise Incomplete(k)
    status=field(row,"status")
    if status not in ("FILLED","EXPIRED","CANCELED","REJECTED","EXPIRED_IN_MATCH"):raise Incomplete("status")
    qty=amount(row,"executedQty")
    if not qty:
        if status=="FILLED":raise Incomplete("executedQty")
        return qty,None,None
    oid=str(field(row,"orderId"))
    if not oid.isdecimal() or int(oid)<=0:raise Incomplete("orderId")
    price=amount(row,"avgPrice")
    if not price:raise Incomplete("avgPrice")
    return qty,price,oid

def valid_guard(t,row,suffix):
    kind="STOP_MARKET" if suffix=="stop" else "TAKE_PROFIT_MARKET"
    try:
        return (row.get("clientAlgoId")==t["id"]+suffix and row.get("symbol")==t["symbol"]
            and row.get("algoStatus")=="NEW" and row.get("side")==t["reverse"]
            and row.get("orderType",row.get("type"))==kind and row.get("reduceOnly") in (True,"true")
            and row.get("workingType")=="MARK_PRICE" and amount(row,"quantity")==Decimal(t["filled"])
            and amount(row,"triggerPrice")==Decimal(t[suffix]))
    except (Incomplete,AttributeError):return False

def verified(t,orders):
    return all(any(valid_guard(t,o,k) for o in orders) for k in ("stop","target"))
