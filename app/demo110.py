"""Dedicated Binance Demo execution (v1.1). Never sends an order to live Binance.

SQLite intent journal is written before order I/O. Unknown responses block new
entries until reconciliation; the account must be dedicated, one-way, USDT only.
Signal strength is a heuristic, not a calibrated probability.
"""
from __future__ import annotations

from . import fill161
from collections import Counter, defaultdict, deque
from contextlib import closing, contextmanager
from decimal import Decimal as D, ROUND_FLOOR, ROUND_CEILING
import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from . import testnet as demo, execution as old, strategies50, position150
from .history import connect

CAP, RESERVE, WORK = D(1000), D(200), D(800)
LOSS, TRADE_RISK = D(500), D(5)
MIN_MARGIN, MAX_MARGIN = D(10), D(100)
SLIP, FEE_FLOOR = D(".0005"), D(".0005")
HOST = "demo-fapi.binance.com"
ORDER, ALGO, ALGOS = old.ORDER, old.ALGO, old.OPEN
REGULAR = "/fapi/v1/openOrders"
CONFIG = old.CONFIG
LEVERAGE, MARGIN = "/fapi/v1/leverage", "/fapi/v1/marginType"
BRACKET, COMMISSION = "/fapi/v1/leverageBracket", "/fapi/v1/commissionRate"
INCOME, TRADES = "/fapi/v1/income", "/fapi/v1/userTrades"
MULTI = "/fapi/v1/multiAssetsMargin"
GET_LIST = {ALGOS, REGULAR, CONFIG, BRACKET, INCOME, TRADES}
ALLOWED = {("GET", p) for p in GET_LIST | {ORDER, ALGO, demo.ACCOUNT, demo.MODE, MULTI, COMMISSION}} | {
    ("POST", ORDER), ("DELETE", ORDER), ("POST", ALGO), ("DELETE", ALGO),
    ("POST", LEVERAGE), ("POST", MARGIN)}
COST_TYPES = {"REALIZED_PNL", "COMMISSION", "FUNDING_FEE"}
log = logging.getLogger("demo110")


def now():
    return time.time_ns() // 1_000_000


def num(value):
    return demo.num(value)


def fmt(value):
    return format(value, "f")


def require(condition, reason):
    if not condition:
        raise HTTPException(409, reason)


request_ms={}

def signed(pair, method, path, **params):
    require(demo.HOST == HOST and (method, path) in ALLOWED, "Demo-only endpoint denied")
    demo.require_on()
    opening_gtx=path==ORDER and method=="POST" and params.get("timeInForce")=="GTX" and "reduceOnly" not in params
    cancel_gtx=path==ORDER and method=="DELETE" and not params.get("origClientOrderId","").endswith("mx")
    if opening_gtx or cancel_gtx:
        cid=params.get("newClientOrderId" if opening_gtx else "origClientOrderId")
        own=next((x for x in trades() if x["id"]==cid and x["state"]=="pending" and x.get("entry_type")=="GTX"
                  and x["symbol"]==params.get("symbol") and cid.startswith("bqa11")),None)
        require(own and (not opening_gtx or (params.get("type")=="LIMIT" and params.get("side")==own["side"]
            and params.get("quantity")==own["qty"] and params.get("price")==own["price"])),"Unowned passive entry")
    if method=="DELETE" and path==ORDER and not cancel_gtx:
        require(set(params)=={"symbol","origClientOrderId"} and params["origClientOrderId"].startswith("bqa11") and params["origClientOrderId"].endswith("mx"),"Only owned maker cancellation")
    if method=="POST" and path==ORDER:
        require(opening_gtx or params.get("type")=="LIMIT" and params.get("timeInForce")=="FOK" or
                params.get("type")=="LIMIT" and params.get("timeInForce")=="GTX" and params.get("reduceOnly")=="true" and params.get("newClientOrderId","").startswith("bqa11") and params.get("newClientOrderId","").endswith("mx") or
                params.get("type")=="MARKET" and params.get("reduceOnly")=="true","Invalid Demo order type")
    if method=="POST" and path==ALGO:
        require(params.get("reduceOnly")=="true" and params.get("type") in ("STOP_MARKET","TAKE_PROFIT_MARKET"),"Invalid protection")
    if method=="POST" and path==LEVERAGE:
        require(type(params.get("leverage")) is int and 5<=params["leverage"]<=50,"Leverage outside cap")
    if method=="POST" and path==MARGIN:
        require(params.get("marginType")=="ISOLATED","Cross margin denied")
    started=time.monotonic()
    try:return demo._send(method, path, pair, params, expect_list=path in GET_LIST)
    finally:request_ms[method+" "+path]=round((time.monotonic()-started)*1000)


def public(path, **params):
    require(path in ("exchangeInfo", "ticker/bookTicker", "premiumIndex"), "Invalid public endpoint")
    try:
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=12) as client:
            result = client.get("https://" + HOST + "/fapi/v1/" + path, params=params)
            result.raise_for_status()
            return result.json()
    except (ValueError, httpx.HTTPError) as exc:
        status = 429 if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (418,429) else 502
        raise HTTPException(status, "Demo market unavailable") from None


def schema(db):
    db.execute("CREATE TABLE IF NOT EXISTS demo110_state(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS demo110_trades(id TEXT PRIMARY KEY, symbol TEXT NOT NULL, opened INTEGER NOT NULL, payload TEXT NOT NULL)")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS demo110_active_symbol ON demo110_trades(symbol) WHERE json_extract(payload,'$.state') != 'done'")


def state():
    with closing(connect()) as db:
        schema(db)
        row = db.execute("SELECT payload FROM demo110_state WHERE id=1").fetchone()
        return json.loads(row[0]) if row else None


def put_state(value):
    with closing(connect()) as db, db:
        schema(db)
        db.execute("INSERT OR REPLACE INTO demo110_state VALUES(1,?)", (json.dumps(value),))


def trades(active=True, limit=None):
    with closing(connect()) as db:
        schema(db)
        sql = "SELECT payload FROM demo110_trades"
        if active:
            sql += " WHERE json_extract(payload,'$.state') != 'done'"
        sql += " ORDER BY opened DESC"
        if limit:
            sql += " LIMIT " + str(int(limit))
        return [json.loads(x[0]) for x in db.execute(sql)]


def save(t, status, note, create=False):
    t.update(state=status, note=note, updated=now())
    with closing(connect()) as db, db:
        schema(db)
        if create:
            db.execute("INSERT INTO demo110_trades VALUES(?,?,?,?)", (t["id"],t["symbol"],t["opened"],json.dumps(t)))
        else:
            db.execute("UPDATE demo110_trades SET payload=? WHERE id=?", (json.dumps(t),t["id"]))


def engaged():
    s = state()
    return bool(s and s["mode"] in ("running", "closing")) or bool(trades())


