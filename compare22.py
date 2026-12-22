"""Independent 12-hour scenarios, two slots, fixed costs and recorded funding."""
import json
from bisect import bisect_right
from app.strategy22 import METHODS, series
from evaluate8 import ROOT, NEW, START, STEP, frame
from collect10 import NEW10
from collect11 import NEW11


def simulate(markets, method, start, end):
    equity = peak = 50.
    drawdown = 0.
    trades = []
    for i in range(start,end-3,3):
        candidates = []
        for symbol,(bars,features,_,_) in markets.items():
            row = features[i]
            side = row['signals'][method]
            if side != 'HOLD':
                candidates.append((-abs(row['macd_hist'])/row['atr'],symbol,side))
        budget = min(25.,equity/2)
        if budget <= 0:
            break
        for _, symbol,side in sorted(candidates)[:2]:
            bars,features,stamps,charges = markets[symbol]
            direction = 1 if side=='LONG' else -1
            entry = float(bars.open.iloc[i+1])
            exit_price = float(bars.close.iloc[i+3])
            qty = min(budget/entry,.5/(2*features[i]['atr']))
            opened = START+(i+1)*STEP
            left = bisect_right(stamps,opened)
            right = bisect_right(stamps,opened+3*STEP-1)
            funding = direction*qty*sum(charges[left:right])
            gross = direction*qty*(exit_price-entry)
            fees = qty*(entry+exit_price)*.0005
            slip = qty*(entry+exit_price)*.0002
            net = gross-fees-slip-funding
            trades.append(dict(side=side, regime=features[i]['regime'],gross=gross,
                               fees=fees,slippage=slip,funding=funding,net=net))
            equity += net
        peak = max(peak,equity)
        drawdown = max(drawdown,peak-equity)
    def stats(rows):
        return dict(count=len(rows),wins=sum(t['net']>0 for t in rows),
                    **{k:sum(t[k] for t in rows) for k in ('gross','fees','slippage','funding','net')})
    return dict(**stats(trades),end_balance=equity,drawdown=drawdown,
                groups={k:stats([t for t in trades if k in (t['side'],t['regime'])])
                        for k in ('LONG','SHORT','up','down','range')})


def run():
    markets={}
    for folder,symbols in [('raw8',NEW),('raw10',NEW10),('raw11',NEW11)]:
        for symbol in symbols:
            bars,rates=json.loads((ROOT/folder/(symbol+'.json')).read_text())
            f=frame(symbol,bars,rates)
            recent=[r for r in rates if r['fundingTime']>=START+2100*STEP]
            markets[symbol]=(f,series(f),[r['fundingTime'] for r in recent],
                             [float(r['fundingRate'])*float(r['markPrice']) for r in recent])
    return {period:{m:simulate(markets,m,a,b) for m in METHODS}
            for period,a,b in [('first',2100,2550),('second',2550,3000)]}


if __name__=='__main__':
    (ROOT/'docs'/'comparison22.json').write_text(json.dumps(run(),indent=2,allow_nan=False)+'\n')
