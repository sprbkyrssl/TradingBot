"""Deterministic virtual USDT account. No exchange client."""
import json
from pathlib import Path
from decimal import Decimal as D, ROUND_FLOOR
from typing import Annotated, Literal
from statistics import correlation
from collections import deque
import math
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, model_validator

router=APIRouter(prefix='/risk')
Price=Annotated[D,Field(gt=0,le=10**10,max_digits=24,decimal_places=12)]
Name=Annotated[str,Field(pattern=r'^[A-Za-z0-9_]{1,40}$')]


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)


class Rules(Strict):
    capital: Price=D('50')
    risk: Price=D('.5')
    daily: Price=D('1.5')
    drawdown: Price=D('5')
    leverage: int=Field(2,ge=1,le=2)
    slots: int=Field(2,ge=1,le=2)
    fee: D=Field(D('.0005'),ge=0,le='.01')
    slip: D=Field(D('.0002'),ge=0,le='.01')
    atr_multiple: D=Field(D('2'),gt=0,le=10)
    reward: D=Field(D('2'),ge=1,le=10)
    correlation_limit: float=Field(.8,gt=0,le=1)
    step: Price=D('.000001')

    @model_validator(mode='after')
    def limits(self):
        if not self.risk<=self.daily<=self.drawdown<=self.capital:
            raise ValueError('Expected risk <= daily <= drawdown <= capital')
        return self


class Bar(Strict):
    open: Price
    high: Price
    low: Price
    close: Price
    funding: D=Field(D(0),ge='-.1',le='.1')

    @model_validator(mode='after')
    def valid(self):
        if not self.low<=min(self.open,self.close)<=max(self.open,self.close)<=self.high:
            raise ValueError('Invalid candle')
        return self


class Signal(Strict):
    symbol: Name
    side: Literal['LONG','SHORT','HOLD']
    hours: Literal[4,12,24,168,720]=4


class Tick(Strict):
    ms: int=Field(ge=0,le=253402300799999,multiple_of=14400000)
    bars: dict[Name,Bar]=Field(min_length=1,max_length=20)
    signals: list[Signal]=Field(default_factory=list,max_length=20)
    kill: bool=False


class Replay(Strict):
    rules: Rules=Field(default_factory=Rules)
    ticks: list[Tick]=Field(min_length=1,max_length=10000)

    @model_validator(mode='after')
    def sequence(self):
        for i,t in enumerate(self.ticks):
            if (t.bars.keys()!=self.ticks[0].bars.keys() or
                (i and t.ms-self.ticks[i-1].ms!=14400000) or
                any(s.symbol not in t.bars for s in t.signals)):
                raise ValueError('Expected continuous 4h bars and identical symbol sets')
        return self


