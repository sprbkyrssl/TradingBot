"""Rebuild paired evaluation from archived OHLC and funding. No exchange calls."""
from collections import Counter
from statistics import fmean
import json

from evaluate8 import ROOT, DEV, NEW, HORIZONS, frame, enriched, evaluate
from collect10 import NEW10
from collect11 import NEW11


def metrics(rows):
    def report(candidate):
        pairs = [(r['shadow18'] if candidate else r, r['actual']) for r in rows]
        selected = [int((p['decision']=='LONG') == bool(y)) for p,y in pairs if p['decision']!='HOLD']
        return dict(brier=fmean((p['p_up']-y)**2 for p,y in pairs),
                    signals=len(selected), correct=sum(selected))
    return dict(n=len(rows), dates=len({r['as_of_ms'] for r in rows}),
                original=report(False), candidate=report(True),
                hold_reasons=dict(Counter(k for r in rows if r['decision']=='HOLD' for k in r['reasons'])))


def run():
    result = {}
    for folder, symbols in [('raw8',NEW),('raw10',NEW10),('raw11',NEW11)]:
        frames = {}
        for s in DEV + symbols:
            path = ROOT / ('raw71' if s in DEV else folder) / (s+'.json')
            frames[s] = frame(s,*json.loads(path.read_text()))
        fs = {s:enriched(f) for s,f in frames.items()}
        result[folder] = dict(symbols=symbols, hours={str(h):metrics(evaluate(frames,fs,h,symbols)[1])
                                                      for h in HORIZONS})
    return result


if __name__ == '__main__':
    (ROOT/'docs'/'comparison18.json').write_text(json.dumps(run(),indent=2,allow_nan=False)+'\n')
