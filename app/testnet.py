"""Binance USD-M demo only. Execution requires separate local activation."""
import hashlib
import hmac
import http.client
import json
import time
from contextvars import ContextVar
from contextlib import contextmanager
from contextlib import closing
from decimal import Decimal as D, DecimalException
from typing import Literal
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from . import demo_keys
from .history import connect

HOST='demo-fapi.binance.com'
CAP=D('50')
ACCOUNT='/fapi/v3/account'
CHECK='/fapi/v1/order/test'
MODE='/fapi/v1/positionSide/dual'


def local(request:Request,response:Response):
    response.headers['Cache-Control']='no-store'
    if request.url.hostname not in ('localhost','127.0.0.1','::1','testserver') or request.headers.get('x-bqa-demo')!='testnet':
        raise HTTPException(403,'Локальный Testnet отключён для этого запроса')
    if request.headers.get('origin') not in (None,str(request.base_url).rstrip('/')):
        raise HTTPException(403,'Проверьте источник запроса')


router=APIRouter(prefix='/testnet',dependencies=[Depends(local)])


class Draft(BaseModel,extra='forbid'):
    symbol:str=Field(pattern='^[A-Z0-9]{1,24}USDT$')
    side:Literal['BUY','SELL']
    quantity:D=Field(gt=0,max_digits=20,decimal_places=10,le=10**9)
    price:D=Field(gt=0,max_digits=20,decimal_places=10,le=10**9)
    capital:D=Field(default=D('50'),gt=0,le=50,max_digits=6,decimal_places=2)


def fail(msg,code=422):
    raise HTTPException(code,msg)


def num(x):
    v=D(str(x))
    if not v.is_finite() or abs(v)>D('1e22'):
        raise ValueError()
    return v


def public(route,**params):
    if route not in ('time','exchangeInfo','premiumIndex'):
        fail('Недоступный метод')
    try:
        r=httpx.get('https://'+HOST+'/fapi/v1/'+route,params=params,timeout=15,follow_redirects=False)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError,ValueError):
        fail('Testnet не отвечает или ограничил запросы',502)


def clock():
    result=public('time')
    ts=result.get('serverTime') if isinstance(result,dict) else None
    if type(ts)!=int or abs(ts-time.time()*1000)>30000:
        fail('Проверьте синхронизацию времени и доступность Testnet',502)
    return ts


def signed(route,pair,params=None):
    if route not in (ACCOUNT,MODE,CHECK):
        fail('Недоступный метод')
    method='POST' if route==CHECK else 'GET'
    return _send(method, route, pair, params)


_clock_scope=ContextVar("demo_clock_scope",default=None)

@contextmanager
def cycle_clock():
    token=_clock_scope.set({})
    try:
        yield
    finally:
        conn=_clock_scope.get().get("conn")
        _clock_scope.reset(token)
        if conn is not None:conn.close()

@contextmanager
def transport():
    # Reuse only within a single executor cycle. A failed write is never replayed.
    scope=_clock_scope.get()
    if scope is None:
        with closing(http.client.HTTPSConnection(HOST,timeout=12)) as conn:yield conn
        return
    if "conn" not in scope:scope["conn"]=http.client.HTTPSConnection(HOST,timeout=12)
    try:yield scope["conn"]
    except BaseException:
        scope.pop("conn").close()
        raise

def request_time():
    scope=_clock_scope.get()
    if scope is None:return clock()
    elapsed=time.monotonic()-scope.get("at",0)
    if "value" not in scope or not 0<=elapsed<8:
        scope["value"]=clock()
        scope["at"]=time.monotonic()
        return scope["value"]
    return scope["value"]+int(elapsed*1000)

# Conservative backpressure on accelerated scans. Protection and reconciliation
# remain independent. Only trust integer counters from our fixed Demo endpoint.
from collections import deque,Counter
from threading import Lock
_calls182=deque(maxlen=4096)
_route_lock=Lock()
def route_summary():
    cutoff=time.monotonic()-60
    with _route_lock:
        return dict(Counter(path for stamp,path in _calls182 if stamp>=cutoff))
usage={}
_fast_after=0.
_entries_after=0.

def observe_usage(response):
    global _fast_after,_entries_after
    try:
        weight=int(response.getheader("X-MBX-USED-WEIGHT-1M") or 0)
        count=int(response.getheader("X-MBX-ORDER-COUNT-1M") or 0)
    except (TypeError,ValueError,AttributeError):
        return
    usage.update(weight=weight,orders=count,at=time.monotonic())
    if weight>=800 or count>=200:
        _fast_after=max(_fast_after,time.monotonic()+60)
        if weight>=1400 or count>=400:
            _entries_after=max(_entries_after,time.monotonic()+15)

