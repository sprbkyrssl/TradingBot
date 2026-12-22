"""One independent public-data paper session per local server."""
from contextlib import closing
import json
from pathlib import Path
import threading
import time
from typing import Literal

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse
import httpx

from paper_hour import prices, run
from .market import market
from .history import connect

router = APIRouter(prefix='/hour')
lock = threading.RLock()
worker = None
stop = threading.Event()


@router.get('')
def page():
    return FileResponse(Path(__file__).with_name('hour.html'))


def save(state):
    with lock, closing(connect()) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS hour_runs(start INTEGER PRIMARY KEY, payload TEXT)')
        db.execute('INSERT OR REPLACE INTO hour_runs VALUES (?,?)',
                   (state['start'],json.dumps(state,allow_nan=False)))


@router.get('/status')
def status():
    with lock, closing(connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='hour_runs'").fetchone():
            return {}
        row = db.execute('SELECT payload FROM hour_runs ORDER BY start DESC LIMIT 1').fetchone()
        if not row:
            return {}
        state = json.loads(row[0])
        if state['status']=='running' and not (worker and worker.is_alive()):
            state['status']='interrupted'
        return state


class Cancelled(Exception):
    pass


def execute(state):
    def record(event):
        state['events'].append(event)
        save(state)

    def wait(seconds):
        if stop.wait(seconds):
            raise Cancelled()

    def quote(*args):
        with market.lock:
            result = prices(*args)
        if stop.is_set():
            raise Cancelled()
        return result

    try:
        with httpx.Client(base_url='https://fapi.binance.com/fapi/v1/',timeout=10) as client:
            run(client,state['symbol'],state['minutes'],wait=wait,quote=quote,notify=record)
        state['status']='done'
    except Cancelled:
        state['status']='interrupted'
    except Exception as exc:
        state.update(status='error',error=type(exc).__name__)
    finally:
        save(state)


def cancel():
    stop.set()


@router.post('/control')
def control(action:Literal['start','stop'],symbol:Literal['BTCUSDT','ETHUSDT','XRPUSDT']='BTCUSDT',
            minutes:int=5,x_hour:str=Header(default='')):
    global worker
    if x_hour!='virtual' or minutes not in (5,15):
        raise HTTPException(400,'Invalid session')
    with lock:
        if action=='stop':
            cancel()
            return status()
        if worker and worker.is_alive():
            raise HTTPException(409,'Session active')
        state=dict(start=int(time.time()*1000),symbol=symbol,minutes=minutes,status='running',events=[])
        save(state)
        stop.clear()
        worker=threading.Thread(target=execute,args=(state,),daemon=True)
        worker.start()
        return status()
