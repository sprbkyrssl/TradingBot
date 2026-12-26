"""Mirror new Paper entries on a dedicated Binance USD-M demo account."""
import hashlib
import json
import logging
import threading
from contextlib import closing
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, Request

from . import paper, testnet as demo
from .history import connect
from . import demo_risk

ORDER = '/fapi/v1/order'
ALGO = '/fapi/v1/algoOrder'
OPEN = '/fapi/v1/openAlgoOrders'
CONFIG = '/fapi/v1/symbolConfig'
SLOT = demo.CAP / 2
TERMINAL = {'FILLED', 'EXPIRED', 'CANCELED', 'REJECTED', 'EXPIRED_IN_MATCH'}
log = logging.getLogger('demo.execution')


def exchange(pair, method, path, **params):
    demo.require_on()
    if (method, path) not in {
        ('GET', CONFIG), ('GET', OPEN), ('GET', ORDER),
        ('POST', ORDER), ('POST', ALGO), ('DELETE', ALGO),
    }:
        demo.fail('Недоступная операция Demo')
    return demo._send(method, path, pair, params, expect_list=path in (OPEN, CONFIG))


def journal():
    db = connect()
    db.execute("""CREATE TABLE IF NOT EXISTS demo_trades(
        id TEXT PRIMARY KEY, symbol TEXT, opened INTEGER, payload TEXT,
        UNIQUE(symbol, opened))""")
    return db


def records(active=True):
    with closing(journal()) as db:
        query = "SELECT payload FROM demo_trades"
        if active:
            query += " WHERE json_extract(payload,'$.state') != 'done'"
        query += ' ORDER BY rowid DESC' + ('' if active else ' LIMIT 12')
        return [json.loads(row[0]) for row in db.execute(query)]


def save(trade, state, note, *, create=False):
    trade.update(state=state, note=note, updated=paper.now_ms())
    with closing(journal()) as db, db:
        if create:
            cursor = db.execute('INSERT OR IGNORE INTO demo_trades VALUES(?,?,?,?)',
                                (trade['id'], trade['symbol'], trade['opened'], json.dumps(trade)))
            return cursor.rowcount == 1
        db.execute('UPDATE demo_trades SET payload=? WHERE id=?', (json.dumps(trade), trade['id']))


def opened_ms(position):
    return position['expires'] - position['hours'] * 3600000


def same_position(trade, position):
    return position and opened_ms(position) == trade['opened'] and position['d'] == trade['direction']


def plan(symbol, position):
    info = demo.public('exchangeInfo')
    mark = demo.public('premiumIndex', symbol=symbol)
    contract = next((c for c in info['symbols'] if c['symbol'] == symbol), None)
    if not contract or not {'LIMIT','MARKET','STOP_MARKET','TAKE_PROFIT_MARKET'}.issubset(contract['orderTypes']) or 'FOK' not in contract['timeInForce']:
        demo.fail('Контракт Demo с FOK недоступен')
    filters = {x['filterType']: x for x in contract['filters']}
    tick = demo.num(filters['PRICE_FILTER']['tickSize'])
    step = demo.num(filters['LOT_SIZE']['stepSize'])
    ref = demo.num(mark['markPrice'])
    d = position['d']
    if min(ref, step, tick) <= 0 or d not in (-1, 1):
        demo.fail('Некорректные параметры контракта')
    # FOK caps the limit price and prevents a resting entry.
    rounding = ROUND_FLOOR if d == 1 else ROUND_CEILING
    limit = (ref * (1 + d * D('.001')) / tick).to_integral_value(rounding) * tick
    stop = (position['stop'] / tick).to_integral_value(
        ROUND_CEILING if d == 1 else ROUND_FLOOR) * tick
    target = (position['target'] / tick).to_integral_value(rounding) * tick
    if min(d * (ref - stop), d * (target - limit), stop, target) <= 0:
        demo.fail('Цена вышла за границы сигнала')
    for trigger in (stop, target):
        if not demo.num(filters['PRICE_FILTER']['minPrice']) <= trigger <= demo.num(filters['PRICE_FILTER']['maxPrice']):
            demo.fail('Защита вне диапазона цен')
    risk_unit = abs(limit - stop) + (limit + stop) * D('.001')
    size = min(position['q'], SLOT / max(ref, limit), demo_risk.RULES.risk / risk_unit)
    qty = (size / step).to_integral_value(ROUND_FLOOR) * step
    if qty <= 0:
        demo.fail('Недостаточно номинала для шага количества')
    market = filters['MARKET_LOT_SIZE']
    market_step = demo.num(market['stepSize'])
    if not demo.num(market['minQty']) <= qty <= demo.num(market['maxQty']) or (market_step and qty % market_step):
        demo.fail('Количество вне диапазона рыночного выхода')
    side = 'BUY' if d == 1 else 'SELL'
    demo.validate(demo.Draft(symbol=symbol, side=side, price=limit, quantity=qty, capital=SLOT), info, mark)
    return dict(id='bqa'+uuid4().hex[:24], symbol=symbol, direction=d, opened=opened_ms(position),
                expires=position['expires'], qty=format(qty,'f'), price=format(limit,'f'),
                stop=format(stop,'f'), target=format(target,'f'), side=side,
                reverse='SELL' if d == 1 else 'BUY')