@contextmanager
def process_lock():
    import fcntl
    db_path=Path(os.getenv("BQA_DB","data/forecasts.sqlite")).resolve()
    db_path.parent.mkdir(parents=True,exist_ok=True)
    with open(str(db_path)+".demo110.lock","a") as fd:
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise HTTPException(409,"Другой процесс сверяет Demo") from None
        try:
            yield
        finally:
            fcntl.flock(fd,fcntl.LOCK_UN)


def identity(pair):
    return hashlib.sha256(pair[0].encode()).hexdigest()


def universe(payload):
    result = {}
    for c in payload["symbols"]:
        if (c.get("contractType"), c.get("quoteAsset"), c.get("marginAsset"), c.get("status")) == (
            "PERPETUAL", "USDT", "USDT", "TRADING") and c.get("symbol","").endswith("USDT"):
            result[c["symbol"]] = c
    require(0 < len(result) <= 3000, "Invalid Demo universe")
    return result


def snapshot(pair):
    a = signed(pair, "GET", demo.ACCOUNT)
    asset = next(x for x in a["assets"] if x["asset"] == "USDT")
    equity, available = num(asset["marginBalance"]), num(asset["availableBalance"])
    wallet = num(asset["walletBalance"])
    positions = {}
    margin = D(0)
    for p in a["positions"]:
        amount = num(p["positionAmt"])
        if not amount:
            continue
        require(p["positionSide"] == "BOTH" and p["symbol"] not in positions, "Hedge/duplicate position")
        initial = num(p["initialMargin"])
        isolated = num(p["isolatedWallet"])
        require(initial >= 0 and isolated >= 0, "Invalid position margin")
        margin += max(initial, isolated)
        positions[p["symbol"]] = dict(amount=amount, 
                                       pnl=num(p["unrealizedProfit"]), margin=max(initial, isolated))
    orders = num(a["totalOpenOrderInitialMargin"])
    require(orders >= 0 and margin >= 0, "Invalid margin")
    return dict(equity=equity, wallet=wallet, available=available, positions=positions,
                margin=margin, orders=orders, at=now())


def budget(s, snap, active):
    """Never increase 1000 allocation by gains; losses shrink working budget."""
    equity = CAP + snap["equity"] - num(s["baseline"])
    ceiling = max(D(0), min(CAP, equity))
    used = max(snap["margin"], sum((num(t["reserved"]) for t in active), D(0))) + snap["orders"]
    room = min(WORK, max(D(0), ceiling - RESERVE)) - used
    return equity, used, max(D(0), min(room, snap["available"] - RESERVE))


def choose_leverage(strength, stop, maintenance, cost):
    base = 50 if strength >= 95 else 40 if strength >= 85 else 30 if strength >= 75 else 20 if strength >= 65 else 10
    # Keep a substantial buffer to estimated liquidation; not a guarantee.
    for lev in (50,40,30,25,20,15,10,5):
        if lev <= base and D(1)/lev > maintenance + 3*stop + 2*cost:
            return lev
    return 0


def decision(samples, stamp, fee, funding):
    # Use old four strategies without changing the research engine.
    cost_fee = float(fee + abs(funding)/2)
    d = strategies50.evaluate(samples, stamp, fee=cost_fee, slippage=float(SLIP),
                             max_spread=.001, edge_buffer=.0004, max_age=8,
                             sample_period=10, stress_multiplier=1.25)
    if d.side != "HOLD" or d.reason not in ("no_signal", "cost_buffer", "stress_cost_buffer"):
        return d
    # Fifth strategy: short-horizon continuation with 4 consecutive mid moves;
    # same cost gate and no override of conflicting/stale/wide-spread signals.
    if len(samples) < 12:
        return d
    recent = list(samples)[-5:]
    if any(not 0 < b[0]-a[0] <= 25 for a,b in zip(recent,recent[1:])) or stamp-recent[-1][0]>8:
        return d
    mids = [(b+a)/2 for _,b,a in recent]
    moves = [b/a-1 for a,b in zip(mids,mids[1:])]
    gross = abs(mids[-1]/mids[0]-1)
    if (all(x>0 for x in moves) or all(x<0 for x in moves)) and gross>d.stressed_cost+.0004:
        return strategies50.Decision("LONG" if moves[0]>0 else "SHORT", "scalping",
                                    gross-d.stressed_cost,gross,d.cost,"candidate",d.stressed_cost,gross-d.stressed_cost)
    return d


