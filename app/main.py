import json
import logging
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .feedback import Feedback
from .market import router
from .testnet import router as testnet_router
from .learning import router as learning_router
from .backtest import router as backtest_router
from .risk import router as risk_router
from .models import router as models_router
from .technical import router as technical_router
from .scanner import router as scanner_router
from .history import router as history_router

from contextlib import asynccontextmanager
from . import paper, execution, hour, autonomous50, demo110, demo120


@asynccontextmanager
async def lifespan(app):
    stop=paper.threading.Event()
    demo120.engine.startup()
    workers=[paper.threading.Thread(target=f,args=(stop,),daemon=True)
             for f in [paper.analysis,paper.monitor,execution.engine.monitor,demo120.engine.monitor]]
    app.state.workers=workers
    for thread in workers:
        thread.start()
    try:
        yield
    finally:
        stop.set()
        demo120.engine.shutdown()
        hour.cancel()
        autonomous50.shutdown()
        for thread in workers:
            thread.join(timeout=2)

logging.basicConfig(level=os.getenv("BQA_LOG_LEVEL", "INFO").upper())
log = logging.getLogger("bqa")
app = FastAPI(title="Binance Quant AI · Public data", version="1.3.1",lifespan=lifespan)
demo110.engine=demo120.engine
app.include_router(demo120.router)
app.include_router(demo120.page)
app.include_router(demo110.router)
app.include_router(demo110.page)
app.include_router(hour.router)
app.include_router(autonomous50.router)
app.include_router(paper.router)
app.include_router(testnet_router)
app.include_router(router)
app.include_router(history_router)
app.include_router(scanner_router)
app.include_router(technical_router)
app.include_router(models_router)
app.include_router(risk_router)
app.include_router(learning_router)
app.include_router(backtest_router)
Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,64}$")]
Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9_]{2,40}$")]
Hours = Literal[4, 24, 168, 720]


def database():
    path = Path(os.getenv("BQA_DB", "data/forecasts.sqlite"))
    path.parent.mkdir(parents=True, exist_ok=True)
    return Feedback(str(path))


class Key(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    model: Name
    symbol: Symbol
    hours: Hours
    issued: int = Field(ge=0, le=253402300799)


class Forecast(Key):
    entry: float = Field(gt=0)
    predicted: float = Field(gt=-1)
    band: float = Field(ge=0)


class Result(Key):
    close_time: int
    closing: float = Field(gt=0)


@app.get("/health")
def health():
    with closing(database().db) as db:
        db.execute("SELECT 1 FROM forecasts LIMIT 1")
    from .operations import copies
    workers=getattr(app.state,'workers',[])
    alive=sum(thread.is_alive() for thread in workers)
    latest=max((p.stat().st_mtime for p in copies().glob('*.sqlite')), default=None)
    activity=None
    if alive:
        try:
            activity=paper.activity(paper.load()[1],paper.now_ms())
        except (ValueError,sqlite3.Error):
            log.warning('Paper activity unavailable')
    return dict(activity=activity,status='ok' if alive==4 else 'degraded',pid=os.getpid(),workers=alive,
                backup_ms=int(latest*1000) if latest else None, trading=False,mode='public_read_only')


@app.post("/forecasts", status_code=201)
def record(item: Forecast):
    if item.issued > int(time.time()):
        raise HTTPException(422, "Future timestamp")
    with closing(database()) as engine:
        try:
            engine.record(**item.model_dump())
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Duplicate forecast")
    log.info("recorded %s %s %sh", item.model, item.symbol, item.hours)
    return {"status": "pending", "due": item.issued + item.hours * 3600}


@app.post("/results")
def settle(item: Result):
    now = int(time.time())
    if item.close_time != item.issued + item.hours * 3600 or item.close_time > now:
        raise HTTPException(422, "Expected completed target interval")
    with closing(database()) as engine:
        try:
            engine.settle(**item.model_dump(), observed=now)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
    log.info("settled %s %s %sh", item.model, item.symbol, item.hours)
    return {"status": "settled"}


@app.get("/review")
def review(model: Name, symbol: Symbol, hours: int = Query(...)):
    if hours not in (4, 24, 168, 720):
        raise HTTPException(422, "Unsupported horizon")
    with closing(database()) as engine:
        return engine.review(model, symbol, hours, int(time.time()))


@app.get("/ml/report")
def ml_report():
    """Frozen research benchmark shipped with this release."""
    return json.loads(Path(__file__).with_name("ml_report.json").read_text())


@app.get("/ml/experiment71")
def experiment71_report():
    return json.loads(Path(__file__).with_name("experiment71.json").read_text())


@app.get("/ensemble/report")
def ensemble_report():
    return json.loads(Path(__file__).with_name("ensemble_report.json").read_text())


@app.get("/ensemble/current")
def ensemble_current():
    from .scanner import path
    target=path().with_name('ensemble_current.json')
    if not target.exists():
        raise HTTPException(404,'Run scan8.py')
    data=json.loads(target.read_text())
    data['stale']=int(time.time()*1000)//14400000*14400000!=data['as_of_ms']
    return data


@app.get("/",include_in_schema=False)
def terminal():
    from fastapi.responses import FileResponse
    return FileResponse(Path(__file__).with_name("terminal.html"),media_type="text/html")