def submit_exit(pair, trade, quantity, reason):
    save(trade, 'closing', reason)
    result = exchange(pair, 'POST', ORDER, symbol=trade['symbol'], side=trade['reverse'],
                      type='MARKET', quantity=format(quantity, 'f'), reduceOnly='true',
                      newClientOrderId=trade['id']+'x', newOrderRespType='RESULT')
    if result.get('status') != 'FILLED':
        demo.fail('Проверьте исполнение выхода на Demo', 409)


def protect(pair, trade):
    for key, kind in [('stop', 'STOP_MARKET'), ('target', 'TAKE_PROFIT_MARKET')]:
        client_id = trade['id'] + key
        result = exchange(pair, 'POST', ALGO, symbol=trade['symbol'], side=trade['reverse'],
                          type=kind, algoType='CONDITIONAL', clientAlgoId=client_id,
                          triggerPrice=trade[key], workingType='MARK_PRICE',
                          quantity=trade['qty'], reduceOnly='true')
        if result.get('clientAlgoId') != client_id or result.get('algoStatus') != 'NEW':
            demo.fail('Защитный ордер не подтверждён', 502)
    save(trade, 'protected', 'SL и TP установлены')


def enter(pair, trade):
    if not save(trade, 'pending', 'Сверка входа', create=True):
        return
    result = exchange(pair, 'POST', ORDER, symbol=trade['symbol'], side=trade['side'],
                      type='LIMIT', price=trade['price'], quantity=trade['qty'], timeInForce='FOK',
                      newClientOrderId=trade['id'], newOrderRespType='RESULT')
    if result.get('clientOrderId') != trade['id'] or result.get('status') not in TERMINAL:
        demo.fail('Требуется сверка входа', 409)
    filled = demo.num(result['executedQty'])
    if not filled:
        save(trade, 'done', 'Вход без исполнения')
        return
    try:
        if filled != demo.num(trade['qty']):
            demo.fail('Неполное исполнение FOK', 409)
        protect(pair, trade)
    except Exception:
        submit_exit(pair, trade, filled, 'Выход из-за ошибки защиты')
        raise


def reconcile(pair, trade, position, amount, flatten):
    symbol = trade['symbol']
    if trade['state'] == 'pending':
        result = exchange(pair, 'GET', ORDER, symbol=symbol, origClientOrderId=trade['id'])
        if result.get('clientOrderId') != trade['id'] or result.get('status') not in TERMINAL:
            demo.fail('Вход ожидает подтверждения', 409)
        if not demo.num(result['executedQty']):
            save(trade, 'done', 'Вход без исполнения')
            return
        if not amount:
            demo.fail('Исполнение входа требует сверки с позицией', 409)
    if amount and amount != trade['direction'] * demo.num(trade['qty']):
        demo.fail('Размер позиции изменён. Проверьте демосчёт.', 409)
    if amount:
        if trade['state'] == 'closing':
            demo.fail('Сверьте незавершённый выход в Binance Demo', 409)
        if flatten or not same_position(trade, position) or paper.now_ms() >= trade['expires'] or trade['state'] != 'protected':
            submit_exit(pair, trade, abs(amount), 'Закрытие позиции Demo')
            return
    orders = exchange(pair, 'GET', OPEN, symbol=symbol)
    owned = {trade['id']+suffix for suffix in ('stop', 'target')}
    present = {r['clientAlgoId'] for r in orders if r['clientAlgoId'] in owned}
    if not amount:
        for client_id in present:
            exchange(pair, 'DELETE', ALGO, clientAlgoId=client_id)
        save(trade, 'done', 'Позиция закрыта')
    elif present != owned:
        submit_exit(pair, trade, abs(amount), 'Закрытие позиции Demo')


