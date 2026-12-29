"""Bounded, public-only Binance Demo stream cache. No signed requests here."""
from collections import deque, defaultdict
from dataclasses import dataclass
from threading import RLock, Thread, Event
from math import isfinite, sqrt
import json
import re
import time
from websockets.sync.client import connect

HOST = "demo-fstream.binance.com"
FOCUS_LIMIT = 64
MAX_SYMBOLS = 3000
FRESH_MS = 3000
SYMBOL = re.compile(r"[A-Z0-9_]{2,55}USDT\Z")


def ms():
    return time.time_ns() // 1_000_000


def positive(x):
    x = float(x)
    if not isfinite(x) or not 0 < x < 1e18:
        raise ValueError("numeric")
    return x


def timestamp(x, now, age):
    if type(x) is not int or not -1000 <= now-x <= age:
        raise ValueError("stale")
    return x


@dataclass(frozen=True)
class Book:
    symbol: str
    stamp: int
    bid: float
    ask: float
    bid_qty: float
    ask_qty: float
    seq: int

    @property
    def mid(self):
        return (self.bid+self.ask)/2

    def wire(self):
        return dict(symbol=self.symbol,time=self.stamp,bidPrice=str(self.bid),askPrice=str(self.ask),
                    bidQty=str(self.bid_qty),askQty=str(self.ask_qty))


