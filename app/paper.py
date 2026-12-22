"""Single local paper account. All external requests are public market data."""
import json
import time
import logging
import os
import threading
import subprocess
import sys
from pathlib import Path
from contextlib import closing
from typing import Literal
from decimal import Decimal as D
from collections import deque

import httpx
from fastapi import APIRouter, HTTPException, Request
from .history import connect
from .market import STEP, market, closed_bars, require
from .scanner import path
from .risk import Account, Bar, Rules, Signal

router=APIRouter(prefix='/paper')
MIN=60000
DAY=86400000
ROOT=Path(__file__).resolve().parents[1]
log=logging.getLogger('paper')


def now_ms():
    return int(time.time()*1000)


class Paper(Account):
    def __init__(self):
        super().__init__(Rules())
        self.mode='analysis'
        self.auto=False
        self.source='ensemble'
        self.started=0
        self.processed=0
        self.cursor=0
        self.marks={}
        self.problem=''
        self.analysis_status='idle'
        self.checked=0
        self.ms=0

    def encode(self):
        def default(obj):
            if isinstance(obj,D):
                return {'decimal':str(obj)}
            if isinstance(obj,deque):
                return [b.model_dump(mode='json') for b in obj]
            raise TypeError(type(obj))
        return json.dumps({k:v for k,v in vars(self).items() if k not in ('r','events')},
                          default=default,allow_nan=False)

    @classmethod
    def decode(cls,raw):
        a=cls()
        data=json.loads(raw,object_hook=lambda x:D(x['decimal']) if set(x)=={'decimal'} else x)
        a.__dict__.update(data)
        a.history={s:deque((Bar(**b) for b in rows),maxlen=43) for s,rows in a.history.items()}
        return a

    def control(self,cmd,now):
        self.ms=now
        if cmd=='scan':
            if self.mode!='stopped':
                self.mode='analysis'
            self.auto=True
        elif cmd in ('start','adaptive'):
            source = 'adaptive' if cmd=='adaptive' else 'ensemble'
            if source != self.source and (self.positions or self.mode=='running'):
                raise HTTPException(409,'Pause and wait for all positions to close')
            self.source = source
            if self.mode=='stopped' or self.halt in ('drawdown','kill'):
                raise HTTPException(409,'Account locked')
            if self.mode!='running':
                self.started=now
            self.mode='running'
            self.auto=True
        elif cmd=='pause':
            if self.mode!='stopped':
                self.mode='paused'
        elif cmd=='stop':
            self.mode='stopped'
            self.auto=False
            self.halt='kill'
            self.guard(self.marks)
        elif cmd=='analysis':
            self.auto=False
            if self.mode!='stopped':
                self.mode='analysis'
        else:
            raise ValueError(cmd)
        self.events.append(dict(event='control',reason=cmd,ms=now))

    def admit(self,report,prices,histories,at):
        anchor=report['as_of_ms']
        generated=report['generated_ms']
        if (self.mode!='running' or self.halt or self.processed>=anchor or
            anchor!=at//STEP*STEP or not max(anchor,self.started)<=generated<=at or
            at-generated>15*MIN or report.get('trading') is not False):
            return
        self.ms=at
        self.processed=anchor
        seen=set()
        holds = {}
        total = 0
        for h in (('12',) if self.source=='adaptive' else ('4','24','168','720')):
            for s,r in report['hours'].get(h,{}).items():
                total += 1
                if r['decision']=='HOLD':
                    for reason in set(r.get('reasons') or ['HOLD']):
                        holds[reason] = holds.get(reason,0)+1
                    continue
                if s in seen:
                    continue
                seen.add(s)
                signal=Signal(symbol=s,side=r['decision'],hours=int(h))
                if s not in prices or s not in histories or r['as_of_ms']!=anchor:
                    raise ValueError('Missing signal data')
                self.history[s]=histories[s]
                self.marks[s]=prices[s]
                reason=self.enter(signal,self.marks)
                if reason:
                    self.events.append(dict(event='reject',symbol=s,ms=at,reason=reason))
                else:
                    self.positions[s]['source']=self.source
                    self.positions[s]['hours']=int(h)
                    self.events[-1]['hours']=int(h)
        self.guard(self.marks)
        self.events.append(dict(event='batch',source=self.source,ms=at,candidates=len(seen),
                                evaluated=total,holds=holds,missing=len(report.get('missing',{}))))

    def minute(self,start,bars):
        if start!=self.cursor or not self.positions.keys()<=bars.keys():
            raise ValueError('Missing minute')
        self.ms=start
        if start%DAY==0:
            self.day_start=self.equity(self.marks)
            if self.halt in ('daily','leverage'):
                self.halt=None
        for s,p in self.positions.items():
            b=bars[s]
            self.marks[s]=b.open
            flow=-p['d']*p['q']*b.open*b.funding
            self.cash+=flow
            self.funding+=flow
            p['funding']+=flow
        self.guard(self.marks)
        for s,p in list(self.positions.items()):
            b=bars[s]
            d=p['d']
            worse,better=(b.low,b.high) if d==1 else (b.high,b.low)
            if d*(b.open-p['stop'])<=0:
                self.close(s,b.open,'gap_stop')
            elif d*(b.open-p['target'])>=0:
                self.close(s,p['target'],'target')
            elif d*(worse-p['stop'])<=0:
                self.close(s,p['stop'],'stop')
            elif d*(better-p['target'])>=0:
                self.close(s,p['target'],'target')
            else:
                self.marks[s]=b.close
        self.ms=self.cursor=start+MIN
        for s,p in list(self.positions.items()):
            if self.ms>=p['expires']:
                self.close(s,self.marks[s],'expiry')
        self.guard(self.marks)
        if self.halt=='drawdown':
            self.mode='stopped'

    def summary(self):
        return dict(trading=False,source=self.source,mode=self.mode,auto=self.auto,analysis_status=self.analysis_status,
                    cash=str(self.cash),equity=str(self.equity(self.marks)),fees=str(self.fees),
                    funding=str(self.funding),slippage=str(self.slippage),drawdown=str(self.max_dd),
                    checked=self.checked,cursor=self.cursor,processed=self.processed,halt=self.halt,
                    problem=self.problem,positions={s:dict(**p,mark=self.marks[s],
                    unrealized=(self.marks[s]-p['entry'])*p['d']*p['q']) for s,p in self.positions.items()})


