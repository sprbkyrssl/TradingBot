"""One-hour paper execution check using public Binance Futures market data."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal as D
import time
import webbrowser

import httpx
from app.market import market

SYMBOLS = ('BTCUSDT', 'ETHUSDT', 'XRPUSDT')
FEE = D('.0005')
SLIPPAGE = D('.0002')


def prices(client, symbol, minutes, now_ms):
    step = minutes * 60000
    boundary = now_ms // step * step
    rows = market.get(client, 'klines', symbol=symbol, interval=f'{minutes}m',
                      endTime=boundary-1, limit=2)
    if len(rows)!=2 or [row[6] for row in rows]!=[boundary-step-1,boundary-1]:
        raise ValueError('Нет двух последних закрытых свечей')
    previous, last = [D(row[4]) for row in rows]
    book = market.get(client, 'ticker/bookTicker', symbol=symbol)
    bid, ask = D(book['bidPrice']), D(book['askPrice'])
    timestamp = int(time.time()*1000)
    if (book['symbol']!=symbol or not -2000<=timestamp-int(book['time'])<=15000
            or not all(x.is_finite() and x>0 for x in (previous,last,bid,ask)) or bid>ask):
        raise ValueError('Некорректная или устаревшая котировка')
    return previous,last,bid,ask


def fill(side, bid, ask):
    return ask*(1+SLIPPAGE) if side==1 else bid*(1-SLIPPAGE)


def run(client, symbol, minutes, clock=time.monotonic, wait=time.sleep, quote=prices, notify=None):
    duration = minutes*60
    start = clock()
    balance = D(50)
    position = None
    trades = 0
    for i in range(60//minutes+1):
        wait(max(0,start+i*duration-clock()))
        if clock()-start-i*duration>30:
            raise ValueError('Пропущен интервал')
        previous,last,bid,ask = quote(client,symbol,minutes,int(time.time()*1000))
        stamp = datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')
        event = dict(time=stamp, previous=str(previous), close=str(last), bid=str(bid), ask=str(ask))
        if position:
            side, entry, quantity = position
            exit_price = fill(-side,bid,ask)
            net = quantity*(side*(exit_price-entry)-FEE*(entry+exit_price))
            event.update(exit=str(exit_price), net=str(net), fee=str(quantity*(entry+exit_price)*FEE))
            balance += net
            trades += 1
            print(f'{stamp} Выход {exit_price:.6f} | результат {net:+.4f} USDT',flush=True)
            position = None
        event.update(balance=str(balance), trades=trades)
        if i == 60//minutes or clock()>=start+3600 or balance<=0:
            if notify:
                notify(dict(event,side='END'))
            break
        if last!=previous:
            side = 1 if last>previous else -1
            entry = fill(side,bid,ask)
            quantity = min(D(25),balance)/entry
            position = side,entry,quantity
            event.update(side='LONG' if side==1 else 'SHORT', entry=str(entry), qty=str(quantity))
            print(f'{stamp} {"LONG" if side==1 else "SHORT"} {entry:.6f}',flush=True)
        else:
            event['side']='HOLD'
            print(f'{stamp} HOLD',flush=True)
        if notify:
            notify(event)
    return balance,trades


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--symbol', choices=SYMBOLS, default='BTCUSDT')
    parser.add_argument('--minutes',type=int,choices=(5,15),default=15)
    parser.add_argument('--chart',action='store_true')
    args = parser.parse_args()
    if args.chart:
        webbrowser.open(f'https://www.tradingview.com/chart/?symbol=BINANCE%3A{args.symbol}.P&interval={args.minutes}')
    try:
        with httpx.Client(base_url='https://fapi.binance.com/fapi/v1/',timeout=12) as client:
            balance,trades = run(client,args.symbol,args.minutes)
    except (httpx.HTTPError, ValueError, KeyError, ArithmeticError) as exc:
        parser.exit(1,f'Тест прерван. Часовой итог недоступен ({type(exc).__name__}).\n')
    print(f'Закрыто: {trades} | Баланс: {balance:.4f} | Итог: {balance-50:+.4f} USDT')


if __name__=='__main__':
    main()
