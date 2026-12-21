"""Resumable candle store. All timestamps UTC milliseconds."""
import argparse
import datetime as dt
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Query
from typing import Literal

from .market import market, positive, number, require, index

STEPS = {"1h":3600000, "4h":14400000, "1d":86400000}
router = APIRouter()


def connect():
    path = Path(os.getenv("BQA_DB","data/forecasts.sqlite"))
    path.parent.mkdir(parents=True,exist_ok=True)
    db = sqlite3.connect(path,timeout=15)
    db.execute("""CREATE TABLE IF NOT EXISTS candles(
        symbol TEXT, interval TEXT, start_ms INTEGER, end_ms INTEGER,
        open REAL, high REAL, low REAL, close REAL, volume REAL,
        PRIMARY KEY(symbol,interval,start_ms)) WITHOUT ROWID""")
    return db


def bounds(now, onboard, step):
    date = dt.datetime.fromtimestamp(now/1000,dt.UTC)
    try:
        past = date.replace(year=date.year-3)
    except ValueError:
        past = date.replace(year=date.year-3,day=28)
    return max(int(past.timestamp()*1000),onboard)//step*step, now//step*step


def gaps(db,symbol,interval,start,stop):
    step = STEPS[interval]
    expected = start
    holes = []
    for (t,) in db.execute("""SELECT start_ms FROM candles WHERE symbol=? AND interval=?
        AND start_ms>=? AND start_ms<? ORDER BY start_ms""",(symbol,interval,start,stop)):
        if t > expected:
            holes.append((expected,t))
        expected = t+step
    if expected < stop:
        holes.append((expected,stop))
    return holes


def save(db,symbol,interval,start,stop,rows):
    step = STEPS[interval]
    require(isinstance(rows,list) and len(rows)<=1500)
    parsed = {}
    for row in rows:
        require(isinstance(row,list) and len(row)>=7)
        t,end = row[0],row[6]
        require(type(t) is int and type(end) is int and t%step==0
                and start<=t<stop and end==t+step-1 and end<stop)
        o,h,l,c = map(positive,row[1:5])
        require(l<=min(o,c)<=max(o,c)<=h)
        value = (symbol,interval,t,end,o,h,l,c,number(row[5]))
        require(t not in parsed or parsed[t]==value)
        parsed[t] = value
    with db:
        db.executemany("INSERT INTO candles VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                       parsed.values())


def sync(db,fetch,symbol,interval,now,onboard):
    step = STEPS[interval]
    start,stop = bounds(now,onboard,step)
    pages = 0
    for a,b in gaps(db,symbol,interval,start,stop):
        for t in range(a,b,1500*step):
            end = min(b,t+1500*step)
            rows = fetch("klines",symbol=symbol,interval=interval,startTime=t,endTime=end-1,limit=1500)
            save(db,symbol,interval,t,end,rows)
            pages += 1
    holes = gaps(db,symbol,interval,start,stop)
    missing = sum((b-a)//step for a,b in holes)
    return dict(symbol=symbol,interval=interval,pages=pages,
                stored=max(0,(stop-start)//step)-missing,missing=missing,gaps=holes)


def window(db,symbol,interval,as_of_ms,limit):
    step = STEPS[interval]
    stop = as_of_ms//step*step
    cur = db.execute("""SELECT * FROM candles WHERE symbol=? AND interval=?
        AND start_ms>=? AND start_ms<? AND end_ms<? ORDER BY start_ms""",
        (symbol,interval,stop-step*limit,stop,as_of_ms))
    names = [x[0] for x in cur.description]
    rows = [dict(zip(names,row)) for row in cur]
    if len(rows)!=limit:
        raise HTTPException(409,"Incomplete history for requested window")
    return rows


@router.get("/history/{symbol}")
def history(symbol:str,interval:Literal["1h","4h","1d"],as_of_ms:int=Query(ge=0,le=253402300799999),
            limit:int=Query(100,ge=1,le=1500)):
    with closing(connect()) as db:
        return window(db,symbol,interval,as_of_ms,limit)


def run(symbols,intervals):
    with closing(connect()) as db, httpx.Client(base_url="https://fapi.binance.com/fapi/v1/",timeout=35) as client:
        def fetch(path,**params):
            while True:
                try:
                    return market.get(client,path,**params)
                except HTTPException as exc:
                    if exc.status_code!=429:
                        raise
                    delay = int(exc.headers["Retry-After"])
                    print("Cooldown seconds",delay,flush=True)
                    time.sleep(delay)
        info = fetch("exchangeInfo")
        market.limit = min(1200,next(x["limit"] for x in info["rateLimits"]
                          if x["rateLimitType"]=="REQUEST_WEIGHT" and x["interval"]=="MINUTE"
                          and x["intervalNum"]==1))
        require(market.limit>=60)
        contracts = index(info["symbols"])
        eligible = {s:c for s,c in contracts.items() if c["status"]=="TRADING" and
                    c["contractType"]=="PERPETUAL" and c["quoteAsset"]=="USDT"}
        selected = sorted(eligible) if symbols==["ALL"] else list(dict.fromkeys(symbols))
        if not selected or set(selected)-eligible.keys():
            raise SystemExit("Expected active USDT perpetual symbols or ALL")
        now = fetch("time")["serverTime"]
        require(type(now) is int and abs(now-time.time()*1000)<60000)
        failed = False
        for s in selected:
            for iv in intervals:
                try:
                    onboard = eligible[s]["onboardDate"]
                    require(type(onboard) is int and 0<onboard<=now)
                    report = sync(db,fetch,s,iv,now,onboard)
                    print(report,flush=True)
                    failed |= bool(report["missing"] or not report["stored"])
                except (ValueError,TypeError,KeyError,OverflowError,httpx.TransportError) as exc:
                    print(s,iv,"FAILED",repr(exc),flush=True)
                    failed = True
        return failed


def main():
    p = argparse.ArgumentParser()
    p.add_argument("symbols",nargs="+")
    p.add_argument("--intervals",nargs="+",choices=STEPS,default=list(STEPS))
    p.add_argument("--watch",action="store_true")
    args = p.parse_args()
    while True:
        try:
            failed = run(args.symbols,args.intervals)
            from .learning import update
            with closing(connect()) as db:
                update(db,int(time.time()*1000))
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code<500:
                raise
            print(exc,flush=True)
            failed = True
        except (httpx.TransportError,ValueError) as exc:
            print(repr(exc),flush=True)
            failed = True
        if not args.watch:
            return int(failed)
        time.sleep(3600-time.time()%3600+30)


if __name__=="__main__":
    raise SystemExit(main())
