"""Local bounded replay tape. Never records keys, HTTP parameters or account data."""
from contextlib import closing
import json
import zlib
from .history import connect

def schema(db):
    db.execute("CREATE TABLE IF NOT EXISTS demo170_minutes(bucket INTEGER PRIMARY KEY,stamp INTEGER,data BLOB)")
    db.execute("CREATE TABLE IF NOT EXISTS demo160_tape(stamp INTEGER PRIMARY KEY, data BLOB NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS demo160_events(id INTEGER PRIMARY KEY, stamp INTEGER, symbol TEXT, stage TEXT, reason TEXT, elapsed INTEGER)")

def record(stamp,rows):
    if not rows:return
    data=[]
    for sym,row in rows.items():
        b=row.get("book");m=row.get("mark")
        data.append([sym,[b.stamp,b.bid,b.ask,b.bid_qty,b.ask_qty,b.seq] if b else None,
                     [m["time"],m["markPrice"],m["lastFundingRate"]] if m else None,
                     row.get("flow"),row.get("depth"),row.get("samples",[])[-33:]])
    blob=zlib.compress(json.dumps(data,allow_nan=False,separators=(",",":")).encode(),2)
    with closing(connect()) as db,db:
        db.execute("PRAGMA busy_timeout=100")
        schema(db)
        db.execute("INSERT OR REPLACE INTO demo160_tape VALUES(?,?)",(stamp,blob))
        # Retain one sample per minute for longer comparisons without 24h of full depth.
        db.execute("INSERT OR IGNORE INTO demo170_minutes VALUES(?,?,?)",(stamp//60000,stamp,blob))
        db.execute("DELETE FROM demo170_minutes WHERE bucket<?",(stamp//60000-1440,))
        db.execute("DELETE FROM demo160_tape WHERE stamp<?",(stamp-3600000,))

def event(stamp,symbol,stage,reason,elapsed):
    with closing(connect()) as db,db:
        db.execute("PRAGMA busy_timeout=100")
        schema(db)
        db.execute("INSERT INTO demo160_events(stamp,symbol,stage,reason,elapsed) VALUES(?,?,?,?,?)",
                   (stamp,symbol,stage,str(reason)[:180],elapsed))
        db.execute("DELETE FROM demo160_events WHERE id<=(SELECT MAX(id)-3000 FROM demo160_events)")

def recent(db):
    schema(db)
    return [dict(at=a,symbol=s,stage=k,reason=r,elapsed=ms) for a,s,k,r,ms in
            db.execute("SELECT stamp,symbol,stage,reason,elapsed FROM demo160_events ORDER BY id DESC LIMIT 30")]

def attempts(db):
    return [dict(at=a,symbol=s,stage=k,reason=r,elapsed=ms) for a,s,k,r,ms in
            db.execute("SELECT stamp,symbol,stage,reason,elapsed FROM demo160_events WHERE symbol!='*' ORDER BY id DESC LIMIT 100")]
