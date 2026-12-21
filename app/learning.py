"""Shadow-only, versioned probability forecasts. No exchange credentials or orders."""
import json
import math
from collections import Counter,defaultdict
from pathlib import Path
from contextlib import closing
from statistics import fmean
import numpy as np
from fastapi import APIRouter,HTTPException
from .ensemble import NAMES
from .calibration import paired
from .adaptive import Trust, record
from .history import connect

router=APIRouter(prefix='/learning')
KEYS=(*NAMES,'ensemble','range','volatile')
HOURS=(4,24,168,720)


def vector(row):
    p=[row['votes'][s] for s in NAMES]
    values=p+[row['p_up'],max(p)-min(p),float(row['regime']=='volatile')]
    if not all(0<=v<=1 for v in values):
        raise ValueError('Invalid probabilities')
    return values


def train(rows):
    x=np.array([vector(r) for r in rows])
    y=np.array([r['actual'] for r in rows],float)
    if len(np.unique(y))<2:
        return None
    scale=np.maximum(x.std(axis=0),1e-6)
    z=(x-x.mean(axis=0))/scale
    chosen=np.argsort(-abs(z.T@(y-y.mean())),kind='stable')[:4]
    a=np.column_stack([np.ones(len(x)),z[:,chosen]])
    w=np.zeros(5)
    reg=np.diag([.001]+[len(y)*.25]*4)
    for _ in range(20):
        p=1/(1+np.exp(-np.clip(a@w,-30,30)))
        step=np.linalg.solve(a.T@((p*(1-p))[:,None]*a)+reg,a.T@(p-y)+reg@w)
        w-=step
        if max(abs(step))<1e-8:
            break
    return dict(features=[KEYS[i] for i in chosen],mean=x.mean(axis=0)[chosen].tolist(),
                scale=scale[chosen].tolist(),coef=w.tolist())


def probability(model,row):
    if not model:
        return row['p_up']
    x=vector(row)
    logit=model['coef'][0]+sum(w*(x[KEYS.index(k)]-m)/s for k,m,s,w in
            zip(model['features'],model['mean'],model['scale'],model['coef'][1:]))
    return 1/(1+math.exp(-max(-30,min(30,logit))))


def drift(series):
    if len(series)<60:
        return False
    before,after=series[-60:-20],series[-20:]
    change=[fmean(v[i] for v in after)-fmean(v[i] for v in before) for i in range(2)]
    return abs(change[0])>.15 or change[1]>.02


def verdict(losses,monitor=False):
    n=20 if monitor else 40
    if len(losses)<n:
        return None
    delta=[a-b for a,b in losses[:n]] # active minus shadow
    if monitor:
        return 'rollback' if fmean(delta)>.01 else 'retain'
    if (fmean(delta)>.002 and fmean(b for a,b in losses[:n])<.25
        and min(fmean(delta[:20]),fmean(delta[20:]))>0):
        return 'promote'
    return 'reject'