def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS paper_state(id INTEGER PRIMARY KEY,rev INTEGER,payload TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS paper_events(id INTEGER PRIMARY KEY,payload TEXT)')


def load():
    with closing(connect()) as db:
        schema(db)
        row=db.execute('SELECT rev,payload FROM paper_state WHERE id=1').fetchone()
        return (row[0],Paper.decode(row[1])) if row else (0,Paper())


def commit(rev,a):
    with closing(connect()) as db,db:
        schema(db)
        db.execute('BEGIN IMMEDIATE')
        cur=db.execute('SELECT rev FROM paper_state WHERE id=1').fetchone()
        if (cur[0] if cur else 0)!=rev:
            return False
        db.execute('INSERT OR REPLACE INTO paper_state VALUES(1,?,?)',(rev+1,a.encode()))
        db.executemany('INSERT INTO paper_events(payload) VALUES(?)',
                       [(json.dumps(e,default=str),) for e in a.events])
        a.events.clear()
        return True


def change(fn):
    for _ in range(8):
        rev,a=load()
        fn(a)
        if commit(rev,a):
            return
    raise HTTPException(409,'Retry')


def pack(row,rate=0):
    return Bar(open=row[1],high=row[2],low=row[3],close=row[4],funding=rate)


def advance(a,report,fetch,now):
    end=(now-2000)//MIN*MIN
    if a.positions:
        if end<=a.cursor:
            return
        end=min(end,a.cursor+500*MIN)
        series={}
        for s in a.positions:
            rows=fetch('klines',symbol=s,interval='1m',startTime=a.cursor,endTime=end-1,limit=500)
            require(len(rows)==(end-a.cursor)//MIN)
            rates={}
            if a.cursor//3600000!=(end-1)//3600000 or a.cursor%3600000==0:
                for x in fetch('fundingRate',symbol=s,startTime=a.cursor,endTime=end-1,limit=100):
                    require(x['symbol']==s and a.cursor<=x['fundingTime']<end)
                    rates[x['fundingTime']//MIN*MIN]=x['fundingRate']
            series[s]={}
            for i,row in enumerate(rows):
                t=a.cursor+i*MIN
                require(row[0]==t and row[6]==t+MIN-1)
                series[s][t]=pack(row,rates.get(t,0))
        while a.cursor<end and a.positions:
            a.minute(a.cursor,{s:series[s][a.cursor] for s in a.positions})
        if end<(now-2000)//MIN*MIN and a.positions:
            return
    if end<a.cursor:
        raise ValueError('Clock moved backwards')
    if not a.positions and a.cursor//DAY<end//DAY:
        a.day_start=a.cash
        if a.halt in ('daily','leverage'):
            a.halt=None
    a.cursor=end
    wanted=set()
    if (report and a.mode=='running' and report['as_of_ms']>a.processed
        and report['as_of_ms']==end//STEP*STEP and a.started<=report['generated_ms']<=end
        and end-report['generated_ms']<=15*MIN):
        wanted={s for group in report['hours'].values() for s,r in group.items() if r['decision']!='HOLD'}
    history={}
    prices={}
    for s in sorted(wanted|set(a.positions)):
        old=a.positions.get(s)
        if not wanted and old and old.get('atr_boundary')==end//STEP:
            continue
        bars=closed_bars(fetch('klines',symbol=s,interval='4h',endTime=end//STEP*STEP-1,limit=43),end)
        require(len(bars)==43)
        history[s]=deque((Bar(**{k:b[k] for k in ('open','high','low','close')}) for b in bars),maxlen=43)
        if old:
            a.history[s]=history[s]
            if old.get('atr_boundary')!=end//STEP:
                d=old['d']
                level=history[s][-1].close-d*a.r.atr_multiple*a.atr(s)
                old['stop']=d*max(d*old['stop'],d*level)
                old['atr_boundary']=end//STEP
        if s in wanted:
            row=fetch('klines',symbol=s,interval='1m',startTime=end-MIN,endTime=end-1,limit=1)[0]
            require(row[0]==end-MIN and row[6]==end-1)
            prices[s]=pack(row).close
    if report:
        a.admit(report,prices,history,end)
        for p in a.positions.values():
            p.setdefault('atr_boundary',end//STEP)
    a.history={s:a.history[s] for s in a.positions}
    a.marks={s:a.marks[s] for s in a.positions}


def paper_report(account, report):
    if not report or account.source != 'adaptive' or account.mode != 'running':
        return report
    research = report.get('research21') or {}
    completed = research.get('completed_ms')
    anchor = report['as_of_ms']
    if (research.get('error') or report.get('trading') is not False
            or not isinstance(completed,int)
            or not max(anchor,account.started) <= report['generated_ms'] <= completed < anchor+STEP):
        return None
    decisions = {}
    for symbol,row in research.get('technical22',{}).items():
        plan = row.get('study30',{}).get('plan',{})
        side = plan.get('side')
        if side not in ('LONG','SHORT','HOLD'):
            continue
        if side != 'HOLD':
            p = plan.get('p_up')
            threshold = plan.get('threshold')
            if (not isinstance(p,(float,int)) or not 0<=p<=1
                    or threshold not in (.52,.55,.58) or plan.get('examples',0)<20
                    or (p if side=='LONG' else 1-p)<threshold):
                continue
        decisions[symbol] = dict(as_of_ms=anchor, decision=side,
                                 reasons=[plan.get('reason','HOLD')])
    if not decisions:
        return None
    return dict(trading=False,as_of_ms=anchor,generated_ms=completed,
                hours={'12':decisions},missing=research.get('missing',{}))


def read_report():
    f=path().with_name('ensemble_current.json')
    return json.loads(f.read_text()) if f.exists() else None


def step():
    rev,a=load()
    if not a.positions and a.mode!='running':
        return
    try:
        report=paper_report(a,read_report())
        now=now_ms()
        if not a.positions and a.halt and a.cursor//DAY<now//DAY:
            advance(a,None,None,now)
            commit(rev,a)
            return
        if not a.positions and (not report or report['as_of_ms']<=a.processed or report['generated_ms']<a.started or now-report['generated_ms']>16*MIN):
            return
        with httpx.Client(base_url='https://fapi.binance.com/fapi/v1/',timeout=12) as client:
            def fetch(route,**params):
                with market.lock:
                    return market.get(client,route,**params)
            advance(a,report,fetch,now)
        if a.halt=='drawdown':
            a.mode='stopped'
        a.problem=''
        a.checked=now_ms()
        commit(rev,a)
    except Exception as exc:
        log.exception('Paper update failed')
        change(lambda state:setattr(state,'problem',type(exc).__name__))


def monitor(stop):
    while not stop.is_set():
        try:
            step()
        except Exception:
            log.exception('Paper worker')
        stop.wait(15)


def analysis(stop):
    attempted=0
    while not stop.is_set():
        try:
            _,a=load()
            now=now_ms()
            if not a.auto:
                attempted=0
            if a.auto and now>=attempted:
                report=paper_report(a,read_report())
                if (report and report['as_of_ms']==now//STEP*STEP and
                    (a.mode!='running' or report['generated_ms']>=a.started)):
                    if a.analysis_status!='ready':
                        change(lambda x:setattr(x,'analysis_status','ready'))
                else:
                    attempted=now+600000
                    for stage,cmd in [('scanning',['-m','app.scanner']),('forecasting',['scan8.py'])]:
                        change(lambda x:setattr(x,'analysis_status',stage))
                        proc=subprocess.Popen([sys.executable,*cmd],cwd=ROOT,env={**os.environ,'BQA_DB':str(Path(os.getenv('BQA_DB','data/forecasts.sqlite')).resolve())})
                        deadline=time.monotonic()+900
                        while proc.poll() is None:
                            if stop.wait(1) or time.monotonic()>deadline or not load()[1].auto:
                                proc.terminate()
                                proc.wait(timeout=10)
                                break
                        if proc.returncode!=0:
                            raise RuntimeError(stage)
                    if a.source=='adaptive' and a.mode=='running' and not paper_report(a,read_report()):
                        raise RuntimeError('Missing adaptive forecast')
                    change(lambda x:setattr(x,'analysis_status','ready'))
                    attempted=0
            if not a.auto and a.analysis_status!='idle':
                change(lambda x:setattr(x,'analysis_status','idle'))
        except Exception:
            log.exception('Automatic analysis failed')
            try:
                change(lambda x:setattr(x,'analysis_status','error'))
            except Exception:
                log.exception('Status update failed')
        stop.wait(5)


def activity(account, now):
    boundary = now // STEP * STEP
    with closing(connect()) as db:
        rows = db.execute("""SELECT json_extract(payload,'$.event'),count(*),
            sum(coalesce(json_extract(payload,'$.candidates'),0)),
            max(json_extract(payload,'$.ms')) FROM paper_events
            WHERE json_extract(payload,'$.ms') BETWEEN ? AND ? GROUP BY 1""",
            (now-DAY,now)).fetchall()
    stats = {kind:(count,total,last) for kind,count,total,last in rows}
    batches, candidates, last = stats.get('batch',(0,0,None))
    if account.problem or account.analysis_status=='error':
        message='Ошибка обработки. Проверьте журнал сервера'
    elif not account.auto or account.mode!='running' or account.halt:
        message='Новые виртуальные входы отключены'
    elif account.processed != boundary:
        message=('Пропущено обновление за текущие 4 часа' if now-boundary>=16*MIN
                 else 'Ожидание нового расчёта')
    elif not batches:
        message='Ожидание записи в журнале'
    else:
        message='Расчёт обработан'
        if not candidates:
            message+=' · за сутки сигналов для входа нет'
    return dict(message=message,batches=batches,candidates=candidates,last=last,
                entries=stats.get('entry',(0,))[0],rejects=stats.get('reject',(0,))[0])


@router.get('/status')
def status():
    rev,a=load()
    with closing(connect()) as db:
        events=[json.loads(r[0]) for r in db.execute(
            'SELECT payload FROM paper_events ORDER BY id DESC LIMIT 100')]
    return dict(**a.summary(),revision=rev,events=events,activity=activity(a,now_ms()))


@router.post('/{cmd}')
def control(cmd:Literal['scan','start','adaptive','pause','stop','analysis'],request:Request):
    if request.headers.get('X-Paper')!='virtual':
        raise HTTPException(403,'Virtual controls require an explicit header')
    change(lambda a:a.control(cmd,now_ms()))
    return status()
