"""Offline comparison. Each trade uses a constant virtual nominal of 1 USDT."""
import json
from collections import Counter
from app.strategy22 import series
from app.strategy24 import study, METHODS
from evaluate8 import ROOT, START, STEP, frame


def run():
    reports = []
    symbols = []
    for folder in ('raw8','raw10','raw11','raw12'):
        for path in sorted((ROOT/folder).glob('*.json')):
            bars,rates = json.loads(path.read_text())
            df = frame(path.stem,bars,rates)
            symbols.append(path.stem)
            reports.append(study(df,series(df),rates,START))

    def aggregate(items):
        losses = Counter()
        for item in items:
            losses.update(item['losses'])
        return dict(double_cost_net=sum(x["net"]-x["costs"] for x in items), losses=dict(losses),**{k:sum(x[k] for x in items)
                    for k in ('n','wins','gross','costs','funding','net')})
    return dict(symbols=symbols, start_ms=START+2100*STEP, period_ms=300*STEP,
                methods={m:dict(total=aggregate([r['total'][m] for r in reports]),
                                periods=[aggregate([r['periods'][i][m] for r in reports])
                                         for i in range(3)]) for m in (*METHODS,'selected')})


if __name__=='__main__':
    print(json.dumps(run(),indent=2,allow_nan=False))
