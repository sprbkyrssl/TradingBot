"""Causal observations of candidates, including rejected signals. No order API."""
import json,math
from collections import deque,defaultdict
from contextlib import closing
from .history import connect

import heapq,itertools
H=(5,15,30,60,180,300,600,900,1800,3600,14400)
def features(r,d):
    sign=1 if d.side=="LONG" else -1
    prices=[(a+b)/2 for _,a,b in r['samples'][-31:]]
    low,high=min(prices),max(prices)
    last=prices[-1]
    span=max(high-low,last*1e-8)
    location=(last-low)/span if sign==1 else (high-last)/span
    recent=sign*(last/prices[-3]-1)
    prior=sign*(prices[-3]/prices[0]-1)
    pullback=(1-location)*span/last
    btc,eth=(sign*r.get(k,{}).get("60",0) for k in ("btc","eth"))
    pressure=sign*r['depth']
    flow=sign*r['flow']
    persistence=sign*r.get('persistence',r['depth'])
    level=max(prices[:-2]) if sign==1 else min(prices[:-2])
    failed=sign*(prices[-2]-level)>0 and sign*(last-level)<=0
    gate="pass"
    if btc<-.002 and eth<-.002:gate="market_reversal"
    elif failed and d.strategy!="mean_reversion":gate="failed_breakout"
    elif prior>.003 and recent<=0 and location>.75:gate="exhausted"
    elif pressure<-.1 and persistence<-.1:gate="depth_reversal"
    elif pullback>.002 and recent<=0 and d.strategy!="mean_reversion":gate="pullback_unconfirmed"
    elif sign<0 and location<.15 and flow<.25 and recent<=0:gate="support_rebound"
    elif sign>0 and location<.15 and flow<.25 and recent<=0:gate="resistance_rejection"
    x=[100*recent,100*prior,location,100*pullback,flow,pressure,persistence,100*btc,100*eth,100*d.stressed_cost,100*d.gross_move]
    return gate,x

def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS research180(
      stamp INTEGER,symbol TEXT,side INTEGER,strategy TEXT,horizon INTEGER,gate TEXT,
      features TEXT,net REAL,reverse REAL, PRIMARY KEY(stamp,symbol,side,strategy,horizon))""")

class Observer:
    def __init__(self):
        self.queue=[]
        self.serial=itertools.count()
        self.groups=[]
        self.coverage=[]
        self.dropped=0
        self.next={}
        self.errors=0
        self.report=[]
        self.last=0
    def step(self,now,rows,ideas,stats,broad=None):
        from .edge170 import assess
        batch=[]
        retry=[]
        while self.queue and self.queue[0][0]<=now:
            due,seq,item=heapq.heappop(self.queue)
            start,sym,side,name,h,gate,x,mid,cost=item
            lag=now-start-h*1000
            if lag>2000:
                self.dropped+=1;continue
            book=rows.get(sym,{}).get('book')
            if h>300 and broad and (not book or book.stamp<due):book=broad.get(sym)
            if lag<0 or not book or not start+h*1000<=book.stamp<=now:
                retry.append((due,seq,item));continue
            move=side*(book.mid/mid-1)
            batch.append((*item[:7],move-cost,-move-cost))
        for entry in retry:heapq.heappush(self.queue,entry)
        for sym,d in ideas:
            if now<self.next.get(sym,0):continue
            r=rows[sym];book=r['book']
            if not book or not 0<=now-book.stamp<=1500:continue
            gate,x=features(r,d)
            if gate=="pass":gate=assess(r,d,stats)["reason"]
            vector=json.dumps(x)
            for h in H:
                if len(self.queue)>=60000:
                    self.dropped+=1;continue
                item=(now,sym,1 if d.side=="LONG" else -1,d.strategy,h,gate,vector,book.mid,d.stressed_cost)
                heapq.heappush(self.queue,(now+h*1000,next(self.serial),item))
            self.next[sym]=now+30000
        if not batch and now-self.last<60000:return
        with closing(connect()) as db,db:
            schema(db)
            db.executemany("INSERT OR IGNORE INTO research180 VALUES(?,?,?,?,?,?,?,?,?)",batch)
            if now-self.last>=60000:
                db.execute("DELETE FROM research180 WHERE stamp<(SELECT stamp FROM research180 ORDER BY stamp DESC LIMIT 1 OFFSET 300000)")
                self.report=list(db.execute("SELECT horizon,side,count(*),avg(net),avg(reverse),avg(net>0) FROM research180 GROUP BY horizon,side"))
                self.groups=list(db.execute("SELECT horizon,gate='pass',count(*),avg(net),avg(net>0) FROM research180 GROUP BY horizon,gate='pass' ORDER BY horizon"))
                self.coverage=list(db.execute("SELECT side,count(*),max(stamp)-min(stamp) FROM research180 WHERE horizon=60 GROUP BY side"))
                self.last=now
