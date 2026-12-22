"""Paired comparison on two instruments omitted from comparison22."""
import json
import sys
from collections import Counter
from bisect import bisect_right
from pathlib import Path
from app.strategy22 import series
from app.strategy23 import select, resolve
from datetime import datetime, timezone
from time import time
from evaluate8 import ROOT, STEP, frame

FORWARD = int(datetime(2026,12,23,tzinfo=timezone.utc).timestamp()*1000)


def simulate(markets, start, adaptive):
    equity = 50.
    exits, decisions = Counter(), Counter()
    gross = costs = funding = 0.
    for i in range(start, 2997, 3):
        budget = min(25., equity/2)
        if budget <= 0:
            break
        for bars, rows, times, charges in markets:
            row = rows[i]
            side = row['signals']['combined']
            window = bars[i+1:i+4]
            entry = window[0][0]
            if adaptive:
                plan = select(row,bars[i][3])
                decisions[plan['reason']] += 1
                if plan['side'] == 'HOLD':
                    continue
                result = resolve(plan,window)
                if result is None:
                    decisions['Недопустимый гэп'] += 1
                    continue
                j,price,reason = result
                risk = plan['risk']
            else:
                if side == 'HOLD':
                    continue
                j,price,reason = 2,window[-1][3],'horizon'
                risk = 2*row['atr']
            exits[reason] += 1
            d = 1 if side == 'LONG' else -1
            qty = min(budget/entry,.5/risk)
            left = bisect_right(times,(i+1)*STEP)
            right = bisect_right(times,(i+j+2)*STEP-1)
            # Intrabar exit time unknown. Charge adverse funding only on that bar.
            flow = sum(d*x for t,x in zip(times[left:right],charges[left:right])
                       if reason=='horizon' or t<(i+j+1)*STEP or d*x>0)
            funding += qty*flow
            gross += qty*d*(price-entry)
            costs += qty*(entry+price)*.0007
            equity = 50+gross-costs-funding
    return dict(exits=exits, decisions=decisions, gross=gross, costs=costs,
                funding=funding, net=equity-50)


def run(folder=None):
    markets = []
    for symbol in ('ZECUSDT','HYPEUSDT'):
        bars,rates = json.loads(((folder or ROOT/'raw12')/(symbol+'.json')).read_text())
        origin = bars[0][0]
        if markets and origin != first:
            raise ValueError('Unaligned markets')
        first = origin
        df = frame(symbol,bars,rates,origin)
        markets.append((df[['open','high','low','close']].values.tolist(),series(df),
                        [r['fundingTime']-origin for r in rates],
                        [float(r['fundingRate'])*float(r['markPrice']) for r in rates]))
    start = 2100
    if folder:
        # Require all scored signals after the frozen archive.
        if origin%STEP or origin+3000*STEP > time()*1000:
            raise ValueError("Expected aligned closed bars")
        start = max(start,(FORWARD-origin)//STEP)
        if start>=2997:
            raise ValueError('Need at least four new closed bars')
    return dict(first_signal_ms=origin+(start+1)*STEP,end_ms=origin+3000*STEP,
                baseline=simulate(markets,start,False),adaptive=simulate(markets,start,True))


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]) if len(sys.argv)>1 else None),
                     ensure_ascii=False,indent=2,allow_nan=False))