class Engine:
    def __init__(self):
        self.lock = threading.RLock()
        self.running = False
        self.flatten = False
        self.started = 0
        self.identity = None
        self.message = 'Автоисполнение отключено'
        self.checked = 0
        self.turn = 0
        self.source = 'ensemble'
        self.retry_after = 0
        self.failures = 0
        self.last_ok = 0
        self.recovering = False

    def status(self):
        return dict(source=self.source,running=self.running, closing=self.flatten, message=self.message,
                    risk=demo_risk.status(), last_ok=self.last_ok, failures=self.failures,
                    recovering=self.recovering, retry_after=self.retry_after,
                    unresolved=len(records()),
                    checked=self.checked, trades=[{k:v for k,v in row.items() if k!='identity'} for row in records(active=False)])

    def disable(self):
        with self.lock:
            if records():
                demo.fail('Сначала закройте позиции Demo и дождитесь сверки', 409)
            self.running = self.flatten = False
            self.message = 'Автоисполнение отключено'

    def start(self, flatten=False):
        with self.lock:
            demo.require_on()
            from . import demo110
            if not flatten and demo110.state() is not None:
                demo.fail("Demo v1.1 уже создан; используйте /demo110",409)
            if self.flatten and not flatten:
                demo.fail('Дождитесь завершения выхода', 409)
            if self.running and not flatten:
                return
            if flatten:
                # Block new entries even if checking the account fails.
                self.running = False
                self.flatten = False
                self.message = 'Входы отключены. Проверьте позиции Demo'
                if not records():
                    self.disable()
                    return
            if not flatten:
                account = paper.load()[1]
                self.source = getattr(account, "source", "ensemble")
                if account.mode != 'running' or not account.auto or account.halt:
                    demo.fail('Сначала запустите Paper Trading', 409)
            pair = demo.credentials()
            identity = hashlib.sha256(pair[0].encode()).hexdigest()
            active = records()
            if any(t['identity'] != identity for t in active):
                demo.fail('Для сверки нужен прежний ключ Demo', 409)
            if not flatten:
                if demo.signed(demo.MODE, pair).get('dualSidePosition') is not False:
                    demo.fail('Нужен односторонний режим Binance Demo', 409)
                snapshot = demo.account_data(pair)
                if not active and (snapshot['positions'] or demo.num(snapshot['margin_orders'])):
                    demo.fail('Нужен отдельный свободный демосчёт', 409)
                risk = demo_risk.observe(snapshot, paper.now_ms())
                if risk['halt']:
                    demo.fail(risk['reason'] + '. Используйте закрытие позиций бота.', 409)
            self.last_ok = 0
            self.checked = 0
            self.identity = identity
            self.started = paper.now_ms()
            self.running = True
            self.flatten = flatten
            self.message = 'Закрытие и сверка' if flatten else 'Ожидание новых сигналов'

    def cycle(self):
        pair = demo.credentials()
        if hashlib.sha256(pair[0].encode()).hexdigest() != self.identity:
            demo.fail('Ключ Demo изменился', 409)
        account = None if self.flatten else paper.load()[1]
        active = records()
        if any(t['identity'] != self.identity for t in active):
            demo.fail('Проверьте ключ и журнал Demo',409)
        if self.flatten and active and demo.signed(demo.MODE, pair).get('dualSidePosition') is not False:
            demo.fail('Проверьте режим счёта Demo перед закрытием',409)
        now = paper.now_ms()
        candidates = {}
        if not self.flatten and account.analysis_status == 'ready' and account.mode == 'running' and account.auto and not account.halt and not account.problem:
            for symbol, position in account.positions.items():
                opened = opened_ms(position)
                if position.get('source','ensemble') != self.source:
                    self.message = 'Источник Paper изменён. Перезапустите Demo после сверки'
                    continue
                if self.started <= opened <= now < min(opened + 15*paper.MIN, position['expires']):
                    candidates[symbol] = position
        if not active and not candidates and not self.recovering:
            if self.flatten:
                self.disable()
            else:
                if getattr(account,'source','ensemble') != self.source:
                    self.message = 'Источник Paper изменён. Перезапустите Demo после сверки'
                else:
                    self.message = 'Ожидание новых входов Paper Trading'
            return
        snapshot = demo.account_data(pair)
        self.snapshot_at = paper.now_ms()
        risk = None
        if not self.flatten:
            try:
                risk = demo_risk.observe(snapshot, paper.now_ms())
            except HTTPException:
                if not active:
                    raise
                # Missing risk data must not block an exit.
                self.flatten = True
            if risk and risk['halt']:
                self.flatten = True
        amounts = {p['symbol']:demo.num(p['amount']) for p in snapshot['positions']}
        errors = []
        for trade in active:
            symbol = trade['symbol']
            try:
                reconcile(pair, trade, None if self.flatten else account.positions.get(symbol), amounts.get(symbol, D(0)), self.flatten)
            except Exception as exc:
                errors.append(exc)
            candidates.pop(symbol, None)
        if errors:
            raise errors[0]
        if self.recovering:
            self.recovering = False
            self.message = 'Связь восстановлена. Сверка выхода' if self.flatten else 'Связь восстановлена. Входы со следующего цикла'
            return
        if self.flatten or len(active) >= 2 or not candidates or any(t['state'] != 'protected' for t in active):
            self.message = 'Сверка выхода' if self.flatten else 'Сверка позиций Demo'
            return
        demo_risk.allow_entry(risk, len(active))
        if set(amounts) - {t['symbol'] for t in active} or demo.num(snapshot['margin_orders']):
            demo.fail('Найдены посторонние позиции или заявки', 409)
        if demo.num(snapshot['available']) < SLOT:
            demo.fail('Недостаточно доступных средств Demo', 409)
        with closing(journal()) as db:
            fresh = [(sym, pos) for sym, pos in candidates.items() if not db.execute(
                'SELECT 1 FROM demo_trades WHERE symbol=? AND opened=?',
                (sym, opened_ms(pos))).fetchone()]
        if not fresh:
            self.message = 'Эти входы уже обработаны'
            return
        symbol, position = fresh[self.turn % len(fresh)]
        self.turn += 1
        if demo.signed(demo.MODE, pair).get('dualSidePosition') is not False:
            demo.fail('Нужен односторонний режим', 409)
        configs = exchange(pair, 'GET', CONFIG, symbol=symbol)
        if len(configs) != 1 or configs[0]['symbol'] != symbol or not 1 <= int(configs[0]['leverage']) <= 2:
            demo.fail('Проверьте плечо пары на Demo (допустимо 1× или 2×)', 409)
        if exchange(pair, 'GET', OPEN, symbol=symbol):
            demo.fail('На паре уже есть условные ордера', 409)
        trade = plan(symbol, position)
        trade['source'] = self.source
        trade['identity'] = self.identity
        latest = paper.load()[1]
        if paper.now_ms() >= min(trade['expires'], trade['opened'] + 15*paper.MIN):
            return
        if getattr(latest,'source','ensemble') != self.source:
            return
        if latest.analysis_status != 'ready' or latest.mode != 'running' or not latest.auto or latest.halt or latest.problem or not same_position(trade, latest.positions.get(symbol)):
            return
        if paper.now_ms() - risk['checked'] > 30000:
            demo.fail('Снимок риска устарел. Требуется повторная сверка', 409)
        enter(pair, trade)
        self.message = 'Вход обработан. Проверяйте журнал Demo'

    def tick(self):
        with self.lock:
            if not self.running or paper.now_ms() < self.retry_after:
                return
            try:
                demo.require_on()
                self.snapshot_at = 0
                self.cycle()
            except HTTPException as exc:
                self.message = exc.detail
                if exc.status_code in (429, 502, 503, 504):
                    self.backoff(exc.status_code == 429)
            except Exception as exc:
                self.message = 'Ошибка сверки Demo: '+type(exc).__name__
                log.error('Demo cycle failed (%s)', type(exc).__name__)
                self.backoff(False)
            else:
                if self.snapshot_at:
                    self.last_ok = self.snapshot_at
                self.failures = self.retry_after = 0
            self.checked = paper.now_ms()

    def backoff(self, limited):
        self.failures += 1
        self.recovering = True
        delay = 300 if limited else min(120, 15 * 2**min(self.failures-1, 3))
        self.retry_after = paper.now_ms() + delay * 1000

    def monitor(self, stop):
        while not stop.wait(15):
            self.tick()


engine = Engine()


@demo.router.post('/execution/{action}')
def control(action: Literal['start','close'], request: Request):
    if request.headers.get('X-BQA-Execution') != 'demo-only':
        demo.fail('Подтвердите действие для Binance Demo', 403)
    engine.start(flatten=action == 'close')
    return demo.status()
