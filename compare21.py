"""Fixed groups, forward evaluation on archived four-hour bars."""
import json
from statistics import fmean
from compare18 import ROOT, DEV, NEW, NEW10, NEW11, frame, enriched, evaluate
from evaluate8 import STEP, START

def run():
    frames = {}
    for folder, symbols in [('raw71',DEV), ('raw8',NEW), ('raw10',NEW10), ('raw11',NEW11)]:
        for symbol in symbols:
            bars, rates = json.loads((ROOT/folder/(symbol+'.json')).read_text())
            frames[symbol] = frame(symbol,bars,rates)
    features = {s:enriched(f) for s,f in frames.items()}
    result = {}
    for targets in (NEW+NEW10, NEW+NEW10+NEW11):
        group = dict(symbols=targets, hours={})
        for hours in (4,8,12,24):
            _, rows = evaluate(frames,features,hours,targets)
            directions = {side:0 for side in ('LONG','SHORT','HOLD')}
            correct = flat = 0
            for row in rows:
                side = row['decision']
                directions[side] += 1
                if side == 'HOLD':
                    continue
                i = (row['as_of_ms']-START)//STEP-1
                close = frames[row['symbol']].close
                change = close.iloc[i+hours//4] - close.iloc[i]
                flat += int(change == 0)
                correct += int(change > 0 if side=='LONG' else change < 0)
            group['hours'][hours] = dict(n=len(rows), dates=len({r['as_of_ms'] for r in rows}),
                brier=fmean((r['p_up']-r['actual'])**2 for r in rows),
                signals=len(rows)-directions['HOLD'],correct=correct,flat=flat,directions=directions)
        result[len(targets)] = group
    return result

if __name__ == '__main__':
    (ROOT/'docs'/'comparison21.json').write_text(json.dumps(run(),indent=2,allow_nan=False)+'\n')