def make_plan(symbol, c, quote, mark, d, fee, funding, room, maintenance, max_lev, max_notional, *, experimental=False, management=None):
    """Decimal quantity, price and position risk; no upward rounding of size."""
    fs = {f["filterType"]: f for f in c["filters"]}
    p, lot, market = fs["PRICE_FILTER"], fs["LOT_SIZE"], fs["MARKET_LOT_SIZE"]
    tick, step = num(p["tickSize"]), num(lot["stepSize"])
    require(min(tick,step)>0, "Invalid filters")
    require({"LIMIT","MARKET","STOP_MARKET","TAKE_PROFIT_MARKET"}.issubset(c["orderTypes"]) and "FOK" in c["timeInForce"], "Unsupported contract order types")
    bid, ask = num(quote["bidPrice"]), num(quote["askPrice"])
    ref = num(mark["markPrice"])
    require(quote.get("symbol")==symbol and mark.get("symbol")==symbol and 0<bid<=ask and ref>0 and (ask-bid)/ref<=D(".001") and abs(now()-int(mark["time"]))<=15000 and abs(now()-int(quote["time"]))<=8000,"Stale price")
    direction = 1 if d.side=="LONG" else -1
    edge, cost = num(d.score), max(num(d.stressed_cost), 2*(fee+SLIP)+abs(funding))
    gross = min(D(".025"),num(d.gross_move))
    require(d.side in ("LONG","SHORT"),"No directional signal")
    if experimental:
        require(d.reason=="experimental_signal" and (d.strategy=="scalping" or management and management.get("profile")=="active" and d.strategy in ("momentum","trend","breakout","mean_reversion","order_flow")) and D(".55")<=edge<=1 and gross>0 and D(0)<cost<=D(".01"),"Invalid experimental signal")
        strength=int(edge*100)
    else:
        require(gross>cost+D(".0004") and edge>0,"Insufficient net edge")
        strength = min(100, int(55+40*min(D(1),edge/(cost*2))))
    stop_move = max(D(".0015"),min(D(".006"),gross/2))
    target_move = max(gross,stop_move*D("1.5"),cost+D(".0005"))
    if management is not None:
        stop_move=position150.stop_distance(gross,(ask-bid)/ref,management.get("volatility"))
        target_move=position150.target_distance(gross,stop_move,cost,fee)
    lev = choose_leverage(strength,stop_move,maintenance,cost)
    margin_limit,leverage_limit=position150.sizing(strength)
    if management is not None and experimental:
        # Unproven expense edge cannot justify high leverage. Larger margin
        # is still possible, subject to stop risk and available allocation.
        if gross<=cost or management.get("volatility") is None:leverage_limit=5
        if management.get("profile")=="research":margin_limit=min(margin_limit,D("12.5"));leverage_limit=5
        lev=min(lev,max_lev,leverage_limit)
    else:
        lev = min(lev,max_lev,5 if experimental else 50)
    trial=bool(management and management.get("trial180"))
    if trial:lev=min(lev,10 if management.get("proven") else 5)
    risk=D(1) if trial else TRADE_RISK
    require(lev>=5,"Liquidation buffer / leverage")
    price = ((ask*(1+SLIP) if direction==1 else bid*(1-SLIP))/tick).to_integral_value(
        ROUND_FLOOR if direction==1 else ROUND_CEILING)*tick
    # Sacrifice limit aggressiveness before rejecting an infeasible stop.
    # Never cross beyond the original limit or widen the stop fraction.
    if trial:
        safe_ref=ref*(1-direction*D(".0005"))
        boundary=((safe_ref/tick).to_integral_value(ROUND_CEILING if direction==1 else ROUND_FLOOR)-direction)*tick
        cap=(boundary/(1-direction*stop_move)/tick).to_integral_value(ROUND_FLOOR if direction==1 else ROUND_CEILING)*tick
        price=min(price,cap) if direction==1 else max(price,cap)
        require(direction*(price-(ask if direction==1 else bid))>=0,"stop_tick_outside_risk")
    stop = (price*(1-direction*stop_move)/tick).to_integral_value(
        ROUND_CEILING if direction==1 else ROUND_FLOOR)*tick
    target = (price*(1+direction*target_move)/tick).to_integral_value(
        ROUND_FLOOR if direction==1 else ROUND_CEILING)*tick
    # Mark and limit may straddle a tick. Round TP away from both. A stop
    # adjustment must fit the original leverage and volatility risk envelope.
    if direction*(target-ref)<=0 or direction*(target-price)<=0:
        anchor=max(ref,price) if direction==1 else min(ref,price)
        target=((anchor/tick).to_integral_value(ROUND_FLOOR if direction==1 else ROUND_CEILING)+direction)*tick
    if min(direction*(ref-stop),direction*(price-stop))<=0:
        anchor=min(ref,price) if direction==1 else max(ref,price)
        stop=((anchor/tick).to_integral_value(ROUND_CEILING if direction==1 else ROUND_FLOOR)-direction)*tick
        require(abs(price-stop)<=price*stop_move,"stop_tick_outside_risk")
    require(min(direction*(ref-stop),direction*(target-ref),direction*(target-price),direction*(price-stop))>0,"invalid_trigger_tick")
    require(all(num(p["minPrice"])<=v<=num(p["maxPrice"]) for v in (price,stop,target)),"Price filter")
    if "PERCENT_PRICE" in fs:
        f=fs["PERCENT_PRICE"]
        require(ref*num(f["multiplierDown"])<=price<=ref*num(f["multiplierUp"]),"Price band")
    risk_unit=abs(price-stop)+max(price,ref)*cost
    exposure=max(price,ref,ask)*D("1.005")
    margin_cap=min(MAX_MARGIN,room, D(10)+D(max(0,strength-55))*2)
    if experimental:
        margin_cap=min(margin_limit if management is not None else D("12.5"),room/(1+lev*cost))
    if management is not None:
        margin_cap=min(margin_cap,room/(1+lev*cost))
    if trial:
        margin_cap=min(margin_cap,D(25))
        risk_unit+=exposure*D(".0015")
        lev=min(lev,max(5,int(price*risk/(risk_unit*D("10.2")))))
    qty=(min(margin_cap*lev/exposure,risk/risk_unit,max_notional/exposure,
             num(lot["maxQty"]),num(market["maxQty"]),
             num(quote["askQty"] if direction==1 else quote["bidQty"]))/step).to_integral_value(ROUND_FLOOR)*step
    reserve=qty*exposure/lev+qty*exposure*cost
    require(qty>0 and reserve<=room and qty*price/lev>=MIN_MARGIN and qty*exposure/lev<=MAX_MARGIN,"Margin/quantity below 10 or above cap")
    require(qty>=num(lot["minQty"]) and qty>=num(market["minQty"]) and (not num(market["stepSize"]) or qty%num(market["stepSize"])==0),"Quantity filter")
    require(qty*price>=num(fs["MIN_NOTIONAL"]["notional"]),"Minimum notional")
    duration={"order_flow":120,"scalping":120,"momentum":600,"trend":3600,"breakout":900,"mean_reversion":600}[d.strategy]
    stamp=now()
    return dict(id="bqa11"+uuid4().hex[:22],symbol=symbol,direction=direction,
                side="BUY" if direction==1 else "SELL",reverse="SELL" if direction==1 else "BUY",
                qty=fmt(qty),price=fmt(price),stop=fmt(stop),target=fmt(target),leverage=lev,
                margin=fmt(qty*price/lev),reserved=fmt(reserve),cost=fmt(cost),strength=strength,
                strategy=d.strategy,edge=fmt(gross-cost if experimental else edge),gross=fmt(gross),experimental=experimental,opened=stamp,expires=stamp+duration*1000,
                best="0",gtx_supported="GTX" in c["timeInForce"],risk=fmt(risk),funding_estimate=fmt(abs(funding)),taker_fee=fmt(fee),stop_fraction=fmt(stop_move),target_fraction=fmt(target_move))


