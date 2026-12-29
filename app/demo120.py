"""Adaptive Scalping Engine. One journal/one signed execution worker.

Public streams produce signals independently; only v1.1's guarded execution
path, with a fresh signal veto, can place an order. No live endpoint or key.
"""
from collections import Counter
from contextlib import closing
from decimal import Decimal as D
import json
import time
import threading
import resource
from pathlib import Path
from math import isfinite

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from . import demo110 as base, testnet as demo, strategies50, stream120, intelligence130, connection131, active140, position150
from .history import connect
import os
from . import risk180, observe180, learn180
from . import intelligence160, maker160, telemetry160, fill161, edge170

PROFILES={
    "adaptive":dict(interval=5,cooldown=60,max_attempts=6,margin=100,window=15,hold=120,net_goal=".20",edge=.0005),
    "scalping":dict(interval=4,cooldown=30,max_attempts=15,margin=35,window=10,hold=60,net_goal=".10",edge=.0005),
    "turbo":dict(interval=3,cooldown=15,max_attempts=30,margin=25,window=6,hold=30,net_goal=".10",edge=.0006),
    "active":dict(interval=3,cooldown=15,max_attempts=60,margin=100,window=6,hold=60,net_goal=".10",edge=0),
    "research":dict(interval=5,cooldown=30,max_attempts=10,margin=15,window=6,hold=90,net_goal=".10",edge=0),
}
FEE_HOUR=D(15)
MAX_STREAK=5


def schema(db):
    db.execute("CREATE TABLE IF NOT EXISTS demo120_settings(id INTEGER PRIMARY KEY CHECK(id=1), profile TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS demo130_shadow(start INTEGER,stamp INTEGER,symbol TEXT,strategy TEXT,side TEXT,net REAL,outcome TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS demo150_followup(trade_id TEXT, symbol TEXT, direction INTEGER, exit_price TEXT, due INTEGER, horizon INTEGER, observed INTEGER, move TEXT, PRIMARY KEY(trade_id,horizon))")
    db.execute("CREATE INDEX IF NOT EXISTS demo150_followup_due ON demo150_followup(observed,due)")
    db.execute("CREATE TABLE IF NOT EXISTS demo120_equity(bucket INTEGER PRIMARY KEY, stamp INTEGER NOT NULL, equity TEXT NOT NULL, used TEXT NOT NULL)")


def get_profile():
    with closing(connect()) as db:
        schema(db)
        row=db.execute("SELECT profile FROM demo120_settings WHERE id=1").fetchone()
        return row[0] if row and row[0] in PROFILES else "adaptive"


def set_profile(profile):
    with closing(connect()) as db,db:
        schema(db)
        db.execute("INSERT OR REPLACE INTO demo120_settings VALUES(1,?)",(profile,))


