"""Public USD-M data. One process, serialized requests, no account API."""
from collections import deque
from threading import Lock
import math
import time

import httpx
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/market", tags=["Binance public"])
STEP = 14400000


def require(condition):
    if not condition:
        raise ValueError("invalid market response")


def number(value, minimum=0):
    require(type(value) in (str, float, int))
    n = float(value)
    require(math.isfinite(n) and n >= minimum)
    return n


def positive(value):
    n = number(value)
    require(n > 0)
    return n


def index(rows):
    require(isinstance(rows, list) and rows)
    result = {}
    for row in rows:
        key = row["symbol"]
        require(isinstance(key, str) and key and key not in result)
        result[key] = row
    return result


def fresh(ts, now):
    require(type(ts) is int and now - 300000 <= ts <= now + 60000)
    return ts


def snapshot(info, tickers, premiums, now):
    contracts = index(info["symbols"])
    prices, marks = index(tickers), index(premiums)
    data, missing = [], []
    for s, c in sorted(contracts.items()):
        if c["status"] != "TRADING" or c["contractType"] != "PERPETUAL":
            continue
        try:
            t, m = prices[s], marks[s]
            data.append(dict(symbol=s, quote=c["quoteAsset"], kind=c.get("underlyingType"),
                             last=positive(t["lastPrice"]), mark=positive(m["markPrice"]),
                             volume_24h=number(t["volume"]), quote_volume_24h=number(t["quoteVolume"]),
                             last_funding_rate=number(m["lastFundingRate"], -math.inf),
                             ticker_ms=fresh(t["closeTime"], now), mark_ms=fresh(m["time"], now)))
        except (KeyError, ValueError, TypeError, OverflowError):
            missing.append(s)
    require(data)
    return dict(as_of_ms=now, count=len(data), skipped=missing, contracts=data)


def detail(symbol, oi, rows, now):
    require(oi["symbol"] == symbol and isinstance(rows, list))
    return dict(symbol=symbol, open_interest=number(oi["openInterest"]),
                oi_ms=fresh(oi["time"], now), candles_4h=closed_bars(rows, now))


def closed_bars(rows, now):
    require(isinstance(rows, list))
    bars = []
    prev = None
    for row in rows:
        require(isinstance(row, list) and len(row) >= 7)
        start, end = row[0], row[6]
        require(type(start) is int and type(end) is int and start % STEP == 0
                and start + STEP - 1 == end and start <= now
                and (prev is None or start == prev + STEP))
        prev = start
        if end >= now:
            continue
        o,h,l,c = map(positive, row[1:5])
        require(l <= min(o,c) <= max(o,c) <= h)
        bars.append(dict(start_ms=start, end_ms=end, open=o, high=h, low=l,
                         close=c, volume=number(row[5])))
    require(bars and bars[-1]["end_ms"] == (now // STEP)*STEP-1)
    return bars


class Market:
    def __init__(self):
        self.lock = Lock()
        self.calls = deque()
        self.limit = 1200
        self.until = 0
        self.cache = {}

    def get(self, client, path, **params):
        for attempt in range(2):
            now = time.monotonic()
            while self.calls and now-self.calls[0] >= 60:
                self.calls.popleft()
            if now < self.until or (len(self.calls)+1)*60 > self.limit:
                raise HTTPException(429, "Market data budget paused",
                                    headers={"Retry-After":str(max(60, math.ceil(self.until-now)))})
            self.calls.append(now)
            try:
                r = client.get(path, params=params)
            except httpx.TransportError:
                if attempt:
                    raise
                time.sleep(.5)
                continue
            if r.status_code in (418,429):
                delay = r.headers.get("Retry-After","")
                delay = max(60,int(delay)) if delay.isdigit() else (86400 if r.status_code==418 else 60)
                self.until = time.monotonic()+delay
                raise HTTPException(429, "Binance cooldown", headers={"Retry-After":str(delay)})
            if int(r.headers.get("X-MBX-USED-WEIGHT-1M","0")) >= self.limit-60:
                self.until = time.monotonic()+60
            if r.status_code >= 500 and not attempt:
                time.sleep(.5)
                continue
            r.raise_for_status()
            return r.json()

    def read(self, symbol=None):
        with self.lock:
            try:
                with httpx.Client(base_url="https://fapi.binance.com/fapi/v1/", timeout=15) as client:
                    return self.load(client, symbol)
            except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError, StopIteration):
                raise HTTPException(502, "Binance unavailable or invalid/stale data")

    def load(self, client, symbol):
        def cached(key):
            return key in self.cache and time.monotonic()-self.cache[key][0] < 60

        if not cached(None):
            info = self.get(client, "exchangeInfo")
            limit = next(x["limit"] for x in info["rateLimits"] if x["rateLimitType"]=="REQUEST_WEIGHT"
                         and x["interval"]=="MINUTE" and x["intervalNum"]==1)
            require(type(limit) is int and limit > 0)
            self.limit = min(1200, limit)
            tickers = self.get(client, "ticker/24hr")
            marks = self.get(client, "premiumIndex")
            now = self.get(client, "time")["serverTime"]
            require(type(now) is int and abs(now-time.time()*1000)<60000)
            result = snapshot(info,tickers,marks,now)
            self.cache = {None:(time.monotonic(),result)}
        market = self.cache[None][1]
        if symbol is None:
            return market
        if not any(x["symbol"]==symbol for x in market["contracts"]):
            raise HTTPException(404,"Contract unavailable in snapshot")
        if not cached(symbol):
            oi = self.get(client,"openInterest",symbol=symbol)
            bars = self.get(client,"klines",symbol=symbol,interval="4h",limit=99)
            result = detail(symbol,oi,bars,market["as_of_ms"] + int(1000*(time.monotonic()-self.cache[None][0])))
            self.cache[symbol] = (time.monotonic(),result)
        return self.cache[symbol][1]


market = Market()


@router.get("/contracts")
def contracts():
    return market.read()


@router.get("/contracts/{symbol}")
def contract(symbol: str):
    return market.read(symbol)