class Engine:
    def __init__(self):
        self.lock=threading.RLock()
        self.samples=defaultdict(lambda:deque(maxlen=100))
        self.meta={}
        self.meta_at=0
        self.stats={}
        self.message="Отключено"
        self.retry=0
        self.last_check=0
        self.errors=0
        self.initialized=False
        self.stop_entries=threading.Event()

    def status(self):
        s=state()
        all_rows=trades(False)
        rows=all_rows[:100]
        totals={}
        for t in all_rows:
            if t.get("net") is not None:
                z=totals.setdefault(t["strategy"],dict(count=0,wins=0,net=D(0)))
                pnl=num(t["net"]); z["count"]+=1; z["wins"]+=int(pnl>0); z["net"]+=pnl
        net=sum((z["net"] for z in totals.values()),D(0))
        review={}
        for k in totals:
            series=sorted((t for t in all_rows if t.get("net") is not None and t["strategy"]==k and not t.get("experimental")),key=lambda t:t["opened"])
            if len(series)<40:
                review[k]={"status":"insufficient_samples","n":len(series)}
                continue
            split=len(series)*2//3
            train,holdout=series[:split],series[split:]
            # Candidate threshold fitted on chronological train only. Holdout
            # is diagnostic selection evidence, not authorisation to deploy.
            def mean(rows):
                return sum((num(t["net"]) for t in rows),D(0))/len(rows) if rows else D(0)
            options=[(mean([t for t in train if t["strength"]>=j]),j) for j in (65,75,85,95) if sum(t["strength"]>=j for t in train)>=10]
            if not options:
                review[k]={"status":"insufficient_training"};continue
            _,threshold=max(options)
            selected=[t for t in holdout if t["strength"]>=threshold]
            review[k]={"status":"shadow_only","threshold":threshold,"train_n":len(train),
                       "holdout_n":len(holdout),"selected_n":len(selected),"baseline_mean":fmt(mean(holdout)),
                       "candidate_mean":fmt(mean(selected))}

        return dict(version="1.1.0",host=HOST,real_trading=False,mode=s["mode"] if s else "off",
                    halt=s.get("halt") if s else None,message=self.message,market=self.stats,
                    last_check=self.last_check,retry=self.retry,capital="1000",reserve="200",work="800",
                    allocated=s.get("allocated") if s else None,used=s.get("used") if s else None,
                    trades=rows,active=len(trades()),net=fmt(net),level=1+max(0,int(net//10)),
                    shadow_review=review,strategy_stats={k:{"count":v["count"],"wins":v["wins"],"net":fmt(v["net"])} for k,v in totals.items()})

    def control(self, action):
        if action in ("pause","close"):
            self.stop_entries.set()
        with old.engine.lock, self.lock, process_lock():
            s=state()
            if action in ("pause","close"):
                if s:
                    s["mode"]="closing" if action=="close" else "paused"
                    put_state(s)
                return self.status()
            demo.require_on()
            require(not old.engine.running and not old.engine.flatten and not old.records(),"Сначала остановите прежний Demo-адаптер")
            pair=demo.credentials()
            require(signed(pair,"GET",demo.MODE).get("dualSidePosition") is False,"Нужен One-way")
            require(signed(pair,"GET",MULTI).get("multiAssetsMargin") is False,"Нужен Single-asset USDT")
            snap=snapshot(pair)
            require(not signed(pair,"GET",REGULAR),"Стандартные ордера уже существуют")
            require(not signed(pair,"GET",ALGOS) or bool(trades()),"Условные ордера уже существуют")
            if s:
                require(s["identity"]==identity(pair),"Нужен прежний Demo-ключ")
                require(not s.get("halt"),"Лимит/сверка заблокировали входы; закрытие доступно")
                require(set(snap["positions"])<= {t["symbol"] for t in trades()},"Посторонняя позиция")
            else:
                require(not snap["positions"] and not snap["orders"] and snap["available"]>=CAP,"Нужен отдельный свободный Demo-счёт с 1000 USDT")
                s=dict(identity=identity(pair),baseline=fmt(snap["equity"]),wallet=fmt(snap["wallet"]),
                       started=now(),peak="1000",halt=None,income_since=now(),income_seen=[],income_net="0")
            if s.get("mode")!="running":s["session_started"]=now()
            s.pop("execution_fault",None)
            s["mode"]="running"
            put_state(s)
            self.message="Прогрев котировок"
            self.initialized=True
            self.stop_entries.clear()
            return self.status()

    def close_position(self,pair,t,amount,reason):
        # A persisted close id prevents blind retransmission after timeout.
        if t.get("exit_id"):
            result=signed(pair,"GET",ORDER,symbol=t["symbol"],origClientOrderId=t["exit_id"])
            require(result["status"] in old.TERMINAL,"Закрытие ожидает подтверждения")
            require(result["status"]!="FILLED","Снимок позиции ещё не согласован с выходом")
        t["exit_id"]=t["id"]+"x"+str(t.get("exit_attempt",0))
        t["exit_attempt"]=t.get("exit_attempt",0)+1
        require(t["exit_attempt"]<=5,"Требуется ручная сверка выхода")
        t["exit_reason"]=reason
        save(t,"closing",reason)
        result=signed(pair,"POST",ORDER,symbol=t["symbol"],side=t["reverse"],type="MARKET",
                      quantity=fmt(abs(amount)),reduceOnly="true",newClientOrderId=t["exit_id"],
                      newOrderRespType="RESULT")
        require(result.get("clientOrderId")==t["exit_id"] and result.get("status")=="FILLED","Сверка закрытия")
        t["exit_ack_ms"]=now()
        save(t,"closing",reason)

    def protect(self,pair,t):
        for suffix,kind in (("stop","STOP_MARKET"),("target","TAKE_PROFIT_MARKET")):
            self.entry_stage="protect_"+suffix
            if t.get("engine_version") in ("1.8.0","1.8.1","1.8.2","1.8.3"):
                from .risk180 import mark
                row=self.hub.view().get(t["symbol"])
                issue=mark(t,row,now())
                require(not issue,issue or "mark")
                t[suffix+"_mark"]=row["mark"]["markPrice"]
                t["guard_delay"]=now()-t["submitted_ms"] if suffix=="stop" else t["guard_delay"]
            cid=t["id"]+suffix
            result=signed(pair,"POST",ALGO,symbol=t["symbol"],side=t["reverse"],type=kind,
                          algoType="CONDITIONAL",clientAlgoId=cid,triggerPrice=t[suffix],
                          workingType="MARK_PRICE",quantity=t["qty"],reduceOnly="true")
            for key in ("clientAlgoId","algoStatus"):
                require(key in result,"missing_guard_field:"+key)
            require(result.get("clientAlgoId")==cid and result.get("algoStatus")=="NEW","Защита не подтверждена")
            t[suffix+"_ack_ms"]=now()
            save(t,"protecting","ACK "+suffix)
        if t.get("engine_version") in ("1.6.1","1.7.0","1.8.0","1.8.1","1.8.2","1.8.3"):
            self.entry_stage="verify_guards"
            guards=signed(pair,"GET",ALGOS,symbol=t["symbol"])
            require(fill161.verified(t,guards),"SL/TP verification failed")
            t["verified_ms"]=now()

    def entry_fault(self,t,code):
        t["execution_fault"]=code
        save(t,t["state"],code)
        self.stop_entries.set()
        s=state()
        if s and s.get("mode")=="running":
            s.update(mode="paused",execution_fault=code)
            put_state(s)
        self.message="Пауза после ошибки исполнения: "+code

    def lookup_entry(self,pair,t):
        t["lookup_ms"]=now()
        try:
            if t.get("entry_type")=="GTX":
                from .entry170 import resolve
                r=resolve(pair,t)
            else:r=signed(pair,"GET",ORDER,symbol=t["symbol"],origClientOrderId=t["id"])
            try:return fill161.decode(t,r)
            except fill161.Incomplete as missing:
                if str(missing)!="avgPrice":raise
                # GET confirmed the exact client ID, quantity, order and terminal
                # status. Recover VWAP only from that order's complete executions.
                rows=signed(pair,"GET",TRADES,symbol=t["symbol"],orderId=r["orderId"],limit=1000)
                if not 0<len(rows)<1000 or any(str(x.get("orderId"))!=str(r["orderId"]) or
                    x.get("side")!=t["side"] or x.get("symbol")!=t["symbol"] for x in rows):raise
                total=sum(fill161.amount(x,"qty") for x in rows)
                if not total or total!=num(r["executedQty"]):raise
                value=sum(fill161.amount(x,"qty")*fill161.amount(x,"price") for x in rows)
                return fill161.decode(t,dict(r,avgPrice=value/total))
        except fill161.Incomplete as exc:
            self.entry_fault(t,"lookup:"+str(exc))
            raise HTTPException(409,"Сверка входа: "+str(exc)) from None
        except Exception as exc:
            if "(Binance code -2013)" in str(getattr(exc,"detail","")):
                t["lookup_error"]=-2013
                t["not_found_checks"]=t.get("not_found_checks",0)+1
            self.entry_fault(t,"lookup_unresolved")
            raise

    def enter(self,pair,t):
        if t.get("engine_version") in ("1.8.0","1.8.1","1.8.2","1.8.3"):
            require(not getattr(self,"observe_only",False),"observation_only")
            require(5<=t["leverage"]<=10 and MIN_MARGIN<=num(t["margin"])<=25 and num(t["risk"])<=1,"trial_limits")
            from . import risk180
            require(not risk180.budget(trades(False),now(),risk180.get_limit())["blocked"],"daily_loss_limit")
            require(not self.stop_entries.is_set(),"paused")
        t["submitted_ms"]=now()
        save(t,"pending","Записано намерение входа",create=True)
        if t.get("entry_type")=="GTX":
            from .entry170 import submit
            return submit(self,pair,t)
        try:
            r=signed(pair,"POST",ORDER,symbol=t["symbol"],side=t["side"],type="LIMIT",timeInForce="FOK",
                     price=t["price"],quantity=t["qty"],newClientOrderId=t["id"],newOrderRespType="RESULT")
            t["response_ms"]=now()
            decoded=fill161.decode(t,r)
        except (fill161.Incomplete,HTTPException,TimeoutError) as exc:
            if isinstance(exc,HTTPException) and t.get("engine_version") in ("1.7.0","1.8.0","1.8.1","1.8.2","1.8.3"):
                for code in (-1111,-4164,-5022):
                    if f"(Binance code {code})" in str(exc.detail):
                        t["reject_code"]=code
                        save(t,"done",f"Отказ Binance Demo {code}")
                        return
            if isinstance(exc,HTTPException) and (exc.status_code!=502 or t.get("engine_version") not in ("1.6.1","1.7.0","1.8.0","1.8.1","1.8.2","1.8.3")):
                self.entry_fault(t,"entry_http_"+str(exc.status_code))
                raise
            if isinstance(exc,HTTPException):
                import re
                match=re.search(r"Binance code (-[0-9]+)",str(exc.detail))
                t["submission_code"]=int(match[1]) if match else None
            t["recovery_reason"]=str(exc) if isinstance(exc,fill161.Incomplete) else "transport"
            save(t,"pending","Проверка по ID")
            decoded=self.lookup_entry(pair,t)
        except Exception as exc:
            self.entry_fault(t,"entry_"+type(exc).__name__)
            raise
        if t.get("recovery_reason") and decoded[0]:
            if now()>=t["expires"]:
                return self.accept_fill(pair,t,decoded,"expired_on_recovery")
        self.accept_fill(pair,t,decoded)

    def accept_fill(self,pair,t,decoded,emergency=None):
        filled,price,oid=decoded
        if not filled:
            save(t,"done",t.get("entry_type","FOK")+" без исполнения")
            return
        t.update(filled=fmt(filled),entry=fmt(price),entry_order=oid,entry_ack_ms=now())
        save(t,"filled","Вход подтверждён")
        if emergency:
            self.entry_fault(t,emergency)
            self.close_position(pair,t,t["direction"]*filled,emergency)
            return
        self.entry_stage="fill_validation"
        try:
            entry=num(t["entry"])
            require(filled==num(t["qty"]) and entry>0 and filled*entry/t["leverage"]<=MAX_MARGIN
                    and filled*entry/t["leverage"]>=MIN_MARGIN and filled*entry/t["leverage"]<=num(t["reserved"])
                    and t["direction"]*(entry-num(t["stop"]))>0 and t["direction"]*(num(t["target"])-entry)>0,
                    "FOK вне расчётных границ")
            require(filled*(abs(entry-num(t["stop"]))+entry*num(t["cost"]))<=TRADE_RISK,"Execution risk cap")
            if t.get("engine_version") in ("1.8.0","1.8.1","1.8.2","1.8.3"):
                require(filled*entry/t["leverage"]<=25 and filled*(abs(entry-num(t["stop"]))+entry*num(t["cost"]))<=1,"trial_risk")
            self.entry_stage="protection"
            self.protect(pair,t)
            t["protected_ms"]=now()
            save(t,"protected","SL / TP подтверждены")
        except Exception as exc:
            msg=str(getattr(exc,"detail",""))
            t["guard_error"]="-2021" if "(Binance code -2021)" in msg else msg if msg in ("mark_stale","trigger_too_close","trial_risk") else type(exc).__name__
            self.entry_fault(t,self.entry_stage+"_failed")
            self.close_position(pair,t,t["direction"]*filled,t["execution_fault"])
            raise

    def finish(self,pair,t,orders):
        for a in orders:
            if a["clientAlgoId"] in (t["id"]+"stop",t["id"]+"target"):
                signed(pair,"DELETE",ALGO,clientAlgoId=a["clientAlgoId"])
        # Query execution records, not estimated PnL. On missing/incomplete
        # data keep the trade unresolved and do not start another on symbol.
        start=t["opened"]-1
        require(now()-start<7*86400000,"Слишком давняя сделка; ручная сверка")
        fills=signed(pair,"GET",TRADES,symbol=t["symbol"],startTime=start,endTime=now(),limit=1000)
        require(0<len(fills)<1000,"Ждём историю исполнений")
        buy=sum((num(f["qty"]) for f in fills if f["side"]=="BUY"),D(0))
        sell=sum((num(f["qty"]) for f in fills if f["side"]=="SELL"),D(0))
        require(buy==sell==num(t.get("filled",t["qty"])) and all(f["commissionAsset"]=="USDT" for f in fills),"Неполная история Demo")
        entry_fills=[f for f in fills if str(f["orderId"])==t["entry_order"]]
        require(sum((num(f["qty"]) for f in entry_fills),D(0))==buy and all(f["side"]==t["side"] for f in entry_fills),"Не совпадает ордер входа")
        gross=sum((num(f["realizedPnl"]) for f in fills),D(0))
        fees=sum((num(f["commission"]) for f in fills),D(0))
        income=signed(pair,"GET",INCOME,symbol=t["symbol"],incomeType="FUNDING_FEE",startTime=start,endTime=now(),limit=1000)
        require(len(income)<1000 and all(f["asset"]=="USDT" for f in income),"Неполная история funding")
        funding=sum((num(f["income"]) for f in income),D(0))
        t.update(gross_pnl=fmt(gross),fees=fmt(fees),funding=fmt(funding),net=fmt(gross-fees+funding),
                 closed=now(),entry_slippage=fmt(t["direction"]*(num(t["entry"])/num(t["price"])-1)))
        exit_fills=[f for f in fills if f["side"]==t["reverse"]]
        if all(isinstance(f.get("maker"),bool) for f in fills):
            t["maker_fill_count"]=sum(f["maker"] for f in fills)
            t["taker_fill_count"]=sum(not f["maker"] for f in fills)
        if t.get("commission_rates") and t["commission_rates"].get("maker") is not None:
            # Counterfactual same nominal, not a claim of passive fill.
            maker_rate=num(t["commission_rates"]["maker"])
            taker_rate=num(t["commission_rates"]["taker"])
            t["maker_fee_saving_estimate"]=fmt(max(D(0),taker_rate-maker_rate)*num(t["entry"])*buy)
        if exit_fills and all("price" in f for f in exit_fills):
            exit_qty=sum((num(f["qty"]) for f in exit_fills),D(0))
            if exit_qty:
                t["exit_price"]=fmt(sum((num(f["price"])*num(f["qty"]) for f in exit_fills),D(0))/exit_qty)
                if all("time" in f for f in exit_fills):t["exit_fill_ms"]=max(int(f["time"]) for f in exit_fills)
        if t.get("management_version")==position150.VERSION and not t.get("exit_reason"):
            # Query only own conditional IDs. Correlate the actual order ID
            # with the fills; price proximity is not evidence of SL/TP.
            matches=[]
            exit_ids={str(f["orderId"]) for f in exit_fills}
            for suffix,expected_type in (("stop","STOP_MARKET"),("target","TAKE_PROFIT_MARKET")):
                cid=t["id"]+suffix
                try:
                    a=signed(pair,"GET",ALGO,clientAlgoId=cid)
                    if a.get("clientAlgoId")==cid and a.get("symbol")==t["symbol"] and a.get("orderType")==expected_type and a.get("actualOrderId") and exit_ids=={str(a["actualOrderId"])}:
                        matches.append((suffix,str(a["actualOrderId"])))
                except HTTPException as exc:
                    if exc.status_code==429:raise
                except (ValueError,KeyError,TypeError,AttributeError):
                    pass
            if len(matches)==1:
                t["exit_reason"]="exchange_stop_loss" if matches[0][0]=="stop" else "exchange_take_profit"
                t["exit_order"]=matches[0][1]
        t.setdefault("exit_reason","exchange_exit_unclassified")
        if t["exit_reason"]=="exchange_take_profit" and num(t["net"])<=0:
            t["tp_anomaly"]="fees_or_funding" if gross>0 else "nonpositive_execution"
            if t.get("exit_price"):t["target_gap"]=fmt(t["direction"]*(num(t["exit_price"])-num(t["target"])))
            if t.get("engine_version") in ("1.7.0","1.8.0","1.8.1","1.8.2","1.8.3"):self.entry_fault(t,"tp_"+t["tp_anomaly"])
        save(t,"done","Закрыто и сверено с Binance")

    def reconcile(self,pair,t,p,orders,flatten):
        amount=p["amount"] if p else D(0)
        if t["state"]=="pending":
            try:decoded=self.lookup_entry(pair,t)
            except Exception:
                # No blind close on a foreign/unknown position. Keep ID for
                # subsequent reconciliation and require manual Demo inspection.
                self.message="Сверка входа не завершена. Проверьте позицию и защиту в Binance Demo"
                raise
            filled,price,oid=decoded
            if not filled:
                require(not amount,"Неожиданная позиция")
                save(t,"done",t.get("entry_type","FOK")+" без исполнения")
                return
            if amount:
                require(amount==t["direction"]*filled,"Размер восстановленной позиции изменён")
                emergency="recovery_flatten" if flatten or now()>=t["expires"] or orders else None
                return self.accept_fill(pair,t,decoded,emergency)
            t.update(filled=fmt(filled),entry=fmt(price),entry_order=oid,entry_ack_ms=now())
            save(t,"filled","Восстановлен вход без открытой позиции")
        if not amount:
            self.finish(pair,t,orders)
            return
        require(amount==t["direction"]*num(t.get("remaining",t.get("filled",t["qty"]))),"Размер позиции изменён; ручная сверка")
        expected={t["id"]+"stop",t["id"]+"target"}
        present={a["clientAlgoId"] for a in orders}
        if flatten or t["state"]!="protected" or not expected<=present or now()>=t["expires"]:
            reason=("account_emergency" if flatten else t.get("exit_reason") or
                    ("interrupted_"+t["state"] if t["state"]!="protected" else
                     "потеря защиты" if not expected<=present else "position_hard_timeout"))
            if t["state"] in ("filled","protecting"):self.entry_fault(t,reason)
            self.close_position(pair,t,amount,reason)
            return
        entry=num(t["entry"])
        move=p["pnl"]/(abs(amount)*entry)
        best=max(num(t["best"]),move)
        t["best"]=fmt(best)
        cost=num(t["cost"])
        # Local trailing / fee-aware break-even; exchange stop remains in place.
        if best>=cost+D(".001") and move<=max(cost,best-D(".0015")):
            self.close_position(pair,t,amount,"Trailing / break-even")
        else:
            save(t,"protected","Позиция сверена")

    def scan(self,pair,s,snap,active,room):
        stamp=now()
        if not self.meta or stamp-self.meta_at>180000:
            self.meta=universe(public("exchangeInfo")); self.meta_at=stamp
            self.samples={k:v for k,v in self.samples.items() if k in self.meta}
            self.samples=defaultdict(lambda:deque(maxlen=100),self.samples)
        quotes=public("ticker/bookTicker")
        marks={m["symbol"]:m for m in public("premiumIndex")}
        reasons=Counter(); candidates=[]
        active_symbols={t["symbol"] for t in active}
        recent={t["symbol"] for t in trades(False,300) if stamp-t.get("closed",t["opened"])<120000}
        # Correlation protection: conservatively cap total same-direction
        # reserved allocation at half the working budget, without assuming
        # independence across crypto symbols.
        direction_used={i:sum((num(t["reserved"]) for t in active if t["direction"]==i),D(0)) for i in (-1,1)}
        for q in quotes:
            sym=q.get("symbol")
            if sym not in self.meta or sym not in marks:
                continue
            try:
                ts=int(q["time"])/1000; b=float(num(q["bidPrice"])); a=float(num(q["askPrice"]))
                if not (0<b<=a and 0<=time.time()-ts<=8):
                    reasons["stale_or_invalid"]+=1; continue
                w=self.samples[sym]
                if not w or ts>w[-1][0]:
                    w.append((ts,b,a))
                funding=abs(num(marks[sym]["lastFundingRate"]))
                d=decision(w,time.time(),FEE_FLOOR,funding)
                if d.side=="HOLD":
                    reasons[d.reason]+=1; continue
                if sym in active_symbols or sym in recent:
                    reasons["active_or_cooldown"]+=1; continue
                side=1 if d.side=="LONG" else -1
                if direction_used[side]>=WORK/2-MIN_MARGIN:
                    reasons["direction_concentration"]+=1; continue
                candidates.append((d.score,sym,q,marks[sym],d,funding))
            except (ValueError,KeyError,TypeError,ArithmeticError):
                reasons["invalid_row"]+=1
        longs=sum(x[4].side=="LONG" for x in candidates)
        shorts=len(candidates)-longs
        regime="no_edge" if not candidates else ("bullish_impulse" if longs>2*shorts else "bearish_impulse" if shorts>2*longs else "mixed")
        self.stats=dict(eligible=len(self.meta),observed=len(self.samples),candidates=len(candidates),
                        regime=regime,longs=longs,shorts=shorts,reasons=dict(reasons),at=now())
        if not candidates:
            self.message="Нет сигнала после расходов; см. диагностику"
            return
        # At most one new entry per cycle; never send order to force activity.
        for _,sym,q,m,d,funding in sorted(candidates,key=lambda x:x[0],reverse=True)[:4]:
            try:
                self.prepare_entry(pair,s,snap,active,room,direction_used,sym,q,m,d,funding)
                self.message="Demo-вход обработан"
                return
            except HTTPException as exc:
                if exc.status_code!=409 or trades() != active:
                    raise
                reasons[str(exc.detail)]+=1
        self.stats["reasons"]=dict(reasons)
        self.message="Кандидаты отклонены фильтрами исполнения"

    def entry_market(self,sym):
        return public("ticker/bookTicker",symbol=sym),public("premiumIndex",symbol=sym)

    def entry_terms(self,pair,sym):
        return signed(pair,"GET",COMMISSION,symbol=sym),signed(pair,"GET",BRACKET)

    def prepare_entry(self,pair,s,snap,active,room,direction_used,sym,q,m,d,funding):
        self.entry_stage="commission_bracket"
        commission,brackets=self.entry_terms(pair,sym)
        actual_fee=num(commission["takerCommissionRate"])
        fee=max(FEE_FLOOR,actual_fee)
        maker=num(commission["makerCommissionRate"]) if "makerCommissionRate" in commission else None
        br=[b for b in brackets if b["symbol"]==sym]
        require(len(br)==1,"Нет плечевых лимитов")
        # Conservative worst maintenance ratio across available tiers.
        tiers=br[0]["brackets"]
        max_lev=min(50,int(tiers[0]["initialLeverage"]))
        maintenance=max(num(x["maintMarginRatio"]) for x in tiers if num(x["notionalFloor"])<D(5000))
        maximum=num(tiers[0]["notionalCap"])
        dir=1 if d.side=="LONG" else -1
        room=min(room,WORK/2-direction_used[dir])
        # Refresh entry quote and mark after account/config reads.
        original=(num(q["bidPrice"])+num(q["askPrice"]))/2
        self.entry_stage="initial_plan"
        q,m=self.entry_market(sym)
        require(abs((num(q["bidPrice"])+num(q["askPrice"]))/2/original-1)<=D(".001"),"Цена ушла от сигнала")
        t=self.build_plan(sym,self.meta[sym],q,m,d,fee,abs(num(m["lastFundingRate"])),room,maintenance,max_lev,maximum)
        self.entry_stage="configuration"
        cfg=signed(pair,"GET",CONFIG,symbol=sym)
        require(len(cfg)==1 and cfg[0]["symbol"]==sym,"Нет конфигурации пары")
        changed=cfg[0]["marginType"]!="ISOLATED" or int(cfg[0]["leverage"])!=t["leverage"]
        if cfg[0]["marginType"]!="ISOLATED":
            signed(pair,"POST",MARGIN,symbol=sym,marginType="ISOLATED")
        if int(cfg[0]["leverage"])!=t["leverage"]:
            signed(pair,"POST",LEVERAGE,symbol=sym,leverage=t["leverage"])
        if changed:cfg=signed(pair,"GET",CONFIG,symbol=sym)
        require(len(cfg)==1 and cfg[0]["symbol"]==sym and cfg[0]["marginType"]=="ISOLATED" and cfg[0]["isAutoAddMargin"] is False and int(cfg[0]["leverage"])==t["leverage"],"Изолированная маржа / плечо не подтверждены")
        require(num(cfg[0]["maxNotionalValue"])>=num(t["qty"])*num(t["price"]),"Лимит номинала")
        self.entry_stage="account_refresh"
        latest=snapshot(pair)
        latest_equity,used,new_room=budget(s,latest,active)
        require(latest_equity>CAP-LOSS and num(s["peak"])-latest_equity<LOSS and abs(latest["wallet"]-snap["wallet"])<=D(".05"),"Лимит убытка / изменение баланса")
        require(set(latest["positions"])==set(snap["positions"]) and not latest["orders"] and num(t["reserved"])<=new_room,"Изменение счёта, повторная сверка")
        self.entry_stage="price_refresh"
        q,m=self.entry_market(sym)
        require(abs((num(q["bidPrice"])+num(q["askPrice"]))/2/original-1)<=D(".001"),"Цена ушла от сигнала")
        self.entry_stage="signal_refresh"
        d=self.revalidate_signal(sym,d,fee,abs(num(m["lastFundingRate"])))
        self.entry_stage="final_plan"
        fresh=self.build_plan(sym,self.meta[sym],q,m,d,fee,abs(num(m["lastFundingRate"])),min(room,new_room),maintenance,max_lev,min(maximum,num(cfg[0]["maxNotionalValue"])))
        require(fresh["leverage"]==t["leverage"],"Изменилось допустимое плечо")
        t=fresh
        t["commission_rates"]={"taker":fmt(actual_fee),"maker":fmt(maker) if maker is not None else None}
        t["fee_target_fraction"]=fmt(2*fee/position150.FEE_SHARE)
        require(not self.stop_entries.is_set(),"Входы остановлены")
        require(now()-latest["at"]<=15000,"Снимок счёта устарел")
        t["session_started"]=s.get("session_started",s.get("started",0))
        self.finalize_plan(t,d)
        if t.get("engine_version") in ("1.7.0","1.8.0","1.8.1","1.8.2","1.8.3") and t.get("profile")=="active":
            from .edge170 import plan
            self.entry_stage="economics"
            row=self.hub.view().get(sym)
            require(row and row.get("book") and row["book"].wire()==q,"quote_changed")
            plan(t,row,d,self.performance)
        require(time.monotonic()>=demo._entries_after,"api_usage_backoff")
        if t.get("engine_version") in ("1.8.0","1.8.1","1.8.2","1.8.3"):
            from . import risk180,observe180
            rows=self.hub.view()
            row=rows.get(sym)
            issue=risk180.mark(t,row,now())
            require(not issue,issue or "mark")
            if t["profile"]=="active":
                gate,features=observe180.features(row,d)
                require(gate=="pass",gate)
                t["vector180"]=features
                from . import learn180
                model=self.learned.get(str(t["direction"]))
                if model and "weights" in model:
                    t["probability60"]=learn180.prob(model["weights"],features)
                require(not self.use180 or not learn180.veto(model,features,now()),"model_veto")
            require(not self.observe_only,"observation_only")
            require(5<=t["leverage"]<=10 and num(t["margin"])<=25 and num(t["risk"])<=1,"trial_limits")
            require(not self.stop_entries.is_set(),"paused")
        self.entry_stage="order_or_protection"
        self.enter(pair,t)
        return t

    def build_plan(self,*args):
        return make_plan(*args)

    def revalidate_signal(self,sym,d,fee,funding):
        return d

    def finalize_plan(self,t,d):
        pass

    def on_snapshot(self,s,snap,active):
        pass

    def prefetch(self,pair,s):pass

    def cycle(self):
        s=state()
        if not s or (s["mode"] not in ("running","closing") and not trades()):
            return
        if not self.initialized:
            # Restart never resumes entries automatically; manage prior positions.
            if s["mode"]=="running":
                s["mode"]="paused";put_state(s)
            self.initialized=True
        pair=demo.credentials()
        require(identity(pair)==s["identity"],"Ключ Demo изменился")
        require(signed(pair,"GET",demo.MODE).get("dualSidePosition") is False,"Режим счёта изменён")
        require(signed(pair,"GET",MULTI).get("multiAssetsMargin") is False,"USDT режим изменён")
        self.prefetch(pair,s)
        snap=snapshot(pair)
        active=trades()
        orders=signed(pair,"GET",ALGOS)
        regular=signed(pair,"GET",REGULAR)
        owned={t["id"]+suffix for t in active for suffix in ("stop","target")}
        foreign=set(snap["positions"])-{t["symbol"] for t in active}
        foreign_orders=[a for a in orders if a["clientAlgoId"] not in owned]
        equity,used,room=budget(s,snap,active)
        s.update(allocated=fmt(equity),used=fmt(used),peak=fmt(max(num(s["peak"]),equity)))
        # Incremental income accounting with an overlap for reporting delay.
        # Never credit deposits or unrelated income as trading profit.
        income_error=None
        try:
            last=int(s.get("income_since",s["started"]))
            if now()-last>=7*86400000:
                s["halt"]="Требуется аудит доходов после длительного простоя"
            else:
                end=now()
                since=max(s["started"],last-120000)
                income=signed(pair,"GET",INCOME,startTime=since,endTime=end,limit=1000)
                if len(income)>=1000 or any(x["incomeType"] not in COST_TYPES or x["asset"]!="USDT" for x in income):
                    s["halt"]="Посторонние операции или неполная история доходов"
                else:
                    seen={tuple(x) for x in s.get("income_seen",[])}
                    net=num(s.get("income_net","0"))
                    for x in income:
                        key=(x["incomeType"],str(x["tranId"]),int(x["time"]))
                        if key not in seen:
                            net+=num(x["income"]);seen.add(key)
                    s.update(income_net=fmt(net),income_since=end,
                             income_seen=[list(k) for k in seen if k[2]>=end-120000])
                    # If account wallet and journal differ, prevent entries while
                    # delayed income settles; persistent mismatch latches stop.
                    mismatch=abs(snap["wallet"]-num(s["wallet"])-net)>D(".05")
                    if mismatch:
                        s.setdefault("mismatch_since",end)
                        room=D(0)
                        if end-s["mismatch_since"]>60000:
                            s["halt"]="Баланс не совпадает с журналом доходов"
                    else:
                        s.pop("mismatch_since",None)
        except Exception as exc:
            income_error=exc
            room=D(0)
            if isinstance(exc,HTTPException) and exc.status_code==429:
                raise
        if equity<=CAP-LOSS or num(s["peak"])-equity>=LOSS:
            s["halt"]="Достигнут порог потерь 500 USDT"
        from .maker160 import owned as owned_maker
        if foreign or foreign_orders or any(not owned_maker(o,active) for o in regular) or snap["orders"]:
            s["halt"]="Обнаружены сторонние позиции/ордера"
        if used>WORK:
            s["halt"]="Превышен лимит рабочей маржи"
        if s.get("halt"):
            s["mode"]="closing"
        put_state(s)
        try:
            self.on_snapshot(s,snap,active)
        except Exception as exc:
            log.warning("Optional telemetry failed: %s",type(exc).__name__)
        errors=[]
        for t in active:
            try:
                self.reconcile(pair,t,snap["positions"].get(t["symbol"]),[a for a in orders if a["symbol"]==t["symbol"]],s["mode"]=="closing")
            except Exception as exc:
                errors.append(exc)
        if active and not trades() and not errors:
            s=state()
            fresh=snapshot(pair)
            eq,actual,_=budget(s,fresh,[])
            s.update(allocated=fmt(eq),used=fmt(actual))
            if fresh["positions"] or fresh["orders"]:
                s.update(mode="paused",halt="Проверьте остаток позиции или ордера Demo")
                self.stop_entries.set()
            put_state(s)
        self.last_check=now()
        if errors:
            raise errors[0]
        if income_error:
            raise income_error
        if s["mode"]=="closing" and not trades():
            s["mode"]="paused";put_state(s)
            self.message="Закрытие завершено; проверьте Binance Demo"
        elif s["mode"]=="running" and not self.stop_entries.is_set() and not s.get("halt") and room>=MIN_MARGIN and not any(t["state"]!="protected" for t in trades()) and all(t["state"]=="protected" for t in active) and not regular:
            if not self.stop_entries.is_set():self.scan(pair,s,snap,active,room)
        else:
            self.message="Сверка позиций / входы отключены / недостаточно резерва"

    def tick(self):
        # Shared lock order prevents legacy start racing new engine.
        with old.engine.lock,self.lock:
            if now()<self.retry:
                return
            try:
                with process_lock():
                    self.cycle()
            except Exception as exc:
                self.errors+=1
                self.samples.clear()
                self.message=str(exc.detail) if isinstance(exc,HTTPException) else "Ошибка сверки: "+type(exc).__name__
                if isinstance(exc,NameError):
                    import traceback
                    frame=traceback.extract_tb(exc.__traceback__)[-1]
                    self.message+=f" · {frame.name} · {frame.lineno} · {exc.name}"
                status=exc.status_code if isinstance(exc,HTTPException) else 502
                self.retry=now()+1000*(300 if status==429 else min(120,5*2**min(self.errors,5)))
                log.warning("Demo110 cycle blocked: %s",type(exc).__name__)
            else:
                self.errors=0;self.retry=0

    def monitor(self,stop):
        while not stop.wait(10):
            self.tick()


engine=Engine()
router=APIRouter(prefix="/demo110",dependencies=[Depends(demo.local)])


@router.get("/status")
def status_route():
    return engine.status()


@router.post("/control/{action}")
def control_route(action:str,request:Request):
    require(action in ("start","pause","close"),"Неизвестная команда")
    if request.headers.get("X-BQA-Execution")!="demo-only":
        raise HTTPException(403,"Требуется явное подтверждение Demo")
    return engine.control(action)


page=APIRouter()
@page.get("/demo110",include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).with_name("demo120.html"),media_type="text/html")


@page.get("/demo110/legacy",include_in_schema=False)
def legacy_dashboard():
    return FileResponse(Path(__file__).with_name("demo110.html"),media_type="text/html")