def equity_series(hours=24):
    cut=base.now()-hours*3600000
    # At most 600 points. Downsampling uses the last genuine snapshot in each bucket.
    period=max(1,hours*60//500+1)*60000
    with closing(connect()) as db:
        schema(db)
        rows=db.execute("""SELECT stamp,equity,used FROM demo120_equity
            WHERE stamp IN (SELECT MAX(stamp) FROM demo120_equity WHERE stamp>=? GROUP BY stamp / ?) ORDER BY stamp""",(cut,period))
        return [dict(time=t,equity=float(e),used=float(u)) for t,e,u in rows]


def hold(reason,cost=0.):
    return strategies50.Decision("HOLD","",0.,0.,cost,reason,cost,0.)


def signal(row,profile,stamp,fee=base.FEE_FLOOR,funding=None):
    """Observed price displacement + depth/flow confirmation, not a probability."""
    if not row or not row["book"] or not row["mark"]:return hold("stale_stream")
    b=row["book"];depth=row["depth"];flow=row["flow"]
    if depth is None or flow is None:return hold("warming_flow")
    if not all(isfinite(float(x)) for x in (depth,flow)):return hold("invalid_flow")
    if not 0<=stamp-b.stamp<=stream120.FRESH_MS:return hold("stale_stream")
    spread=(b.ask-b.bid)/b.mid
    if spread>.001:return hold("wide_spread")
    fund=abs(float(row["mark"]["lastFundingRate"])) if funding is None else abs(float(funding))
    cost=spread+2*1.25*(float(fee)+float(base.SLIP))+fund
    p=PROFILES[profile];now=stamp/1000
    w=[x for x in row["samples"] if now-p["window"]<=x[0]<=now]
    if len(w)<(5 if profile=="turbo" else 8) or w[-1][0]-w[0][0]<p["window"]*.65 or any(not 0<y[0]-x[0]<=3 for x,y in zip(w,w[1:])):
        return hold("warming_price",cost)
    # Adaptive preserves old four research strategies on fresh 1s observations.
    # Fast modes use a bounded, signed displacement hypothesis.
    old=None
    if profile=="adaptive":
        old=strategies50.evaluate(row["samples"],now,fee=float(fee)+fund/2,
          slippage=float(base.SLIP),max_spread=.001,edge_buffer=p["edge"],max_age=3,
          sample_period=1,stress_multiplier=1.25)
        if old.reason=="conflicting_signals":return hold("conflicting_signals",cost)
    mid=lambda x:(x[1]+x[2])/2
    move=mid(w[-1])/mid(w[0])-1
    last=mid(w[-1])/mid(w[-3])-1
    if old and old.side!="HOLD":
        side=old.side;gross=min(.025,old.gross_move)
    else:
        if move*last<=0:return hold("no_momentum",cost)
        side="LONG" if move>0 else "SHORT";gross=min(.012,abs(move))
    direction=1 if side=="LONG" else -1
    if direction*depth<.12 or direction*flow<.15:return hold("flow_conflict",cost)
    if gross<=cost+p["edge"]:return hold("cost_buffer",cost)
    return strategies50.Decision(side,old.strategy if old and old.side!="HOLD" else "scalping",
        gross-cost,gross,cost,"candidate",cost,gross-cost)


def admission(rows,profile,stamp,session=None):
    if risk180.free():return None
    p=PROFILES[profile]
    recent=[t for t in rows if 0<=stamp-t["opened"]<60000]
    if len(recent)>=p["max_attempts"]:return "order_rate"
    if sum((D(str(t.get("fees","0"))) for t in rows if 0<=stamp-t.get("closed",0)<3600000),D(0))>=FEE_HOUR:
        return "hourly_fee_budget"
    # Keep a global circuit breaker across versions/profiles, but historical
    # losses outside the recent session window cannot trigger a fresh pause.
    filled=sorted((t for t in rows if t.get("net") is not None and 0<=stamp-t.get("closed",0)<1800000),key=lambda t:t.get("closed",0),reverse=True)
    if len(filled)>=MAX_STREAK and all(D(t["net"])<0 for t in filled[:MAX_STREAK]) and stamp-filled[0]["closed"]<300000:
        return "loss_streak_cooldown"
    scoped=[t for t in filled if t.get("engine_version")==position150.VERSION and t.get("profile")==profile and (session is None or t.get("session_started")==session)]
    if not risk180.free() and len(scoped)>=MAX_STREAK and all(D(t["net"])<0 for t in scoped[:MAX_STREAK]) and stamp-scoped[0]["closed"]<300000:
        return "profile_loss_streak_cooldown"
    return None


def net_exit(t,book,stamp):
    if not book or not 0<=stamp-book.stamp<=stream120.FRESH_MS:return None
    entry=D(t["entry"]);qty=D(t.get("filled",t["qty"]))
    price=D(str(book.bid if t["direction"]==1 else book.ask))
    gross=t["direction"]*(price-entry)*qty
    return gross-max(entry,price)*qty*D(t["cost"])


class Engine(base.Engine):
    def __init__(self):
        super().__init__()
        self.hub=stream120.Hub()
        self.feeds=stream120.Feeds(self.hub)
        self.profile="adaptive"
        self.position_view=[]
        self.last_cycle_ms=0
        self._status_cache=None
        self._cache_at=0
        self.shadow=intelligence130.Shadow()
        self.reason_totals=Counter()
        self._cpu_sample=(time.monotonic(),time.process_time())
        self.cpu_pct=0.
        self.connection=connection131.Connection()
        self.shutting_down=threading.Event()
        self.analysis_stats={}
        self.analysis_cycles=0
        self._focus_at=0
        self._fresh_features={}
        self.position_signals={}
        self.signal_ready=threading.Event()
        self.boot180=base.now()
        self.research=observe180.Observer()
        self.learned=learn180.latest()
        self.fit_status="Ожидание данных"
        self.next_fit=0
        self.trainer=None
        self.use180=os.getenv("BQA_MODEL_VETO")=="1"
        self.observe_only=os.getenv("BQA_OBSERVE_ONLY")=="1"
        self.edge_shadow=edge170.Shadow()
        self.performance={}
        self.term_cache={}
        self.terms_lock=threading.RLock()
        self.prefetch_thread=None
        self.prefetch_at=0.
        self.entry_stage="idle"
        self.pipeline=Counter()
        self.record_errors=0
        self.last_record=0
        self.last_entry_ms=0

    def select_profile(self,profile):
        base.require(profile in PROFILES,"Неизвестный профиль")
        with base.old.engine.lock,self.lock,base.process_lock():
            s=base.state()
            base.require(not base.trades() and (not s or s["mode"] not in ("running","closing")),"Поставьте на паузу и завершите сверку позиций")
            set_profile(profile);self.profile=profile;self.shadow.pending.clear();self._cache_at=0
        return self.status()

    def check_connection(self, force=False):
        def verify_identity(pair):
            s=base.state()
            base.require(not s or s.get("identity")==base.identity(pair),"Нужен прежний Demo-ключ")
        return self.connection.probe(verify_identity,force)

    def pause_for_lifecycle(self, timeout=5):
        # No exchange I/O. Stop new entries immediately; preserve pending
        # intents, open positions, closing mode and the risk halt.
        self.stop_entries.set()
        if not base.old.engine.lock.acquire(timeout=timeout):
            return False
        try:
            if not self.lock.acquire(timeout=timeout):
                return False
            try:
                self.stop_entries.set()
                with base.process_lock():
                    s=base.state()
                    if s and s["mode"]=="running":
                        s["mode"]="paused";base.put_state(s)
                    self._cache_at=0
                    self.message="Пауза входов; требуется сверка при наличии позиций"
                    return True
            finally:self.lock.release()
        finally:base.old.engine.lock.release()

    def startup(self):
        self.shutting_down.clear()
        self.connection=connection131.Connection()
        self.initialized=False
        base.require(self.pause_for_lifecycle(),"Не удалось безопасно поставить Demo на паузу")

    def shutdown(self):
        self.shutting_down.set()
        self.stop_entries.set()
        try:
            if not self.pause_for_lifecycle():
                base.log.warning("Demo shutdown: state not persisted; startup will pause and reconcile")
        except Exception:
            base.log.warning("Demo shutdown: state not persisted; startup will pause and reconcile")

    def control(self, action):
        base.require(not self.shutting_down.is_set(),"Сервер останавливается")
        self.profile=get_profile()
        if action in ("pause","close"):self.shadow.pending.clear()
        result=super().control(action)
        if action=="start":
            self.connection.success()
        elif action=="pause":
            self.message="Пауза входов"
        elif action=="close":
            self.message="Закрытие собственных позиций"
        self._cache_at=0
        return self.status()

    def trace(self,symbol,stage,reason,elapsed=0):
        self.pipeline[stage]+=1
        try:telemetry160.event(base.now(),symbol,stage,reason,elapsed)
        except Exception as exc:self.record_errors+=1;self.last_record_error=type(exc).__name__

    def entry_market(self,sym):
        stamp=base.now()
        row=self.hub.view(stamp).get(sym)
        base.require(row and row.get("book") and row.get("mark"),"stale_execution_quote")
        book,mark=row["book"],row["mark"]
        base.require(book.symbol==sym and mark["symbol"]==sym and 0<=stamp-book.stamp<=3000 and 0<=stamp-mark["time"]<=9000,"stale_execution_quote")
        return book.wire(),mark

    def prefetch(self,pair,s):
        # Only public contract selection + read-only fee/bracket data. Never
        # sign an order or cache portfolio state in this worker.
        now=time.monotonic()
        top=self.analysis_stats.get("top") or []
        if (self.observe_only or self.stats.get("block180") or self.profile!="active" or not top or self.stop_entries.is_set()
            or s["mode"]!="running" or now<demo._fast_after or now-self.prefetch_at<30
            or self.prefetch_thread and self.prefetch_thread.is_alive()
            or not 0<=base.now()-self.analysis_stats.get("at",0)<2000):return
        sym=top[0]["symbol"]
        if sym not in self.meta:return
        def warm():
            try:
                with demo.cycle_clock():self.entry_terms(pair,sym)
            except HTTPException as exc:
                if exc.status_code==429:
                    demo._entries_after=max(demo._entries_after,time.monotonic()+300)
                    demo._fast_after=max(demo._fast_after,time.monotonic()+300)
            except Exception:base.log.warning("Demo terms unavailable")
        self.prefetch_at=now
        self.prefetch_thread=threading.Thread(target=warm,daemon=True,name="demo161-terms")
        self.prefetch_thread.start()

    def entry_terms(self,pair,sym):
        with self.terms_lock:return self.read_terms(pair,sym)

    def read_terms(self,pair,sym):
        # Only short-lived account-specific fee/bracket metadata. Never
        # reuse balances, orders, leverage configuration or positions.
        key=(base.identity(pair),sym)
        now=time.monotonic()
        cached=self.term_cache.get(key)
        if cached and 0<=now-cached[0]<30:return cached[1]
        fee=base.signed(pair,"GET",base.COMMISSION,symbol=sym)
        tiers=self.term_cache.get((key[0],None))
        if not tiers or not 0<=now-tiers[0]<30:
            tiers=(now,base.signed(pair,"GET",base.BRACKET))
            self.term_cache[(key[0],None)]=tiers
        values=(fee,tiers[1])
        if len(self.term_cache)>=64:self.term_cache.clear()
        self.term_cache[key]=(now,(values[0],[x for x in values[1] if x["symbol"]==sym]))
        return self.term_cache[key][1]

    def scan(self,pair,s,snap,active,room):
        stamp=base.now()
        if not self.meta or stamp-self.meta_at>180000:
            self.meta=base.universe(base.public("exchangeInfo"));self.meta_at=stamp
            self.hub.set_universe(self.meta)
        self.feeds.start()
        self.hub.rotate([t["symbol"] for t in active],stamp)
        stamp=base.now()
        rows=self.hub.view(stamp);diagnostics=Counter()
        journal=base.trades(False,1500)
        # Late settlements can belong to older intents. Never truncate the fee window.
        if len(journal)==1500:journal=base.trades(False)
        self.performance=intelligence160.outcomes(journal)
        block=admission(journal,self.profile,stamp,s.get("session_started"))
        daily=risk180.budget(journal,stamp,risk180.get_limit())
        existing={t["symbol"] for t in active}
        direction_used={i:sum((D(t["reserved"]) for t in active if t["direction"]==i),D(0)) for i in (-1,1)}
        recent={t["symbol"] for t in journal if stamp-t.get("closed",t.get("updated",t["opened"]))<PROFILES[self.profile]["cooldown"]*1000}
        candidates=[];evaluations={};symbol_reasons={}
        for sym,r in rows.items():
            e=intelligence160.evaluate(r,self.profile,stamp,base.FEE_FLOOR,base.SLIP,stats=self.performance)
            evaluations[sym]=e;d=e.decision
            symbol_reasons[sym]=d.reason
            if d.side=="HOLD":diagnostics[d.reason]+=1;continue
            if sym in existing or (not risk180.free() and sym in recent):diagnostics["active_or_cooldown"]+=1;symbol_reasons[sym]="active_or_cooldown";continue
            if direction_used[1 if d.side=="LONG" else -1]>=base.WORK/2-base.MIN_MARGIN:
                diagnostics["direction_concentration"]+=1;symbol_reasons[sym]="direction_concentration";continue
            issue=risk180.lock(sym,1 if d.side=="LONG" else -1,rows,active,journal,stamp)
            if not issue and self.profile=="active":
                reason,_=observe180.features(r,d)
                if reason!="pass":issue=reason
            if issue:
                diagnostics[issue]+=1;symbol_reasons[sym]=issue;continue
            if self.profile=="active":
                gate=edge170.assess(r,d,self.performance)
                if gate["reason"]!="pass":
                    diagnostics[gate["reason"]]+=1;symbol_reasons[sym]=gate["reason"];continue
            rank=d.score+(min(.15,gate["edge"]*10) if self.profile=="active" else 0)
            if self.profile in active140.EXPERIMENTAL:
                rank+=self.performance.get((d.strategy,1 if d.side=="LONG" else -1),{}).get("adjust",0)/100
                rank*=.8+.2*min(1,d.gross_move/max(d.stressed_cost,.000001))
            scoped=[t for t in journal if t.get("engine_version")==position150.VERSION and t.get("session_started")==s.get("session_started") and t.get("strategy")==d.strategy and t.get("net") is not None and 0<=stamp-t.get("closed",0)<1800000]
            scoped.sort(key=lambda t:t["closed"],reverse=True)
            if not risk180.free() and len(scoped)>=MAX_STREAK and all(D(t["net"])<0 for t in scoped[:MAX_STREAK]) and stamp-scoped[0]["closed"]<300000:
                diagnostics["strategy_loss_streak_cooldown"]+=1;symbol_reasons[sym]="strategy_loss_streak_cooldown";continue
            candidates.append((rank,sym,r,d))
        candidates.sort(key=lambda x:x[0],reverse=True)
        h=self.hub.status()
        self.pipeline["scan"]+=1
        self.pipeline["eligible_signals"]+=len(candidates)
        self.reason_totals.update(diagnostics)
        self.stats=dict(eligible=h["eligible"],observed=h["observed"],focus=len(rows),
          candidates=len(candidates),regime="no_edge" if not candidates else "confirmed_flow",
          longs=sum(x[3].side=="LONG" for x in candidates),shorts=sum(x[3].side=="SHORT" for x in candidates),
          reasons=dict(diagnostics),reason_totals=dict(self.reason_totals),at=stamp,watchlist=[dict(symbol=k,spread=(v["book"].ask-v["book"].bid)/v["book"].mid if v["book"] else None,depth=v["depth"],flow=v["flow"],
                    reason=symbol_reasons[k],regime=evaluations[k].regime,details=list(evaluations[k].details),signal=next((x[3].side for x in candidates if x[1]==k),"HOLD")) for k,v in rows.items()])
        if not all(h["streams"][k]["connected"] and stamp-h["streams"][k]["last"]<=15000 for k in ("broad","depth","market")):
            self.shadow.pending.clear()
            self.trace("*","blocked","stream_not_ready")
            self.stats["reasons"]["stream_not_ready"]=1
            self.message="Ожидание свежих данных всех WebSocket-потоков";return
        try:
            completed=self.shadow.update(rows,evaluations,stamp)
            if completed:
                with closing(connect()) as db,db:
                    schema(db)
                    db.executemany("INSERT INTO demo130_shadow VALUES(?,?,?,?,?,?,?)",completed)
                    db.execute("DELETE FROM demo130_shadow WHERE rowid NOT IN (SELECT rowid FROM demo130_shadow ORDER BY rowid DESC LIMIT 10000)")
        except Exception:
            base.log.warning("Optional shadow telemetry unavailable")
        if not risk180.free() and self.profile in active140.EXPERIMENTAL and len(active)>=4:
            block="experimental_position_cap"
        if time.monotonic()<demo._entries_after:block="api_usage_backoff"
        if self.observe_only:block="observation_only"
        if daily["blocked"]:block="daily_loss_limit"
        self.stats["block180"]=block
        if block:
            self.trace("*","blocked",block)
            self.stats["reasons"][block]=1;self.message="Входы временно ограничены: "+block;return
        if not candidates:
            self.message="WebSocket: ожидание направленного сигнала" if self.profile in active140.EXPERIMENTAL else "WebSocket: прогрев / ожидание преимущества после расходов";return
        # A single signed writer and one intent per risk cycle. Several positions
        # may coexist. No parallel reservation race or mandatory trade quota.
        # Try another candidate only after a pre-intent refusal. A persisted
        # intent (including unfilled FOK) changes the journal; never retry it.
        for _,sym,r,d in candidates[:3]:
            if self.stop_entries.is_set():return
            before=base.trades(False,1)
            begin=base.now()
            self.pipeline["preflight"]+=1
            self.entry_stage="preflight"
            try:
                intent=self.prepare_entry(pair,s,snap,active,min(room,D(PROFILES[self.profile]["margin"])),direction_used,sym,r["book"].wire(),r["mark"],d,abs(D(r["mark"]["lastFundingRate"])))
                result="protected" if intent and intent.get("state")=="protected" else ("gtx_unfilled" if intent and intent.get("entry_type")=="GTX" else "fok_unfilled")
                self.last_entry_ms=base.now()-begin
                self.trace(sym,result,d.strategy+" "+d.side,self.last_entry_ms)
                self.message="Позиция защищена" if result=="protected" else result
                return
            except HTTPException as exc:
                self.trace(sym,self.entry_stage,exc.detail,base.now()-begin)
                if exc.status_code!=409 or base.trades()!=active or base.trades(False,1)!=before:raise
                diagnostics[str(exc.detail)]+=1
                self.reason_totals[str(exc.detail)]+=1
                self.stats["reasons"]=dict(diagnostics)
                for item in self.stats["watchlist"]:
                    if item["symbol"]==sym:item["reason"]=str(exc.detail)
            except Exception as exc:
                self.trace(sym,self.entry_stage,type(exc).__name__,base.now()-begin)
                raise
        self.message="Вход отклонён при сверке актуального сигнала"

    def revalidate_signal(self,sym,d,fee,funding):
        stamp=base.now()
        status=self.hub.status()
        base.require(all(status["streams"][k]["connected"] and stamp-status["streams"][k]["last"]<=15000 for k in ("broad","depth","market")),"WebSocket отключился")
        evaluation=intelligence160.evaluate(self.hub.view(stamp).get(sym),self.profile,stamp,fee,base.SLIP,funding,stats=self.performance,preferred=d.strategy)
        fresh=evaluation.decision
        self._fresh_features={"regime":evaluation.regime,"details":list(evaluation.details)}
        switch=self.profile=="active" and d.side in ("LONG","SHORT") and fresh.side==d.side and fresh.strategy!=d.strategy
        if switch:
            row=self.hub.view(stamp).get(sym)
            base.require(row and fresh.reason=="experimental_signal","switch_unconfirmed")
            reason,_=observe180.features(row,fresh)
            base.require(reason=="pass",reason)
            gate=edge170.assess(row,fresh,self.performance)
            base.require(gate["reason"]=="pass",gate["reason"])
            state=base.state() or {}
            recent=sorted((t for t in base.trades(False) if t.get("engine_version")==position150.VERSION and
                t.get("session_started")==state.get("session_started") and t.get("net") is not None and
                t.get("strategy")==fresh.strategy and 0<=stamp-t.get("closed",0)<1800000),
                key=lambda t:t["closed"],reverse=True)
            base.require(risk180.free() or not (len(recent)>=MAX_STREAK and stamp-recent[0]["closed"]<300000 and
                all(D(t["net"])<0 for t in recent[:MAX_STREAK])),"strategy_loss_streak_cooldown")
            self._fresh_features["previous_strategy"]=d.strategy
            self.trace(sym,"switch",d.strategy+" → "+fresh.strategy+" "+fresh.side)
        base.require(fresh.side==d.side and (fresh.strategy==d.strategy or switch),"recheck:"+d.strategy+"/"+d.side+" → "+fresh.reason+"/"+fresh.side+"/"+fresh.strategy)
        return fresh

    def build_plan(self,*args):
        row=self.hub.view().get(args[0])
        vol=position150.volatility(row,base.now())
        if vol and self.profile=="active" and row:
            # Include broad market turbulence within the existing stop cap.
            shock=max((abs(v) for v in row.get("trend",{}).values()),default=0.)
            vol*=D(str(1+min(.35,shock*10)))
        d=args[4]
        stats=self.performance.get((d.strategy,1 if d.side=="LONG" else -1),{})
        proven=stats.get("n",0)>=40 and stats.get("mean",0)>.001 and stats.get("coverage",0)>.55
        management={"trial180":True,"proven":proven,"profile":self.profile,"volatility":vol}
        return base.make_plan(*args,experimental=self.profile in active140.EXPERIMENTAL,management=management)

    def finalize_plan(self,t,d):
        t["profile"]=self.profile
        t["engine_version"]="1.8.3"
        t["signal_checked_ms"]=base.now()
        t["features"]=self._fresh_features
        self._fresh_features={}
        if self.profile in active140.EXPERIMENTAL:
            t["signal_score"]=round(d.score*100,1)
        if self.profile!="adaptive" or d.strategy=="scalping":
            t["soft_hold"]=PROFILES[self.profile]["hold"]
            # Bounded hard deadline; initial exchange stop never widened.
            hard={"active":300,"research":240,"turbo":120,"scalping":180,"adaptive":300}[self.profile]
            t["expires"]=t["opened"]+hard*1000
        else:
            t["soft_hold"]=max(60,(t["expires"]-t["opened"])//2000)
        t["management_version"]=position150.VERSION
        t["mfe_net"]="0";t["mae_net"]="0"

    def reconcile(self,pair,t,p,orders,flatten):
        # Only own, matched, protected positions. All emergency / mismatches
        # and exchange protection checks continue through the old reconciler.
        if t["state"]=="maker_pending":
            return maker160.resolve(self,pair,t)
        profile=t.get("profile","adaptive")
        expected={t["id"]+"stop",t["id"]+"target"}
        amount=p["amount"] if p else D(0)
        if t.get("management_version")==position150.VERSION and amount and t["state"]=="protected" and not t.get("exit_id") and amount==t["direction"]*D(t.get("filled",t["qty"])):
            if flatten or not expected<={a["clientAlgoId"] for a in orders} or (t.get("verified_ms") and not fill161.verified(t,orders)):
                if not flatten:self.entry_fault(t,"exchange_protection_missing")
                self.close_position(pair,t,amount,"account_emergency" if flatten else "exchange_protection_missing")
                return
            stamp=base.now()
            row=self.hub.view(stamp).get(t["symbol"])
            pnl=position150.quote_pnl(t,row,stamp)
            read=self.position_signals.get(t["id"],{})
            fresh=0<=stamp-read.get("at",0)<=3000
            if pnl is not None:
                t["mfe_net"]=str(max(D(t.get("mfe_net","0")),pnl[1],D(read.get("mfe","0")) if fresh else pnl[1]))
                t["mae_net"]=str(min(D(t.get("mae_net","0")),pnl[1],D(read.get("mae","0")) if fresh else pnl[1]))
                t["last_estimated_net"]=str(pnl[1])
            if fresh:t["last_position_signal"]=read.get("signal")
            opposed=(stamp-read["opposed_since"])/1000 if fresh and read.get("opposed_since") else 0
            reason=position150.exit_reason(t,stamp,pnl,opposed)
            if reason:
                if maker160.eligible(t,reason,row,stamp) and not self.stop_entries.is_set():
                    return maker160.submit(self,pair,t,amount,row["book"])
                self.close_position(pair,t,amount,reason)
                return
            base.save(t,"protected","Position management: hold")
            return
        if not flatten and profile in PROFILES and (profile!="adaptive" or t.get("strategy")=="scalping") and amount and t["state"]=="protected" and not t.get("exit_id") and amount==t["direction"]*D(t.get("filled",t["qty"])) and expected<={a["clientAlgoId"] for a in orders} and base.now()<t["expires"]:
            row=self.hub.view().get(t["symbol"])
            estimate=net_exit(t,row["book"] if row else None,base.now())
            goal=max(D(PROFILES[profile]["net_goal"]),abs(amount)*D(t["entry"])*D(".0003"))
            weakening=row and row["flow"] is not None and row["depth"] is not None and t["direction"]*row["flow"]<-.15 and t["direction"]*row["depth"]<-.12
            if estimate is not None and (estimate>=goal or weakening and estimate>=goal/2):
                self.close_position(pair,t,amount,"Ослабление сигнала с расчётной прибылью" if weakening and estimate<goal else "Цель расчётной чистой прибыли")
                return
        return super().reconcile(pair,t,p,orders,flatten)

    def finish(self,pair,t,orders):
        super().finish(pair,t,orders)
        if t.get("management_version")==position150.VERSION and t.get("exit_price"):
            try:
                with closing(connect()) as db,db:
                    schema(db)
                    exit_at=t.get("exit_fill_ms",t["closed"])
                    db.executemany("INSERT OR IGNORE INTO demo150_followup VALUES(?,?,?,?,?,?,NULL,NULL)",[(t["id"],t["symbol"],t["direction"],t["exit_price"],exit_at+h*1000,h) for h in position150.HORIZONS])
            except Exception:
                base.log.warning("Post-exit scheduling failed")

    def observe_positions(self,rows,stamp):
        previous=self.position_signals
        results={}
        for t in self.position_view:
            if t.get("management_version")!=position150.VERSION:continue
            row=rows.get(t["symbol"])
            pnl=position150.quote_pnl(t,row,stamp)
            prev=previous.get(t["id"],{})
            if pnl is None:continue
            decision=intelligence160.evaluate(row,t["profile"],stamp,D(t["taker_fee"]),base.SLIP,stats=self.performance).decision
            opposite=decision.side==("SHORT" if t["direction"]==1 else "LONG")
            since=(prev.get("opposed_since") or stamp) if opposite and 0<=stamp-prev.get("at",0)<=2500 else stamp if opposite else 0
            results[t["id"]]=dict(at=stamp,opposed_since=since,signal=decision.side,mfe=str(max(D(prev.get("mfe","0")),pnl[1])),mae=str(min(D(prev.get("mae","0")),pnl[1])),net=str(pnl[1]))
        self.position_signals=results

    def observe_followups(self,rows,stamp):
        with closing(connect()) as db,db:
            schema(db)
            pending=db.execute("SELECT trade_id,symbol,direction,exit_price,due,horizon FROM demo150_followup WHERE observed IS NULL AND due<=? ORDER BY due LIMIT 200",(stamp,)).fetchall()
            for tid,sym,direction,exit_price,due,h in pending:
                row=rows.get(sym);book=row.get("book") if row else None
                # Never backfill missed observations with a later quote.
                if stamp-due<=5000 and book and due-1000<=book.stamp<=stamp and stamp-book.stamp<=3000:
                    p=D(str(book.bid if direction==1 else book.ask))
                    move=str(direction*(p/D(exit_price)-1))
                elif stamp-due>5000:move=None
                else:continue
                db.execute("UPDATE demo150_followup SET observed=?,move=? WHERE trade_id=? AND horizon=?",(stamp,move,tid,h))

    def on_snapshot(self,s,snap,active):
        self.connection.success()
        rows=[]
        for t in active:
            p=snap["positions"].get(t["symbol"])
            if p:
                item=dict(symbol=t["symbol"],side=t["side"],qty=str(p["amount"]),margin=str(p["margin"]),pnl=str(p["pnl"]),leverage=t["leverage"],state=t["state"],stop=t["stop"],target=t["target"])
                if t.get("management_version")==position150.VERSION and t.get("entry") and t["state"]=="protected":
                    item.update({k:t[k] for k in ("id","direction","entry","cost","taker_fee","profile","management_version","opened","expires","mfe_net","mae_net")})
                    item.update(engine_version=t.get("engine_version"),commission_rates=t.get("commission_rates"),funding_estimate=t.get("funding_estimate","0"))
                    item["filled"]=t.get("filled",t["qty"]);item["qty"]=str(abs(p["amount"]))
                rows.append(item)
        self.position_view=rows
        self._cache_at=0
        if self.meta:self.hub.rotate([t["symbol"] for t in active])
        stamp=base.now()
        with closing(connect()) as db,db:
            schema(db)
            db.execute("INSERT OR REPLACE INTO demo120_equity VALUES(?,?,?,?)",(stamp//60000,stamp,s["allocated"],s["used"]))

    def status(self):
        stamp=base.now()
        if self._status_cache is not None and stamp-self._cache_at<2000:
            result=dict(self._status_cache)
        else:
            result=super().status()
            ledger=base.trades(False)
            settled=[t for t in ledger if t.get("net") is not None]
            fees=sum((D(t.get("fees","0")) for t in settled),D(0))
            gross=sum((D(t.get("gross_pnl","0")) for t in settled),D(0))
            funding=sum((D(t.get("funding","0")) for t in settled),D(0))
            wins=sum(D(t["net"])>0 for t in settled)
            losses=sum(D(t["net"])<0 for t in settled)
            durations=[max(0,t["closed"]-t["opened"]) for t in settled if "closed" in t]
            latencies=[t["entry_ack_ms"]-t["opened"] for t in ledger[:500] if "entry_ack_ms" in t and t["entry_ack_ms"]>=t["opened"]]
            versions={};loss_reasons=Counter()
            for t in settled:
                if D(t["net"])<0:loss_reasons[t.get("exit_reason") or t.get("note") or "unknown"]+=1
                v=t.get("engine_version","1.2.0" if "profile" in t else "1.1.0")
                a=versions.setdefault(v,dict(count=0,wins=0,net=D(0),fees=D(0)))
                a["count"]+=1;a["wins"]+=D(t["net"])>0;a["net"]+=D(t["net"]);a["fees"]+=D(t.get("fees","0"))
            for a in versions.values():
                a["net"]=str(a["net"]);a["fees"]=str(a["fees"])
            with closing(connect()) as db:
                schema(db)
                events=telemetry160.recent(db)
                attempts=telemetry160.attempts(db)
                followups=[dict(horizon=h,scheduled=total,observed=n,available=a,average=mean) for h,total,n,a,mean in db.execute("SELECT horizon,COUNT(*),COUNT(observed),COUNT(move),AVG(CAST(move AS REAL)) FROM demo150_followup GROUP BY horizon")]
                shadow=[dict(strategy=k,count=n,mean=mean,wins=w) for k,n,mean,w in db.execute("SELECT strategy,COUNT(net),AVG(net),SUM(CASE WHEN net>0 THEN 1 ELSE 0 END) FROM demo130_shadow WHERE net IS NOT NULL GROUP BY strategy")]
            result.update(version="1.8.3",maker_stats=dict(attempts=sum(bool(t.get("maker_id")) for t in ledger),fills=sum(t.get("maker_fill_count",0) for t in settled if t.get("maker_id"))),entry_events=events,attempts182=attempts,fee_efficiency=position150.fee_metrics(settled),fee_current=position150.fee_metrics([t for t in settled if t.get("engine_version")==position150.VERSION]),fee_by_strategy={k:position150.fee_metrics([t for t in settled if t["strategy"]==k]) for k in {t["strategy"] for t in settled}},followups=followups,maker_shadow_saving=str(sum((D(t.get("maker_fee_saving_estimate","0")) for t in settled),D(0))),versions=versions,shadow=shadow,loss_reasons=dict(loss_reasons),profile=get_profile(),closed_count=len(settled),wins=wins,losses=losses,
                fees=str(fees),gross=str(gross),funding=str(funding),win_rate=wins/len(settled)*100 if settled else None,
                average_net=str(D(result["net"])/len(settled)) if settled else None,
                avg_duration_ms=sum(durations)/len(durations) if durations else None,
                avg_entry_ms=sum(latencies)/len(latencies) if latencies else None,
                positions=self.position_view,cycle_ms=self.last_cycle_ms,profile_settings=PROFILES[get_profile()])
            current=[t for t in ledger if t.get("engine_version")==position150.VERSION]
            current.sort(key=lambda t:t.get("state")=="done")
            result["execution161"]=[{k:t.get(k) for k in ("symbol","state","submitted_ms","response_ms","entry_ack_ms","stop_ack_ms","target_ack_ms","verified_ms","execution_fault","recovery_reason","exit_reason","entry_type","economics","not_found_checks","lookup_error","tp_anomaly")} for t in current[:12]]
            result["loss161"]=dict(Counter("technical" if t.get("execution_fault") else "other" for t in current if D(t.get("net") or 0)<0))
            result["trial"]=risk180.summary(ledger,self.boot180,stamp)
            result["last182"]=max((t.get("closed") or 0 for t in settled),default=0)
            self._status_cache=dict(result);self._cache_at=stamp
        result["streams"]=self.hub.status()
        result["models180"]={k:{a:m.get(a) for a in ("status","n","train","test","selected","net","brier","baseline","last")} for k,m in self.learned.items()}
        result["observe_only"]=self.observe_only
        result["model_veto"]=self.use180
        result["observations180"]=self.research.report
        result["fit183"]=self.fit_status
        result["research_errors"]=self.research.errors
        result["recordError182"]=getattr(self,"last_record_error","")
        result["routes182"]=demo.route_summary()
        result["missed182"]=self.research.dropped
        result["groups182"]=self.research.groups
        result["coverage182"]=self.research.coverage

        result["usage180"]=dict(demo.usage,backoff=max(0,round(demo._entries_after-time.monotonic(),1)))
        result["edge_shadow"]=self.edge_shadow.report
        result["request_ms"]=base.request_ms.copy()
        result["connection"]=self.connection.view()
        result["reconciliation"]=dict(last_check=self.last_check,retry=self.retry,
                                      errors=self.errors, message=self.message)
        if result["mode"] in ("paused","off") and not result["active"]:
            result["message"]="Пауза входов" if result["mode"]=="paused" else "Автоторговля не запущена"
        result["resources"]=dict(cpu_pct=self.cpu_pct,peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
        result["position_analysis"]=dict(self.position_signals)
        result["pipeline"]=dict(self.pipeline)
        result["adaptation"]=[dict(strategy=k,side="LONG" if sign==1 else "SHORT",**v) for (k,sign),v in self.performance.items()]
        result["tape"]=dict(last=self.last_record,errors=self.record_errors)
        result["analysis"]=dict(self.analysis_stats)
        result["shadow_pending"]=len(self.shadow.pending)
        return result

    def tick(self):
        start=time.monotonic()
        self.profile=get_profile()
        if self.shutting_down.is_set():return
        with demo.cycle_clock():super().tick()
        self.last_cycle_ms=int((time.monotonic()-start)*1000)
        t,c=time.monotonic(),time.process_time()
        prev_t,prev_c=self._cpu_sample
        self.cpu_pct=round(100*(c-prev_c)/max(.001,t-prev_t),1)
        self._cpu_sample=(t,c)
        if t-self._focus_at>=180:
            self._focus_at=t
            self.hub.set_focus_limit(self.hub.focus_limit+(8 if self.cpu_pct<35 else -8 if self.cpu_pct>70 else 0))
        self._cache_at=0

    def train_if_due(self, stamp):
        if stamp<self.next_fit or (self.trainer and self.trainer.is_alive()):return
        self.next_fit=stamp+1800000
        def run():
            try:
                result=learn180.train(automatic=True)
                self.learned=result
                self.fit_status="Проверка завершена · "+time.strftime("%H:%M")
            except Exception as exc:
                self.fit_status="Ошибка обучения · "+type(exc).__name__
        self.fit_status="Оценка выборки"
        self.trainer=threading.Thread(target=run,daemon=True,name="demo183-train")
        self.trainer.start()

    def analysis_loop(self,stop):
        while not stop.is_set() and not self.shutting_down.is_set():
            start=time.monotonic()
            try:
                stamp=base.now();profile=self.profile;rows=self.hub.view(stamp)
                evaluated=[(sym,intelligence160.evaluate(r,profile,stamp,base.FEE_FLOOR,base.SLIP,stats=self.performance).decision) for sym,r in rows.items()]
                ranked=sorted(((sym,d) for sym,d in evaluated if d.side!="HOLD"),key=lambda x:x[1].score,reverse=True)
                if profile=="active":
                    try:
                        with self.hub.lock:broad=dict(self.hub.books)
                        self.research.step(stamp,rows,ranked,self.performance,broad)
                        if rows:self.train_if_due(stamp)
                    except Exception:self.research.errors+=1
                    self.edge_shadow.step(stamp,rows,ranked)
                    ranked=[(k,d) for k,d in ranked if observe180.features(rows[k],d)[0]=="pass" and edge170.assess(rows[k],d,self.performance)["reason"]=="pass"]
                self.observe_positions(rows,stamp)
                if profile=="active" and ranked and not self.stop_entries.is_set() and time.monotonic()>=demo._fast_after:
                    if not self.observe_only and not self.stats.get("block180"):self.signal_ready.set()
                try:
                    if rows and not self.stop_entries.is_set():
                        telemetry160.record(stamp,rows)
                        self.last_record=stamp
                    self.observe_followups(rows,stamp)
                except Exception as exc:self.record_errors+=1;self.last_record_error=type(exc).__name__
                self.analysis_cycles+=1
                self.analysis_stats=dict(at=stamp,profile=profile,cycles=self.analysis_cycles,observed=len(rows),candidates=len(ranked),reasons=dict(Counter(d.reason for _,d in evaluated)),top=[dict(symbol=s,side=d.side,score=round(d.score*100,1) if profile in active140.EXPERIMENTAL else None,net=d.gross_move-d.stressed_cost) for s,d in ranked[:8]],duration_ms=round((time.monotonic()-start)*1000))
            except Exception:
                base.log.warning("Optional analysis cycle failed")
            stop.wait(max(.01,1-(time.monotonic()-start)))

    def monitor(self,stop):
        analysis_stop=threading.Event()
        worker=threading.Thread(target=self.analysis_loop,args=(analysis_stop,),daemon=True,name="demo160-analysis")
        worker.start()
        try:
            while not stop.is_set():
                # Wake on fresh candidates; coalesce notifications during
                # signed I/O. A quiet market still gets periodic reconciliation.
                quiet=False
                if self.profile=="active" and not self.position_view and (self.stats.get("block180") or not self.analysis_stats.get("top")):
                    try:quiet=not base.trades()
                    except Exception:base.log.warning("Could not verify idle state")
                deadline=time.monotonic()+(12 if quiet else PROFILES[self.profile]["interval"])
                while time.monotonic()<deadline and not stop.is_set():
                    if self.signal_ready.wait(.2):break
                if stop.is_set():break
                self.signal_ready.clear()
                started=time.monotonic()
                self.tick()
                if stop.wait(max(0,1-(time.monotonic()-started))):break
                # Stop public sockets when not observing an active session.
                if not base.engaged():
                    if any(t.is_alive() for t in self.feeds.threads):
                        self.feeds.close()
                    if not stop.is_set() and not self.shutting_down.is_set():
                        try:self.check_connection()
                        except Exception:
                            base.log.warning("Optional Demo connection check failed")
        finally:
            analysis_stop.set();worker.join(timeout=2);self.feeds.close()


engine=Engine()
router=APIRouter(prefix="/demo120",dependencies=[Depends(demo.local)])
page=APIRouter()

@router.get("/status")
def status():
    return engine.status()

@router.post("/connection/check")
def check_connection(request:Request):
    if request.headers.get("X-BQA-Execution")!="demo-only":
        raise HTTPException(403,"Требуется подтверждение Demo")
    base.require(not engine.shutting_down.is_set(),"Сервер останавливается")
    return engine.check_connection(True)

@router.get("/equity")
def equity(hours:int=24):
    base.require(hours in (1,24,168),"Допустимые периоды: 1, 24, 168")
    return equity_series(hours)

@router.post("/control/{action}")
def control(action:str,request:Request):
    if request.headers.get("X-BQA-Execution")!="demo-only":
        raise HTTPException(403,"Требуется подтверждение Demo")
    base.require(action in ("start","pause","close"),"Неизвестная команда")
    return engine.control(action)

@router.post("/profile/{profile}")
def profile(profile:str,request:Request):
    if request.headers.get("X-BQA-Execution")!="demo-only":
        raise HTTPException(403,"Требуется подтверждение Demo")
    return engine.select_profile(profile)

@router.post("/daily-limit/{amount}")
def daily_limit(amount:int,request:Request):
    if request.headers.get("X-BQA-Execution")!="demo-only":
        raise HTTPException(403,"Требуется подтверждение Demo")
    try:
        risk180.validate_limit(amount)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    with base.old.engine.lock,engine.lock,base.process_lock():
        s=base.state()
        base.require((not s or s.get("mode") in ("paused","off")) and not base.trades(),
                     "Нажмите «Пауза» и завершите сверку позиций")
        risk180.set_limit(amount)
        engine._cache_at=0
    return {"limit":amount}

@page.get("/demo183",include_in_schema=False)
@page.get("/demo182",include_in_schema=False)
@page.get("/demo181",include_in_schema=False)
@page.get("/demo180",include_in_schema=False)
@page.get("/demo170",include_in_schema=False)
@page.get("/demo161",include_in_schema=False)
@page.get("/demo160",include_in_schema=False)
@page.get("/demo150",include_in_schema=False)
@page.get("/demo140",include_in_schema=False)
@page.get("/demo131",include_in_schema=False)
@page.get("/demo130",include_in_schema=False)
@page.get("/demo120",include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).with_name("demo120.html"),media_type="text/html")
