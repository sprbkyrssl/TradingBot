"""Reproduce Phase 8 decisions with closed historical bars. No network."""
import json
from pathlib import Path
from decimal import Decimal as D
from app.risk import Replay,replay

ROOT=Path(__file__).resolve().parent
STEP=14400000


def sample():
    signals={}
    for h in [4,24,168,720]:
        for r in json.loads((ROOT/'data'/'ensemble'/f'{h}.json').read_text()):
            if r['decision']!='HOLD':
                signals.setdefault(r['as_of_ms'],[]).append(
                    dict(symbol=r['symbol'],side=r['decision'],hours=h))
    start=min(signals)-43*STEP
    end=max(t+max(s['hours'] for s in group)*3600000 for t,group in signals.items())
    ticks={t:dict(ms=t,bars={},signals=signals.get(t,[])) for t in range(start,end,STEP)}
    for symbol in sorted({s['symbol'] for v in signals.values() for s in v}):
        bars,rates=json.loads((ROOT/'raw8'/(symbol+'.json')).read_text())
        funding={r['fundingTime']//STEP*STEP:r['fundingRate'] for r in rates}
        for b in bars:
            if b[0] in ticks:
                ticks[b[0]]['bars'][symbol]=dict(open=b[1],high=b[2],low=b[3],close=b[4],
                                                 funding=funding.get(b[0],'0'))
    return Replay(ticks=list(ticks.values()))


if __name__=='__main__':
    print(json.dumps(replay(sample()),default=str,indent=2))
