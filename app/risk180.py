"""Pure Demo limits. All amounts in USDT, times in milliseconds."""
from decimal import Decimal as D
from collections import Counter
from statistics import correlation

from contextlib import closing
from .history import connect

import os
def free():
    return os.getenv("BQA_DEMO_FREE")=="1"

DAY=86400000
MAX_DAILY=300

def validate_limit(value):
    if type(value) is not int or not 1 <= value <= MAX_DAILY:
        raise ValueError("Укажите целое число от 1 до 300 USDT")
    return value

def get_limit():
    with closing(connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='demo181_limit'").fetchone():
            return MAX_DAILY
        row=db.execute("SELECT amount FROM demo181_limit WHERE id=1").fetchone()
        return validate_limit(row[0] if row else None)

def set_limit(value):
    validate_limit(value)
    with closing(connect()) as db,db:
        db.execute("CREATE TABLE IF NOT EXISTS demo181_limit(id INTEGER PRIMARY KEY CHECK(id=1), amount INTEGER NOT NULL CHECK(amount BETWEEN 1 AND 300))")
        db.execute("INSERT OR REPLACE INTO demo181_limit VALUES(1,?)",(value,))


def budget(rows,stamp,limit=MAX_DAILY):
    validate_limit(limit)
    losses=D(0)
    reserved=D(0)
    for t in rows:
        if t.get('net') is not None:
            if stamp-t.get('closed',t.get('opened',0))<DAY:
                losses+=max(D(0),-D(t['net']))
        elif t.get('state')!='done':
            reserved+=max(D(1),D(t.get('risk',1)))
    return dict(loss=float(losses),reserved=float(reserved),limit=limit,remaining=float(max(D(0),limit-losses-reserved)),disabled=free(),blocked=not free() and losses+reserved+1>limit)

def returns(row):
    p={int(t):(b+a)/2 for t,b,a in row.get('samples',())}
    return {k:v/p[k-1]-1 for k,v in p.items() if k-1 in p}

def lock(sym,sign,rows,active,history,stamp):
    recent=[t for t in history if t.get("symbol")==sym and t.get("net") is not None and D(t["net"])<0
            and stamp-t.get("closed",0)<3600000]
    if not free() and (len(recent)>=2 or any(stamp-t["closed"]<900000 for t in recent)):return "symbol_loss_pause"
    if not free() and sum(t["direction"]==sign for t in active)>=2:return "direction_limit"
    for t in active:
        x,y=returns(rows[sym]),returns(rows.get(t["symbol"],{}))
        common=sorted(x.keys()&y.keys())[-60:]
        if len(common)<15:
            if sign==t["direction"]:return "correlation_warmup"
            continue
        try:c=correlation([x[i] for i in common],[y[i] for i in common])
        except ValueError:
            if sign==t["direction"]:return "correlation_warmup"
            continue
        if c*sign*t["direction"]>=.75:return "correlated_position"

def mark(t,row,now):
    m=(row or {}).get("mark") or {}
    if m.get("symbol")!=t["symbol"] or not 0<=now-m.get("time",0)<=2500:return "mark_stale"
    ref=D(m["markPrice"])
    gap=min(t["direction"]*(ref-D(t["stop"])),t["direction"]*(D(t["target"])-ref))
    if ref<=0 or gap<=ref*D(".0005"):return "trigger_too_close"

def summary(ledger,start,now):
    done=[t for t in ledger if t.get("net") is not None and t.get("engine_version")=="1.8.3"]
    session=[t for t in done if t["opened"]>=start]
    v=D(1000);curve=[float(v)]
    for t in sorted(done,key=lambda x:x["closed"]):
        v+=D(t["net"]);curve.append(float(v))
    cards=[]
    for t in done[:30]:
        e=D(t["entry"]);q=D(t["filled"]);p=D(t.get("exit_price") or e)
        slippage=t["direction"]*(D(t["stop"])-p)/e if t.get("exit_reason")=="exchange_stop_loss" and t.get("exit_price") else None
        cards.append(dict(symbol=t["symbol"],direction=t["direction"],entry=str(e),exit=t.get("exit_price"),
             stop=t["stop"],target=t["target"],net=t["net"],fees=t["fees"],reason=t.get("exit_reason"),
             forecast=t.get("economics",{}).get("edge"),actual=float(D(t["net"])/(q*e)),
             over=max(0.,float(-D(t["net"])-1)),slip=float(slippage) if slippage is not None else None,
             delay=t.get("guard_delay"),error=t.get("guard_error")))
    return dict(day=budget(ledger,now,get_limit()),count=len(session),wins=sum(D(t["net"])>0 for t in session),
        net=sum(float(t["net"]) for t in session),fees=sum(float(t["fees"]) for t in session),
        curve=curve[-500:],cards=cards)