def _send(method, route, pair, params=None, *, expect_list=False):
    query=urlencode(dict(params or {},recvWindow=5000,timestamp=request_time()))
    signature=hmac.new(pair[1].encode(),query.encode(),hashlib.sha256).hexdigest()
    wire=query+'&signature='+signature
    # Keep signed URLs away from normal httpx INFO logging. No proxy or redirects.
    try:
        with _route_lock:_calls182.append((time.monotonic(),method+" "+route.split("?")[0]))
        with transport() as conn:
            conn.request(method,route if method=='POST' else route+'?'+wire,
                         body=wire if method=='POST' else None,
                         headers={'X-MBX-APIKEY':pair[0],'Content-Type':'application/x-www-form-urlencoded'})
            response=conn.getresponse()
            observe_usage(response)
            if response.status!=200:
                # Only numeric exchange error code; never echo a remote message,
                # URL, credentials, signature, or arbitrary response data.
                code=None
                try:
                    payload=json.loads(response.read(8192))
                    candidate=payload.get("code") if isinstance(payload,dict) else None
                    if type(candidate) is int and -99999<=candidate<0:code=candidate
                except (ValueError,TypeError,OSError,http.client.HTTPException):
                    pass
                suffix=f" (Binance code {code})" if code is not None else ""
                if response.status in (418,429):
                    fail('Binance Demo ограничил запросы. Повторите проверку позже.'+suffix,429)
                if response.status in (401,403) or code in (-2014,-2015,-1022):
                    fail('Доступ отклонён. Проверьте демо-ключ, разрешения и ограничения IP.'+suffix,403)
                if code==-1021:
                    fail('Ошибка времени подписанного запроса. Проверьте синхронизацию часов.'+suffix,502)
                fail('Binance Demo отклонил запрос. Проверьте права демосчёта и параметры.'+suffix,502)
            raw=response.read(4000000)
            if len(raw)>=4000000:fail("Oversized Demo response",502)
            if _clock_scope.get() is not None and response.read(1):fail("Incomplete Demo response",502)
            data=json.loads(raw)
            if not isinstance(data, list if expect_list else dict) or (not expect_list and 'code' in data and not (str(data['code'])=='200' and (method=='DELETE' or (method=='POST' and route=='/fapi/v1/marginType')))):
                fail('Неожиданный ответ Testnet',502)
            return data
    except (OSError,http.client.HTTPException,ValueError):
        fail('Ошибка подключения к демосчёту',502)


def credentials():
    try:
        return demo_keys.read()
    except Exception:
        fail('Нет доступа к демо-ключам в хранилище ОС',409)


def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS demo_lock(id INTEGER PRIMARY KEY, enabled INTEGER)')
    db.execute('CREATE TABLE IF NOT EXISTS demo_checks(symbol TEXT PRIMARY KEY, stamp INTEGER)')


def enabled():
    with closing(connect()) as db:
        schema(db)
        return db.execute('SELECT enabled FROM demo_lock WHERE id=1').fetchone()==(1,)


def require_on():
    if not enabled():
        fail('Сначала включите Testnet',409)


@router.post('/mode/{mode}')
def control(mode:Literal['enable','stop']):
    from .execution import engine
    with engine.lock:
        if mode == 'stop':
            from . import demo110
            if demo110.engaged():
                fail('Сначала остановите Demo v1.1 и завершите сверку',409)
            engine.disable()
        with closing(connect()) as db,db:
            schema(db)
            db.execute('INSERT OR REPLACE INTO demo_lock VALUES(1,?)',(int(mode=='enable'),))
    return status()


@router.get('/status')
def status():
    from .execution import engine
    from . import demo110
    return dict(host=HOST, enabled=enabled(), real_trading=False, execution=engine.running or demo110.engaged(),
                demo110="/demo110",
                automation=engine.status(), cap=str(CAP))


@router.get('/ping')
def ping():
    return dict(**status(),server_ms=clock())


def account_data(pair):
    data=signed(ACCOUNT,pair)
    try:
        usdt=next(x for x in data['assets'] if x['asset']=='USDT')
        if not isinstance(data['positions'], list):
            raise ValueError('positions')
        positions=[]
        for p in data['positions']:
            qty=num(p['positionAmt'])
            if qty:
                positions.append(dict(symbol=p['symbol'],side=p['positionSide'],amount=str(qty),
                    notional=str(num(p['notional'])),pnl=str(num(p['unrealizedProfit']))))
        return dict(synced_ms=time.time_ns() // 1_000_000,
                    margin_balance=str(num(usdt['marginBalance'])) if 'marginBalance' in usdt else None,
                    unrealized_pnl=str(num(usdt['unrealizedProfit'])) if 'unrealizedProfit' in usdt else None,
                    balance=str(num(usdt['walletBalance'])),available=str(num(usdt['availableBalance'])),
                    positions=positions,margin_orders=str(num(data['totalOpenOrderInitialMargin'])))
    except (KeyError,TypeError,StopIteration,ValueError,DecimalException):
        fail('Неполные данные демосчёта',502)


