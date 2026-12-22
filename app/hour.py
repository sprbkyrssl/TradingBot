"""One independent public-data paper session per local server."""
from contextlib import closing
import json
from pathlib import Path
import threading
import time
from typing import Literal

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse
from collections import deque
from decimal import Decimal as D
from websockets.sync.client import connect as stream

from paper_hour import fill, FEE
from .history import connect

router = APIRouter(prefix='/hour')
lock = threading.RLock()
worker = None
live = {}
stop = threading.Event()


@router.get('')
def page():
    return FileResponse(Path(__file__).with_name('hour.html'))


def save(state):
    with lock, closing(connect()) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS pulse_runs(start INTEGER PRIMARY KEY, payload TEXT)')
        db.execute('INSERT OR REPLACE INTO pulse_runs VALUES (?,?)',
                   (state['start'],json.dumps(state,allow_nan=False)))


@router.get('/status')
def status():
    with lock, closing(connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='pulse_runs'").fetchone():
            return {}
        row = db.execute('SELECT payload FROM pulse_runs ORDER BY start DESC LIMIT 1').fetchone()
        if not row:
            return {}
        state = json.loads(row[0])
        if state['status']=='running' and not (worker and worker.is_alive()):
            state['status']='interrupted'
        if live.get("start")==state["start"]:
            state.update(live)
        return state


class Pulse:
    def __init__(self):
        self.samples = deque(maxlen=11)
        self.balance = D(50)
        self.side = self.trades = 0
        self.open_net = D(0)
        self.reason = 'Сбор котировок'

    def tick(self, t, bid, ask, finish=False):
        mid = (bid+ask)/2
        self.samples.append(mid)
        row = dict(time=t, bid=str(bid), ask=str(ask))
        if self.side:
            price = fill(-self.side,bid,ask)
            fee = (price+self.entry)*self.qty*FEE
            self.open_net = self.side*(price-self.entry)*self.qty-fee
            move = self.side*(mid/self.origin-1)
            self.peak = max(move,self.peak)
            if finish:
                self.reason = 'Конец теста'
            elif move <= D('-.0015'):
                self.reason = 'Стоп'
            elif move >= D('.003'):
                self.reason = 'Цель'
            elif self.peak-move >= D('.001'):
                self.reason = 'Откат'
            else:
                self.reason = 'Сопровождение позиции'
                return
            self.trades += 1
            self.balance += self.open_net
            row.update(side='Выход',exit=str(price),net=str(self.open_net),fee=str(fee),
                       seconds=round((t-self.opened)/1000,1))
            self.side = 0
            self.open_net = D(0)
            self.samples.clear()
        elif finish or self.balance<=0:
            return
        elif len(self.samples)<11:
            self.reason = 'Сбор котировок'
            return
        elif (ask-bid)/mid>D('.0003'):
            self.reason = 'Широкий спред'
            return
        else:
            impulse = mid/self.samples[0]-1
            if abs(impulse)<D('.001') or (mid-self.samples[-4])*impulse<=0:
                self.reason = 'Нет подтверждённого импульса'
                return
            self.side = 1 if impulse>0 else -1
            self.origin, self.opened, self.peak = mid,t,D(0)
            self.entry = fill(self.side,bid,ask)
            self.qty = min(D(25),self.balance)/self.entry
            marked = fill(-self.side,bid,ask)
            self.open_net = self.qty*(self.side*(marked-self.entry)-FEE*(marked+self.entry))
            self.reason = 'Импульс'
            row.update(side='LONG' if self.side==1 else 'SHORT',entry=str(self.entry),qty=str(self.qty))
        return dict(row,reason=self.reason,balance=str(self.balance),trades=self.trades)


def run(state, source=stream, clock=time.monotonic, wall=time.time):
    symbol = state['symbol']
    bot = Pulse()
    end = clock()+1800
    due = clock()
    last = due
    update = -1
    with source(f'wss://fstream.binance.com/public/ws/{symbol.lower()}@bookTicker',
                open_timeout=8,close_timeout=2) as ws:
        while not stop.is_set():
            msg = json.loads(ws.recv(timeout=5))
            now = clock()
            if now-last>10 or now>end+5:
                raise TimeoutError('Потеря потока')
            if now<due and now<end:
                continue
            t = int(wall()*1000)
            if msg['s']!=symbol or not -1500<=t-int(msg['T'])<=3000 or int(msg['u'])<=update:
                continue
            bid,ask = D(msg['b']),D(msg['a'])
            if not (bid.is_finite() and ask.is_finite() and 0<bid<=ask):
                raise ValueError('Котировка')
            if stop.is_set():
                break
            update = int(msg['u'])
            due,last = now+1,now
            event = bot.tick(t,bid,ask,now>=end)
            with lock:
                live.update(start=state['start'],quote=t,bid=str(bid),ask=str(ask),
                            reason=bot.reason,open_net=str(bot.open_net))
                if event:
                    state['events'].append(event)
                    save(state)
            if now>=end:
                return 'done'
    return 'interrupted'


def execute(state):
    try:
        state['status']=run(state)
    except Exception as exc:
        state.update(status='error',error=type(exc).__name__)
    finally:
        save(state)


def cancel():
    stop.set()


@router.post('/control')
def control(action:Literal['start','stop'],symbol:Literal['BTCUSDT','ETHUSDT','XRPUSDT']='BTCUSDT',
            x_hour:str=Header(default='')):
    global worker
    if x_hour!='virtual':
        raise HTTPException(400,'Invalid session')
    with lock:
        if action=='stop':
            cancel()
            return status()
        if worker and worker.is_alive():
            raise HTTPException(409,'Session active')
        state=dict(start=int(time.time()*1000),symbol=symbol,status='running',events=[])
        save(state)
        live.clear()
        stop.clear()
        worker=threading.Thread(target=execute,args=(state,),daemon=True)
        worker.start()
        return status()
