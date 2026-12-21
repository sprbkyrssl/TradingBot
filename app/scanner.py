"""Two-stage research shortlist, no trade direction or order placement."""
import json
import math
import os
import statistics as st
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException

from .market import closed_bars, market, snapshot, detail, index, fresh, positive, require

router = APIRouter()
BTC = 'BTCUSDT'
ERRORS = (ValueError, KeyError, TypeError, OverflowError, ArithmeticError)


def scale(x, low, high):
    return max(0., min(1., (x-low)/(high-low)))


def screen(info, tickers, marks, books, now, limit=6):
    base = snapshot(info, tickers, marks, now)
    quotes = index(books)
    valid = {x['symbol']:x for x in base['contracts']}
    pool, excluded = [], []
    for c in info['symbols']:
        if (c['status'],c['contractType'],c['quoteAsset']) != ('TRADING','PERPETUAL','USDT'):
            continue
        s = c['symbol']
        try:
            x = valid[s]
            q = quotes[s]
            stamp = fresh(q['time'],now)
            bid,ask = positive(q['bidPrice']),positive(q['askPrice'])
            require(ask>=bid)
            spread = 20000*(ask-bid)/(ask+bid)
            depth = min(bid*positive(q['bidQty']),ask*positive(q['askQty']))
            volume = positive(x['quote_volume_24h'])
            parts = dict(turnover=25*scale(math.log10(volume),5,10),
                         spread=15*(1-scale(spread,0,10)),
                         depth=10*scale(math.log10(positive(depth)),2,6),
                         funding=10*(1-scale(abs(x['last_funding_rate']),0,.001)))
            if spread>10:
                excluded.append(dict(symbol=s,reason='wide_spread',spread_bps=spread))
                continue
            pool.append(dict(**x,spread_bps=spread,depth_usdt=depth,book_ms=stamp,
                             points=parts,screen_points=sum(parts.values())))
        except ERRORS:
            excluded.append(dict(symbol=s,reason='invalid_ticker_or_mark' if s not in valid else 'invalid_book_or_volume'))
    pool.sort(key=lambda x:(-x['screen_points'],x['symbol']))
    selected = pool[:limit]
    if not any(x['symbol']==BTC for x in selected):
        selected.extend(x for x in pool[limit:] if x['symbol']==BTC)
    for x in pool[limit:]:
        if x['symbol']!=BTC:
            excluded.append(dict(symbol=x['symbol'],reason='below_cutoff',screen_points=x['screen_points']))
    return selected, excluded


def returns(bars):
    require(len(bars)>=43)
    closes = [b['close'] for b in bars[-43:]]
    return [math.log(b/a) for a,b in zip(closes,closes[1:])]


def enrich(x,d,reference):
    bars = d['candles_4h']
    r = returns(bars)
    require([b['start_ms'] for b in bars[-43:]]==[b['start_ms'] for b in reference[-43:]])
    correlation = st.correlation(r,returns(reference))
    volatility = st.pstdev(r)*100
    trend = 100*math.expm1(sum(r[-6:]))
    ratio = bars[-1]['volume']/positive(st.median(b['volume'] for b in bars[-43:-1]))
    oi = positive(d['open_interest']*x['mark'])
    parts = dict(x['points'],interest=15*scale(math.log10(oi),5,9),
                 volatility=10*scale(volatility,0,1)*(1-scale(volatility,2,6)),
                 activity=5*scale(ratio,0,2),trend=5*scale(abs(trend),0,5),
                 diversity=5*(1-min(1,abs(correlation))))
    return {**x,'points':parts,'score':round(sum(parts.values()),2),
            'oi_usdt_estimate':oi,'oi_ms':d['oi_ms'],'btc_corr':correlation,
            'volatility_4h_pct':volatility,'trend_24h_pct':trend,
            'volume_ratio':ratio,'closed_bars':len(bars),'last_close_ms':bars[-1]['end_ms']}


def scan(get):
    info = get('exchangeInfo')
    market.limit = min(1200,next(x['limit'] for x in info['rateLimits'] if x['rateLimitType']=='REQUEST_WEIGHT'
                                 and x['interval']=='MINUTE' and x['intervalNum']==1))
    ticks,marks,books = get('ticker/24hr'),get('premiumIndex'),get('ticker/bookTicker')
    now = get('time')['serverTime']
    require(abs(now-time.time()*1000)<60000)
    pool,excluded = screen(info,ticks,marks,books,now)
    ranked = []
    ref = get('klines',symbol=BTC,interval='4h',limit=99)
    reference = closed_bars(ref,now)
    returns(reference)
    for x in sorted(pool,key=lambda x:x['symbol']!=BTC):
        s = x['symbol']
        try:
            bars = ref if s==BTC else get('klines',symbol=s,interval='4h',limit=99)
            oi = get('openInterest',symbol=s)
            data = detail(s,oi,bars,now)
            ranked.append(enrich(x,data,reference))
        except ERRORS:
            excluded.append(dict(symbol=s,reason='invalid_history_or_interest'))
    ranked.sort(key=lambda x:(-x['score'],x['symbol']))
    require(ranked and abs(now-time.time()*1000)<120000)
    return dict(as_of_ms=now,universe=len(ranked)+len(excluded),ranked=ranked,excluded=excluded)


def path():
    return Path(os.getenv('BQA_DB','data/forecasts.sqlite')).with_name('scan.json')


@router.get('/scanner')
def latest():
    if not path().exists():
        raise HTTPException(404,'Run python -m app.scanner')
    report = json.loads(path().read_text())
    report['stale'] = not 0<=time.time()*1000-report['as_of_ms']<300000
    return report


def main():
    with httpx.Client(base_url='https://fapi.binance.com/fapi/v1/',timeout=25) as client:
        result = scan(lambda p,**kw:market.get(client,p,**kw))
    target = path()
    target.parent.mkdir(parents=True,exist_ok=True)
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(result,indent=2,allow_nan=False))
    tmp.replace(target)
    print(result['universe'],len(result['ranked']),len(result['excluded']))


if __name__=='__main__':
    main()
