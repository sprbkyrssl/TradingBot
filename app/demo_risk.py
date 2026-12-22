"""Persistent account-level limits for one dedicated Demo account per database."""
from contextlib import closing
from decimal import Decimal as D
from .history import connect
from .risk import Rules
from . import testnet as demo

RULES = Rules()
DAY = 86_400_000
REASONS = {'daily': 'Достигнут дневной лимит Demo',
           'drawdown': 'Достигнут предел просадки Demo'}


def state(db):
    db.execute("""CREATE TABLE IF NOT EXISTS demo_risk(
        id INTEGER PRIMARY KEY CHECK(id=1), checked INTEGER NOT NULL,
        equity TEXT NOT NULL, opening TEXT NOT NULL, peak TEXT NOT NULL, halt TEXT)""")
    return db.execute('SELECT checked,equity,opening,peak,halt FROM demo_risk WHERE id=1').fetchone()


def describe(row):
    data = dict(daily_limit=str(RULES.daily), drawdown_limit=str(RULES.drawdown))
    if row is None:
        return dict(data, checked=0, halt=None)
    checked, equity, opening, peak, halt = row
    return dict(data, checked=checked, equity=equity, halt=halt,
                reason=REASONS.get(halt), daily_loss=str(max(D(0),D(opening)-D(equity))),
                drawdown=str(D(peak)-D(equity)))


def status():
    with closing(connect()) as db:
        return describe(state(db))


def observe(snapshot, now):
    try:
        equity=demo.num(snapshot.get('margin_balance'))
    except (ArithmeticError, ValueError):
        demo.fail('Нет корректного маржинального баланса Demo', 502)
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        old=state(db)
        opening=peak=equity
        halt=None
        if old:
            checked, _, start, high, halt=old
            if now < checked:
                demo.fail('Проверьте время Ubuntu. Снимок Demo старше предыдущего',409)
            peak=max(D(high), equity)
            if checked//DAY == now//DAY:
                opening=D(start)
            elif halt=='daily':
                halt=None
        if peak-equity >= RULES.drawdown:
            halt='drawdown'
        elif halt is None and opening-equity >= RULES.daily:
            halt='daily'
        row=(now,str(equity),str(opening),str(peak),halt)
        db.execute('INSERT OR REPLACE INTO demo_risk VALUES(1,?,?,?,?,?)',row)
    return describe(row)


def allow_entry(risk, active):
    if risk['halt']:
        demo.fail(risk['reason'],409)
    reserve=RULES.risk*(active+1)
    if (D(risk['daily_loss'])+reserve > RULES.daily or
            D(risk['drawdown'])+reserve > RULES.drawdown):
        demo.fail('Недостаточно запаса до лимита потерь Demo',409)