class Account:
    def __init__(self,rules):
        self.r=rules
        self.cash=self.peak=self.day_start=rules.capital
        self.fees=self.funding=self.slippage=self.max_dd=D(0)
        self.positions={}
        self.events=[]
        self.halt=None
        self.history={}

    def equity(self,marks):
        return self.cash+sum(p['q']*p['d']*(marks[s]-p['entry']) for s,p in self.positions.items())

    def exit_price(self,price,d):
        return price*(1-d*self.r.slip)

    def close(self,s,price,reason):
        p=self.positions.pop(s)
        fill=self.exit_price(price,p['d'])
        fee=fill*p['q']*self.r.fee
        self.fees+=fee
        self.slippage+=abs(fill-price)*p['q']
        pnl=(fill-p['entry'])*p['d']*p['q']-fee
        self.cash+=pnl
        self.events.append(dict(ms=self.ms+(14400000 if reason=='horizon' else 0),symbol=s,event='exit',reason=reason,fill=fill,
                                net=pnl-p['fee']+p['funding']))

    def guard(self,marks):
        eq=self.equity(marks)
        self.peak=max(self.peak,eq)
        dd=self.peak-eq
        self.max_dd=max(self.max_dd,dd)
        if self.halt!='kill':
            if dd>=self.r.drawdown or eq<=0:
                self.halt='drawdown'
            elif not self.halt and self.day_start-eq>=self.r.daily:
                self.halt='daily'
            elif not self.halt and sum(marks[s]*p['q'] for s,p in self.positions.items())>eq*self.r.leverage:
                self.halt='leverage'
        if self.halt:
            for s in list(self.positions):
                self.close(s,marks[s],self.halt)
            self.max_dd=max(self.max_dd,self.peak-self.cash)
            if self.halt!='kill' and self.peak-self.cash>=self.r.drawdown:
                self.halt='drawdown'

    def atr(self,s):
        a=list(self.history[s])
        if len(a)<15:
            return None
        return sum(max(b.high,prev.close)-min(b.low,prev.close)
                   for prev,b in zip(a[-15:-1],a[-14:]))/14

    def correlated(self,s):
        def returns(key):
            a=list(self.history[key])
            return [math.log(float(b.close/c.close)) for c,b in zip(a,a[1:])]
        for other in self.positions:
            x,y=returns(s),returns(other)
            if len(x)<42 or len(set(x))<2 or len(set(y))<2:
                return 'unknown_correlation'
            if abs(correlation(x,y))>=self.r.correlation_limit:
                return 'correlation'
        return None

    def enter(self,signal,marks):
        r=self.r
        s=signal.symbol
        if signal.side=='HOLD':
            return 'hold'
        if self.halt:
            return self.halt
        if s in self.positions:
            return 'duplicate'
        if len(self.positions)>=r.slots:
            return 'slots'
        reason=self.correlated(s)
        if reason:
            return reason
        atr=self.atr(s)
        if not atr:
            return 'insufficient_atr'
        d=1 if signal.side=='LONG' else -1
        price=marks[s]
        fill=price*(1+d*r.slip)
        distance=atr*r.atr_multiple
        stop=price-d*distance
        if stop<=0:
            return 'invalid_stop'
        out=self.exit_price(stop,d)
        unit=d*(fill-out)+r.fee*(fill+out)
        # Target after modeled entry/exit costs. Funding is unknown at entry.
        target=(fill*(d+r.fee)+unit*r.reward)/((d-r.fee)*(1-d*r.slip))
        if target<=0:
            return 'invalid_target'
        eq=self.equity(marks)
        reserve=D(0)
        gross=D(0)
        for key,p in self.positions.items():
            exit_at=self.exit_price(p['stop'],p['d'])
            reserve+=p['q']*max(D(0),p['d']*(marks[key]-exit_at)+exit_at*r.fee)
            gross+=p['q']*marks[key]
        budget=min(r.risk,eq-self.day_start+r.daily-reserve,eq-self.peak+r.drawdown-reserve)
        room=min(eq,r.capital)*r.leverage-gross
        qty=min(budget/unit,room/(max(fill,price)+r.leverage*(abs(fill-price)+fill*r.fee)))
        q=(qty/r.step).to_integral_value(rounding=ROUND_FLOOR)*r.step
        if q<=0:
            return 'budget'
        fee=q*fill*r.fee
        self.cash-=fee
        self.fees+=fee
        self.slippage+=abs(fill-price)*q
        self.positions[s]=dict(q=q,d=d,entry=fill,stop=stop,target=target,fee=fee,
                               expires=self.ms+signal.hours*3600000,funding=D(0))
        self.events.append(dict(ms=self.ms,event='entry',symbol=s,side=signal.side,
                                qty=q,fill=fill,stop=stop,target=target,risk=q*unit))

    def tick(self,t):
        self.ms=t.ms
        marks={s:b.open for s,b in t.bars.items()}
        if t.ms%86400000==0:
            self.day_start=self.last if hasattr(self,'last') else self.cash
            if self.halt in ('daily','leverage'):
                self.halt=None
        if t.kill:
            self.halt='kill'
        for s,b in t.bars.items():
            self.history.setdefault(s,deque(maxlen=43))
            if s in self.positions:
                p=self.positions[s]
                flow=-p['d']*p['q']*b.open*b.funding
                self.cash+=flow
                p['funding']+=flow
                self.funding+=flow
        self.guard(marks)
        for s,p in list(self.positions.items()):
            if p['d']*(marks[s]-p['stop'])<=0:
                self.close(s,marks[s],'gap_stop')
            elif p['d']*(marks[s]-p['target'])>=0:
                self.close(s,p['target'],'target')
        self.guard(marks)
        for signal in t.signals:
            reason=self.enter(signal,marks)
            if reason:
                self.events.append(dict(ms=self.ms,event='reject',symbol=signal.symbol,reason=reason))
        for s,p in list(self.positions.items()):
            b=t.bars[s]
            worst,best=(b.low,b.high) if p['d']==1 else (b.high,b.low)
            if p['d']*(worst-p['stop'])<=0:
                self.close(s,p['stop'],'stop')
            elif p['d']*(best-p['target'])>=0:
                self.close(s,p['target'],'target')
            elif p['expires']<=t.ms+14400000:
                self.close(s,b.close,'horizon')
        self.ms+=14400000
        self.marks={s:b.close for s,b in t.bars.items()}
        self.guard(self.marks)
        for s,b in t.bars.items():
            self.history[s].append(b)
            if s in self.positions:
                p=self.positions[s]
                d=p['d']
                level=b.close-d*self.r.atr_multiple*self.atr(s)
                p['stop']=d*max(d*p['stop'],d*level)
        self.last=self.equity(self.marks)


@router.post('/replay')
def replay(request:Replay):
    a=Account(request.rules)
    for tick in request.ticks:
        a.tick(tick)
    for s in list(a.positions):
        a.close(s,a.marks[s],'end')
    a.guard(a.marks)
    return dict(trading=False,initial=a.r.capital,final=a.cash,net=a.cash-a.r.capital,
                fees=a.fees,slippage=a.slippage,funding=a.funding,max_drawdown=a.max_dd,
                halted=a.halt,events=a.events)


@router.get('/defaults')
def defaults():
    return Rules()


@router.get('/example')
def example():
    return json.loads(Path(__file__).with_name('risk_sample.json').read_text())