def replay(rows,now,h):
    """Event-time replay. Each observed label is admitted only at known_ms."""
    grouped=defaultdict(list)
    for r in rows:
        if r['ms']<=now:
            grouped[r['ms']].append(r)
    trust=Trust()
    versions={'base':None}
    active='base'
    shadow=None
    monitor=False
    events=[]
    results=[]
    pending=[]
    history=[]
    stats=[]
    losses=[]
    trial=0
    alarm=False
    last=-1
    for t in sorted(set(grouped)|{now}):
        ready=[g for g in pending if g[0]<=t]
        pending=[g for g in pending if g[0]>t]
        for known,origin,group in sorted(ready,key=lambda g:g[:2]):
            # Skip overlapping labels for fitting and performance gates.
            if origin<last:
                continue
            last=origin+h*3600000
            train_rows=[r for r in group if r.get('role','both')!='test']
            checks=[r for r in group if r.get('role','both')!='train']
            if train_rows:
                history.append(train_rows)
            if not checks:
                continue
            trust.settle(checks)
            loss=fmean((r['active_p']-r['actual'])**2 for r in checks)
            stats.append((fmean(r['actual'] for r in checks),loss))
            current=drift(stats)
            if current and not alarm:
                events.append(dict(ms=t,event='drift',active=active))
            alarm=current
            if shadow is not None and group[0]['trial']==trial:
                losses.append((loss,fmean((r['shadow_p']-r['actual'])**2 for r in checks)))
                decision=verdict(losses,monitor)
                if decision:
                    events.append(dict(ms=t,event=decision,active=active,shadow=shadow,
                                       active_brier=fmean(a for a,b in losses),
                                       shadow_brier=fmean(b for a,b in losses)))
                    if decision in ('promote','rollback'):
                        active,shadow=shadow,active
                    monitor=decision=='promote'
                    if not monitor:
                        shadow=None
                    trial+=1
                    losses=[]
        if shadow is None and len(history)>=60:
            model=train([r for batch in history[-240:] for r in batch])
            if model:
                shadow=f'v{len(versions)}'
                versions[shadow]=model
                trial+=1
                events.append(dict(ms=t,event='train',version=shadow,dates=min(len(history),240)))
        batch=[]
        for r in grouped[t]:
            item=dict(r,trial=trial,active=active,shadow=shadow,
                      active_p=probability(versions[active],r),
                      shadow_p=probability(versions[shadow],r) if shadow else None)
            item['adaptive19']=trust.predict(item)
            if r.get('known_ms') is None or r['known_ms']>now:
                item.update(actual=None,known_ms=None)
            elif r['known_ms']<t+h*3600000 or r['actual'] not in (0,1):
                raise ValueError('Premature or invalid label')
            batch.append(item)
            results.append(item)
        if batch and all(r['known_ms'] is not None for r in batch):
            pending.append((max(r['known_ms'] for r in batch),t,batch))
    return dict(trust19=trust.state(active),active=active,shadow=shadow,monitor=monitor,versions=versions,events=events,
                trained_dates=len(history),test_dates=len(stats),trial_dates=len(losses),
                drift=alarm,diagnostics=diagnostics([r for r in results if r.get('role')!='train'])),results


def diagnostics(rows):
    done=[r for r in rows if r['actual'] is not None]
    def score(part):
        return dict(n=len(part),brier=fmean((r['active_p']-r['actual'])**2 for r in part) if part else None,
                    base_brier=fmean((r['p_up']-r['actual'])**2 for r in part) if part else None,
                    up_rate=fmean(r['actual'] for r in part) if part else None)
    return dict(**score(done),pending=len(rows)-len(done),
                sides={s:score([r for r in done if r['decision']==s]) for s in ('LONG','SHORT','HOLD')},
                regime={s:score([r for r in done if r['regime']==s]) for s in ('normal','volatile')},
                blocked_long=dict(Counter(k for r in done if r['p_up']>=.55 and r['decision']=='HOLD' for k in r['reasons'])),
                high=sum(r['p_up']>=.55 for r in done),low=sum(r['p_up']<=.45 for r in done),
                reasons=dict(Counter(k for r in done for k in r['reasons'])),
                votes={s:fmean((r['votes'][s]-r['actual'])**2 for r in done) for s in NAMES} if done else {})