@router.get('/account')
def account():
    require_on()
    snapshot = account_data(credentials())
    require_on()
    return snapshot


def validate(d,info,mark):
    try:
        c=next(x for x in info['symbols'] if x['symbol']==d.symbol)
        if (c['contractType'],c['quoteAsset'],c['status'])!=('PERPETUAL','USDT','TRADING') or 'LIMIT' not in c['orderTypes']:
            fail('Нужен активный бессрочный контракт USDT с LIMIT')
        filters={x['filterType']:x for x in c['filters']}
        p,q=filters['PRICE_FILTER'],filters['LOT_SIZE']
        if not num(p['minPrice'])<=d.price<=num(p['maxPrice']) or d.price%num(p['tickSize']):
            fail('Неверный шаг или диапазон цены')
        if not num(q['minQty'])<=d.quantity<=num(q['maxQty']) or d.quantity%num(q['stepSize']):
            fail('Неверный шаг или диапазон количества')
        limit=num(filters['MIN_NOTIONAL']['notional'])
        ref=num(mark['markPrice'])
        if mark['symbol']!=d.symbol or ref<=0 or abs(time.time()*1000-int(mark['time']))>120000:
            fail('Неактуальная цена маркировки',502)
        if 'PERCENT_PRICE' in filters:
            band=filters['PERCENT_PRICE']
            if not ref*num(band['multiplierDown'])<=d.price<=ref*num(band['multiplierUp']):
                fail('Цена вне диапазона маркировки')
        amount=d.price*d.quantity
        if amount<limit:
            fail('Минимальный номинал '+str(limit)+' USDT')
        if max(d.price,ref)*d.quantity>d.capital:
            fail('Превышен лимит номинала в USDT')
        return dict(symbol=d.symbol,notional=str(amount),min_notional=str(limit),tick=p['tickSize'],
                    step=q['stepSize'],mark=str(ref),execution=False)
    except (KeyError,TypeError,StopIteration,ValueError,DecimalException):
        fail('Неизвестный контракт или неполные фильтры',422)


@router.post('/preflight')
def preflight():
    """Explicit read-only Demo account check. No mode toggles or order methods."""
    from .execution import engine, records
    from . import demo_risk
    with engine.lock:
        require_on()
        from . import demo110
        if demo110.engaged() or engine.running or engine.flatten or records():
            fail('Остановите исполнение Demo и завершите сверку позиций', 409)
        pair = credentials()
        mode = signed(MODE, pair)
        snapshot = account_data(pair)
        require_on()
        risk = demo_risk.status()
        try:
            gates = dict(one_way=mode.get('dualSidePosition') is False,
                         flat=not snapshot['positions'],
                         no_order_margin=num(snapshot['margin_orders']) == 0,
                         available_cap=num(snapshot['available']) >= CAP,
                         risk_clear=risk['halt'] is None,
                         margin_balance_known=snapshot['margin_balance'] is not None and num(snapshot['margin_balance']) > 0)
        except (KeyError, TypeError, ValueError, DecimalException):
            fail('Неполные данные демосчёта', 502)
        return dict(host=HOST, read_only=True, checked_ms=snapshot['synced_ms'], gates=gates,
                    checks_passed=all(gates.values()), real_trading=False, autonomous_demo_enabled=False)


@router.post('/preview')
def preview(d:Draft):
    return validate(d,public('exchangeInfo'),public('premiumIndex',symbol=d.symbol))


def reserve(symbol):
    with closing(connect()) as db,db:
        schema(db)
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT enabled FROM demo_lock WHERE id=1').fetchone()!=(1,):
            fail('Testnet остановлен',409)
        now=int(time.time())
        row=db.execute('SELECT stamp FROM demo_checks WHERE symbol=?',(symbol,)).fetchone()
        if row and now-row[0]<14400:
            fail('Проверка этой пары уже отправлялась за последние четыре часа',409)
        db.execute('INSERT OR REPLACE INTO demo_checks VALUES(?,?)',(symbol,now))


@router.post('/check')
def check(d:Draft):
    require_on()
    pair=credentials()
    result=preview(d)
    a=account_data(pair)
    if a['positions'] or num(a['margin_orders'])!=0:
        fail('Для проверки нужен демосчёт без позиций и занятой заявками маржи',409)
    if num(a['available'])<max(num(result['notional']),num(result['mark'])*d.quantity):
        fail('Недостаточно доступных USDT')
    dual=signed(MODE,pair).get('dualSidePosition')
    if type(dual)!=bool:
        fail('Неизвестный режим позиций',502)
    args=dict(symbol=d.symbol,side=d.side,type='LIMIT',timeInForce='GTC',
              quantity=format(d.quantity,'f'),price=format(d.price,'f'),
              positionSide=('LONG' if d.side=='BUY' else 'SHORT') if dual else 'BOTH')
    reserve(d.symbol)
    require_on()
    signed(CHECK,pair,args)
    return dict(**result,verified=True)
