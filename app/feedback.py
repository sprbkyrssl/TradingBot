"""Offline forecast feedback. Python 3.10+, UTC epoch seconds, decimal returns."""
import sqlite3
from statistics import median, mean
from math import isfinite

def signal(r, band):
    return 'LONG' if r > band else 'SHORT' if r < -band else 'HOLD'

class Feedback:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS forecasts(
        model TEXT, symbol TEXT, hours INTEGER, issued INTEGER, entry REAL,
        predicted REAL, band REAL, observed INTEGER, closing REAL,
        PRIMARY KEY(model,symbol,hours,issued))""")

    def close(self):
        self.db.close()

    def record(self, model, symbol, hours, issued, entry, predicted, band):
        if (not model or not symbol or type(hours)!=int or hours<=0 or
            type(issued)!=int or issued<0 or not all(map(isfinite,(entry,predicted,band)))
            or entry<=0 or predicted<=-1 or band<0):
            raise ValueError("invalid forecast")
        with self.db:
            self.db.execute("INSERT INTO forecasts VALUES(?,?,?,?,?,?,?,NULL,NULL)",
                            (model,symbol,hours,issued,entry,predicted,band))

    def settle(self, model, symbol, hours, issued, close_time, closing, observed):
        if (close_time != issued+hours*3600 or type(observed)!=int or
            observed<close_time or not isfinite(closing) or closing<=0):
            raise ValueError("expected confirmed target close")
        with self.db:
            n=self.db.execute("""UPDATE forecasts SET closing=?, observed=?
                WHERE model=? AND symbol=? AND hours=? AND issued=? AND observed IS NULL""",
                (closing,observed,model,symbol,hours,issued)).rowcount
            if n!=1:
                raise ValueError("unknown or already settled forecast")

    def review(self, model, symbol, hours, now, train=30, test=20):
        """Rolling simulation on non-overlapping intervals. Never changes production."""
        if train<1 or test<1:
            raise ValueError("positive window required")
        rows=self.db.execute("""SELECT issued, predicted, closing/entry-1, band, observed
            FROM forecasts WHERE model=? AND symbol=? AND hours=? AND observed<=?
            ORDER BY issued""",(model,symbol,hours,now)).fetchall()
        history=[]
        pairs=[]
        errors={}
        next_start=0
        for t,p,y,b,seen in rows:
            key=signal(p,b)+' → '+signal(y,b)
            errors[key]=errors.get(key,0)+1
            if t<next_start:
                continue
            next_start=t+hours*3600
            known=[e for s,e in history if s<t][-train:]
            if len(known)==train:
                candidate=max(-1,p+median(known))
                pairs.append((p,candidate,y,b))
            history.append((seen,y-p))
        result=dict(settled=len(rows),directions=errors,comparisons=len(pairs),
                    status='INSUFFICIENT_DATA')
        if len(pairs)<test:
            return result
        sample=pairs[-test:]
        def score(i):
            return dict(mae=mean(abs(r[i]-r[2]) for r in sample),
                        accuracy=mean(signal(r[i],r[3])==signal(r[2],r[3]) for r in sample))
        base,alt=score(0),score(1)
        better=alt['mae']<base['mae'] and alt['accuracy']>=base['accuracy']
        result.update(base=base,candidate=alt,evaluated=test,
                      status='REVIEW_CANDIDATE' if better else 'KEEP_BASE')
        if better and len([e for s,e in history if s<now])>=train:
            result['shadow_offset']=median([e for s,e in history if s<now][-train:])
        return result