@router.get('/report')
def report():
    return json.loads(Path(__file__).with_name('learning.json').read_text())


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS issued19(
        h INTEGER, anchor INTEGER, symbol TEXT, learned REAL, adaptive REAL,
        weight REAL, version TEXT, PRIMARY KEY(h,anchor,symbol)) WITHOUT ROWID""")
    db.execute("""CREATE TABLE IF NOT EXISTS shadow_log(
        h INTEGER,anchor INTEGER,symbol TEXT,issued INTEGER,payload TEXT,
        known INTEGER,outcome INTEGER,PRIMARY KEY(h,anchor,symbol))""")
    db.execute("""CREATE TABLE IF NOT EXISTS shadow_state(
        h INTEGER PRIMARY KEY,updated INTEGER,state TEXT)""")


def ingest(db,snapshot):
    inserted=set()
    anchor=snapshot['as_of_ms']
    issued=snapshot['generated_ms']
    if not anchor<=issued<anchor+14400000:
        raise ValueError('Stale snapshot')
    for h,group in snapshot['hours'].items():
        if int(h) not in HOURS:
            raise ValueError('Invalid horizon')
        for symbol,r in group.items():
            vector(r)
            if r['as_of_ms']!=anchor:
                raise ValueError('Wrong anchor')
            cursor=db.execute('INSERT OR IGNORE INTO shadow_log VALUES(?,?,?,?,?,NULL,NULL)',
                       (int(h),anchor,symbol,issued,json.dumps(r,allow_nan=False)))
            if cursor.rowcount:
                inserted.add((int(h),anchor,symbol))
    return inserted


def update(db,now,snapshot=None):
    comparisons={}
    schema(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        inserted=set()
        if snapshot:
            if snapshot['generated_ms']>now:
                raise ValueError('Future snapshot')
            inserted={k for k in ingest(db,snapshot) if now < k[1]+14400000}
        for h in HOURS:
            rows=[]
            for t,s,issued,raw,known,y in db.execute(
                'SELECT anchor,symbol,issued,payload,known,outcome FROM shadow_log WHERE h=? ORDER BY anchor,symbol',(h,)).fetchall():
                due=t+h*3600000
                if known is None and due<=now:
                    closes=db.execute("""SELECT close FROM candles WHERE symbol=? AND interval='4h'
                        AND end_ms IN (?,?) ORDER BY end_ms""",(s,t-1,due-1)).fetchall()
                    if len(closes)==2 and all(math.isfinite(x[0]) and x[0]>0 for x in closes):
                        known=now
                        y=int(closes[1][0]>closes[0][0])
                        db.execute('UPDATE shadow_log SET known=?,outcome=? WHERE h=? AND anchor=? AND symbol=?',
                                   (known,y,h,t,s))
                rows.append(dict(json.loads(raw),ms=t,symbol=s,issued=issued,known_ms=known,actual=y))
            result,log=replay(rows,now,h)
            result['live19']=record(db,h,log,inserted)
            result['latest']=log[-30:]
            result['comparison18']=comparisons[str(h)]=paired(log)
            db.execute('INSERT OR REPLACE INTO shadow_state VALUES(?,?,?)',(h,now,json.dumps(result,allow_nan=False)))
    return comparisons


@router.get('/current')
def current():
    with closing(connect()) as db:
        schema(db)
        return dict(trading=False,hours={str(h):dict(updated=ms,**json.loads(data))
                    for h,ms,data in db.execute('SELECT * FROM shadow_state')})


@router.get('/journal/{hours}')
def journal(hours:int,limit:int=50):
    if hours not in HOURS or not 1<=limit<=500:
        raise HTTPException(422,'Invalid horizon or limit')
    with closing(connect()) as db:
        schema(db)
        return [dict(json.loads(raw),symbol=s,issued=issued,known_ms=known,actual=y)
                for raw,s,issued,known,y in db.execute("""SELECT payload,symbol,issued,known,outcome
                FROM shadow_log WHERE h=? ORDER BY anchor DESC,symbol LIMIT ?""",(hours,limit))]


from fastapi.responses import HTMLResponse


@router.get("/dashboard",response_class=HTMLResponse)
def dashboard():
    return Path(__file__).with_name("learning.html").read_text()


if __name__=='__main__':
    import time
    from .scanner import path
    with closing(connect()) as db:
        file=path().with_name('ensemble_current.json')
        update(db,int(time.time()*1000),json.loads(file.read_text()) if file.exists() else None)
