"""Offline audit. Never imports the signed executor or contacts the exchange."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import zlib
import os
from app import edge170, active140, intelligence160 as intel, position150 as policy
from app.stream120 import Book
from decimal import Decimal as D

def audit(db):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "demo110_trades" not in tables:return {"journal":"missing"}
    rows=[json.loads(raw) for raw, in db.execute("SELECT payload FROM demo110_trades ORDER BY opened DESC")]
    groups={}
    for t in rows:
        v=t.get("engine_version","legacy")
        groups.setdefault(v,[]).append(t)
    result={}
    for version,ts in groups.items():
        settled=[t for t in ts if t.get("net") is not None]
        result[version]=dict(intents=len(ts),settled=len(settled),fee=policy.fee_metrics(ts),
            net=str(sum((D(t["net"]) for t in settled),D(0))),
            verified=sum(bool(t.get("verified_ms")) for t in ts),
            recovered=dict(Counter(t["recovery_reason"] for t in ts if t.get("recovery_reason"))),
            faults=dict(Counter(t["execution_fault"] for t in ts if t.get("execution_fault"))),
            losses_by_fault=dict(Counter("technical" if t.get("execution_fault") else "unclassified" if version not in ("1.6.1","1.7.0","1.8.0","1.8.1","1.8.2","1.8.3") else "other" for t in settled if D(t["net"])<0)),
            pending=[{k:t.get(k) for k in ("symbol","state","submission_code","lookup_error","execution_fault","not_found_checks")} for t in ts if t.get("state")!="done"],
            pre_fee=str(sum((D(t["net"])+D(t["fees"]) for t in settled if "fees" in t),D(0))),
            tp_review=[{k:t.get(k) for k in ("symbol","entry","target","exit_price","gross_pnl","fees","net","tp_anomaly","target_gap")} for t in settled if t.get("exit_reason")=="exchange_take_profit" and D(t["net"])<=0],
            exits=dict(Counter(t.get("exit_reason","unknown") for t in settled)),
            recent=[{k:t.get(k) for k in ("symbol","strategy","direction","gross_pnl","fees","funding","net","exit_reason","mfe_net","mae_net")} for t in settled[:5]])
    if "demo160_events" in tables:
        result["recent_attempts"]=[dict(stage=k,reason=r,n=n,mean_ms=round(m)) for k,r,n,m in db.execute(
            "SELECT stage,reason,count(*),avg(elapsed) FROM demo160_events GROUP BY stage,reason ORDER BY count(*) DESC LIMIT 30")]
    if "research180" in tables:
        result["virtual180"]=[dict(symbol=sym,strategy=name,side=side,horizon=h,gate=g,n=n,average=v,opposite=r,coverage=p) for sym,name,side,h,g,n,v,r,p in db.execute("SELECT symbol,strategy,side,horizon,gate,count(*),avg(net),avg(reverse),avg(net>0) FROM research180 GROUP BY 1,2,3,4,5 ORDER BY count(*) DESC LIMIT 50")]
    return result

def tape(db,minutes=False):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='demo160_tape'").fetchone():
        return {"frames":0,"reason":"no v1.6 recording"}
    counts=Counter();stamps=[];pending={}
    table="demo170_minutes" if minutes else "demo160_tape"
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():return {"frames":0}
    for stamp,blob in db.execute("SELECT stamp,data FROM "+table+" ORDER BY stamp"):
        stamps.append(stamp)
        for sym,b,m,flow,depth,samples in json.loads(zlib.decompress(blob)):
            row=dict(book=Book(sym,*b) if b else None,mark=dict(time=m[0],symbol=sym,markPrice=m[1],lastFundingRate=m[2]) if m else None,flow=flow,depth=depth,samples=samples)
            for label,fn in (("v1.5",active140.evaluate),("v1.6",intel.evaluate)):
                d=fn(row,"active",stamp,.0005,.0005).decision
                counts[label+"_"+d.side]+=1
                if label=="v1.6" and d.side!="HOLD":
                    counts["v1.7_proxy_"+edge170.assess(row,d)["reason"]]+=1
                k=(sym,label)
                if k in pending:
                    then,prior=pending.pop(k)
                    if stamp-then<=1800:
                        counts[label+"_rechecks"]+=1
                        if (d.side,d.strategy)==prior:counts[label+"_same_winner"]+=1
                if d.side!="HOLD":pending[k]=(stamp,(d.side,d.strategy))
    return dict(frames=len(stamps),seconds=(stamps[-1]-stamps[0])/1000 if stamps else 0,
                observation_counts=dict(counts),note="Fixed fee, v1.7 proxy without broad context/experience, no fills")

def history(folder):
    """Four-hour pattern test, not a replay of second-level liquidity."""
    totals=Counter();sums=Counter();by_symbol={}
    for path in sorted(folder.glob("*USDT.json")):
        bars,funding=json.loads(path.read_text())
        if any(b[0]-a[0]!=14400000 for a,b in zip(bars,bars[1:])):raise ValueError(path.name+" gap")
        counts=Counter();rates=sorted((int(x["fundingTime"]),float(x["fundingRate"])) for x in funding)
        closes=[float(b[4]) for b in bars]
        for i in range(30,len(bars)-1):
            regime,ideas=intel.patterns(closes[i-30:i+1])
            future=bars[i+1]
            start,end=future[0],future[6]
            entry,exit=float(future[1]),float(future[4])
            fee=.0005*(1+exit/entry)
            slip=.0005*(1+exit/entry)
            fund=sum(rate for t,rate in rates if start<t<=end)
            for name,move,_ in ideas:
                if move==0:continue
                sign=1 if move>0 else -1
                gross=sign*(exit/entry-1)
                net=gross-fee-slip-sign*fund
                key=name+("_long" if sign==1 else "_short")
                counts[key]+=1;sums[key]+=net
                counts["positive_net"]+=int(net>0)
            counts["bars_evaluated"]+=1
        totals.update(counts)
        by_symbol[path.stem]=dict(bars=len(bars),start=bars[0][0],end=bars[-1][6],
            signals=sum(v for k,v in counts.items() if k.endswith(("_long","_short"))))
    if not by_symbol:raise ValueError("No local raw71 files")
    return dict(method="4h patterns only, next bar open to close, overlapping independent signals; fee and slippage 5bp each per side, funding inside bar at entry notional",symbols=by_symbol,counts=dict(totals),
        mean_net_bps={k:round(10000*v/totals[k],3) for k,v in sums.items()})

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("history","audit","tape","minutes"))
    parser.add_argument("--db",type=Path,default=Path(os.getenv("BQA_DB","data/forecasts.sqlite")))
    parser.add_argument("--raw",type=Path,default=Path("raw71"))
    args=parser.parse_args()
    if args.mode=="history":result=history(args.raw)
    else:
        with closing(sqlite3.connect(args.db.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            result=audit(db) if args.mode=="audit" else tape(db,args.mode=="minutes")
    print(json.dumps(result,indent=2,ensure_ascii=False))