class Hub:
    def __init__(self):
        self.lock=RLock()
        self.universe=frozenset()
        self.focus=()
        self.focus_limit=24
        self.generation=0
        self.books={}
        self.fast={}
        self.history=defaultdict(lambda:deque(maxlen=925))
        self.fast_history=defaultdict(lambda:deque(maxlen=305))
        self.pressure=defaultdict(lambda:deque(maxlen=25))
        self.depth={}
        self.depth_books={}
        self.depth_history=defaultdict(lambda:deque(maxlen=305))
        self.flow=defaultdict(lambda:deque(maxlen=24))
        self.flow_ids={}
        self.marks={}
        self.info={k:dict(connected=False,events=0,rejected=0,reconnects=0,last=0) for k in ("broad","depth","market")}
        self.last_rotate=0
        self.rotations=0

    def set_universe(self, symbols):
        checked=frozenset(s for s in symbols if SYMBOL.fullmatch(s))
        if not 0<len(checked)<=MAX_SYMBOLS:
            raise ValueError("universe")
        with self.lock:
            self.universe=checked
            for d in (self.books,self.fast,self.history,self.fast_history,self.depth,self.depth_books,self.depth_history,self.flow,self.flow_ids,self.marks):
                for s in set(d)-checked:
                    d.pop(s,None)

    def set_focus_limit(self,limit):
        with self.lock:
            new=max(24,min(FOCUS_LIMIT,int(limit)))
            if new!=self.focus_limit:
                self.focus_limit=new
                self.last_rotate=0

    def rotate(self, active=(), stamp=None):
        stamp=stamp or ms()
        with self.lock:
            # Prioritise own open positions and keep watchlist stable for warmup.
            active=tuple(sorted(set(active)&self.universe))
            if self.focus and set(self.focus)<=self.universe and stamp-self.last_rotate<90000 and set(active)<=set(self.focus) and (len(self.focus)>=self.focus_limit or stamp-self.last_rotate<15000):
                return self.focus
            rank=[]
            for s,b in self.books.items():
                if s not in self.universe or stamp-b.stamp>9000 or (b.ask-b.bid)/b.mid>.001:
                    continue
                h=self.history[s]
                recent=[(x+y)/2 for t,x,y in h if 0<=stamp/1000-t<=30]
                # Include round trips and update activity, not only displacement.
                move=sum(abs(y/x-1) for x,y in zip(recent,recent[1:]))+len(recent)*.00001
                liquidity=min(b.bid*b.bid_qty,b.ask*b.ask_qty)
                if liquidity>=100:
                    # Prefer a continuing, recently traded market over a thin burst.
                    flow=self.flow.get(s,())
                    bonus=1.25 if flow and 0<=stamp-flow[-1][0]*1000<10000 else 1
                    rank.append((bonus*move*sqrt(min(liquidity,100000)/100),liquidity,s))
            top=[x[2] for x in sorted(rank,reverse=True) if x[2] not in active]
            # Keep up to 18 liquid existing symbols; rotate at most six slots.
            stable=[s for s in top if s in self.focus][:max(0,self.focus_limit*3//4-len(active))]
            additions=[s for s in top if s not in stable and s not in self.focus]
            remaining=[s for s in top if s not in stable and s not in additions]
            new=tuple(sorted((list(active)+stable+additions+remaining)[:self.focus_limit]))
            self.last_rotate=stamp
            if new!=self.focus:
                self.focus=new;self.generation+=1;self.rotations+=1
                for cache in (self.fast,self.fast_history,self.depth,self.depth_books,self.depth_history,self.flow,self.flow_ids):
                    for sym in set(cache)-set(new):cache.pop(sym,None)
                # Prevent new entries until both new subscriptions reconnect.
                self.info["depth"]["connected"]=False
                self.info["market"]["connected"]=False
            return self.focus

    def reset(self, route, planned=False):
        with self.lock:
            self.info[route]["connected"]=False
            if planned:
                self.info[route]["planned"]=self.info[route].get("planned",0)+1
                self.info[route]["last"]=0
                return
            self.info[route]["reconnects"]+=1
            self.info[route]["last"]=0
            if route=="broad":
                self.books.clear();self.history.clear()
            elif route=="depth":
                self.pressure.clear();self.fast.clear();self.fast_history.clear();self.depth.clear();self.depth_books.clear();self.depth_history.clear()
            else:
                self.flow.clear();self.flow_ids.clear();self.marks.clear()

    @staticmethod
    def append_sample(history, b):
        # Keep only actual exchange observations, coalesced to one per second.
        # A long gap starts a new sequence instead of inventing missing ticks.
        item=(b.stamp/1000,b.bid,b.ask)
        if history:
            if item[0]-history[-1][0]>12:
                history.clear()
            elif int(item[0])==int(history[-1][0]):
                history[-1]=item
                return
        history.append(item)

    def accept(self, route, payload, at=None, generation=None):
        at=ms() if at is None else at
        raw=payload.get("data",payload) if isinstance(payload,dict) else payload
        rows=raw if isinstance(raw,list) else [raw]
        if len(rows)>MAX_SYMBOLS:
            return
        with self.lock:
            if route!="broad" and generation is not None and generation!=self.generation:
                return
            for r in rows:
                try:
                    s=r["s"];kind=r["e"]
                    if s not in self.universe or r.get("st",1)!=1:
                        continue
                    if route!="broad" and kind!="markPriceUpdate" and s not in self.focus:
                        continue
                    if kind=="bookTicker" and route in ("broad","depth"):
                        ts=timestamp(r["T"],at,9000 if route=="broad" else FRESH_MS)
                        timestamp(r["E"],at,9000 if route=="broad" else FRESH_MS)
                        seq=int(r["u"]);b=Book(s,ts,positive(r["b"]),positive(r["a"]),positive(r["B"]),positive(r["A"]),seq)
                        if b.bid>b.ask or seq<=0:raise ValueError("cross")
                        dst,hist=(self.books,self.history) if route=="broad" else (self.fast,self.fast_history)
                        old=dst.get(s)
                        if old and (b.seq<=old.seq or b.stamp<old.stamp):raise ValueError("order")
                        dst[s]=b;self.append_sample(hist[s],b)
                    elif kind=="depthUpdate" and route=="depth":
                        ts=timestamp(r["T"],at,FRESH_MS)
                        timestamp(r["E"],at,FRESH_MS)
                        seq=int(r["u"])
                        last=self.depth.get(s)
                        if seq<=0 or last and (seq<=last[2] or ts<last[0]):raise ValueError("depth_order")
                        bids=[(positive(x),positive(y)) for x,y in r["b"][:5]]
                        asks=[(positive(x),positive(y)) for x,y in r["a"][:5]]
                        if len(bids)<5 or len(asks)<5 or max(x for x,_ in bids)>=min(x for x,_ in asks):raise ValueError("depth")
                        b=sum(x*y for x,y in bids);a=sum(x*y for x,y in asks)
                        self.depth[s]=(ts,(b-a)/(b+a),seq)
                        self.pressure[s].append((ts,(b-a)/(b+a)))
                        bid,bq=max(bids);ask,aq=min(asks)
                        quote=Book(s,ts,bid,ask,bq,aq,seq)
                        self.depth_books[s]=quote;self.append_sample(self.depth_history[s],quote)
                    elif kind=="aggTrade" and route=="market":
                        ts=timestamp(r["T"],at,FRESH_MS)
                        timestamp(r["E"],at,FRESH_MS)
                        aid=int(r["a"]); maker=r["m"]
                        last=self.flow_ids.get(s)
                        if type(maker) is not bool or aid<0 or (last and (aid<=last[0] or ts<last[1])):raise ValueError("trade order")
                        self.flow_ids[s]=(aid,ts)
                        vol=positive(r["p"])*positive(r["q"])
                        bucket=ts//1000
                        w=self.flow[s]
                        if w and bucket==w[-1][0]:
                            _,buy,sell=w.pop()
                        else:buy=sell=0.
                        w.append((bucket,buy+(0 if maker else vol),sell+(vol if maker else 0)))
                    elif kind=="markPriceUpdate" and route=="market":
                        ts=timestamp(r["E"],at,9000)
                        rate=float(r["r"])
                        old=self.marks.get(s)
                        if not isfinite(rate) or abs(rate)>.1 or old and ts<=old["time"]:raise ValueError("funding")
                        self.marks[s]=dict(symbol=s,time=ts,markPrice=str(positive(r["p"])),lastFundingRate=str(rate))
                    else:
                        continue
                    self.info[route]["events"]+=1;self.info[route]["last"]=at
                except (KeyError,TypeError,ValueError,OverflowError):
                    self.info[route]["rejected"]+=1

    def view(self,stamp=None):
        stamp=ms() if stamp is None else stamp
        with self.lock:
            rows={}
            from .edge170 import contexts
            eth=contexts(self.history.get("ETHUSDT",()),stamp)
            btc=contexts(self.history.get("BTCUSDT",()),stamp)
            trends={k:contexts(self.history.get(k,()),stamp) for k in self.focus}
            moves=[x["60"] for x in trends.values() if "60" in x]
            breadth=sum((v>0)-(v<0) for v in moves)/len(moves) if moves else 0.
            for s in self.focus:
                b=self.fast.get(s);depth=self.depth.get(s);mark=self.marks.get(s)
                samples=self.fast_history.get(s,())
                alt=self.depth_books.get(s)
                if alt and 0<=stamp-alt.stamp<=FRESH_MS and (not b or not 0<=stamp-b.stamp<=FRESH_MS or alt.stamp>b.stamp or (len(self.depth_history[s])>=5 and len(samples)<5)):
                    b=alt;samples=self.depth_history.get(s,())
                press=[v for ts,v in self.pressure.get(s,()) if 0<=stamp-ts<=3000]
                w=self.flow.get(s,())
                volumes=[(buy,sell) for sec,buy,sell in w if 0<=stamp//1000-sec<=6]
                buy=sum(x for x,_ in volumes);sell=sum(y for _,y in volumes)
                rows[s] = dict(book=b if b and 0<=stamp-b.stamp<=FRESH_MS else None,
                    depth=depth[1] if depth and 0<=stamp-depth[0]<=FRESH_MS else None,
                    flow=(buy-sell)/(buy+sell) if len(volumes)>=2 and buy+sell>=100 and w and stamp//1000-w[-1][0]<=3 else None,
                    mark=dict(mark) if mark and 0<=stamp-mark["time"]<=9000 else None,
                    samples=list(samples),trend=trends[s],btc=btc,eth=eth,persistence=sum(press)/len(press) if press else 0.,breadth=breadth,broad=list(self.history.get(s,()))[-72:])
            return rows

    def status(self):
        with self.lock:
            return dict(eligible=len(self.universe),observed=len(self.books),focus=list(self.focus),
                        rotations=self.rotations, streams={k:dict(v) for k,v in self.info.items()})


def url(route,focus):
    if route=="broad":
        return f"wss://{HOST}/public/ws/!bookTicker"
    if any(not SYMBOL.fullmatch(s) for s in focus) or len(focus)>FOCUS_LIMIT:
        raise ValueError("subscription")
    if route=="depth":
        streams=[s.lower()+suffix for s in focus for suffix in ("@bookTicker","@depth5@100ms")]
        kind="public"
    elif route=="market":
        streams=["!markPrice@arr@1s"]+[s.lower()+"@aggTrade" for s in focus]
        kind="market"
    else:raise ValueError("route")
    return f"wss://{HOST}/{kind}/stream?streams="+"/".join(streams)


class Feeds:
    def __init__(self,hub):
        self.hub=hub
        self.stop=Event()
        self.threads=[]

    def start(self):
        with self.hub.lock:
            self.threads=[t for t in self.threads if t.is_alive()]
            if self.stop.is_set() and self.threads:return
            self.stop.clear()
            live={t.name for t in self.threads}
            for route in ("broad","depth","market"):
                name="demo120-"+route
                if name not in live:
                    worker=Thread(target=self.run,args=(route,),daemon=True,name=name)
                    worker.start()
                    self.threads.append(worker)

    def close(self):
        self.stop.set()
        for t in self.threads:t.join(timeout=.5)

    def run(self,route):
        delay=2
        while not self.stop.is_set():
            with self.hub.lock:
                generation=self.hub.generation;focus=self.hub.focus
                ready=bool(self.hub.universe)
            if not ready or (route=="depth" and not focus):
                self.stop.wait(1);continue
            try:
                with connect(url(route,focus),proxy=None,open_timeout=8,close_timeout=1,max_size=2**20,max_queue=32,ping_interval=20,ping_timeout=20,compression=None) as ws:
                    with self.hub.lock:
                        if route!="broad" and generation!=self.hub.generation:
                            continue
                        self.hub.info[route]["connected"]=True
                    opened=time.monotonic()
                    last=opened
                    while not self.stop.is_set() and time.monotonic()-opened<23*3600:
                        if route!="broad" and generation!=self.hub.generation:break
                        try:raw=ws.recv(timeout=1)
                        except TimeoutError:
                            if time.monotonic()-last>20:raise
                            continue
                        last=time.monotonic();delay=2
                        self.hub.accept(route,json.loads(raw),generation=generation)
            except Exception:
                self.hub.reset(route)
                self.stop.wait(delay);delay=min(60,delay*2)
            else:
                self.hub.reset(route,planned=route!="broad" and generation!=self.hub.generation)
                self.stop.wait(1)
