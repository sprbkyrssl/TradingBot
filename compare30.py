"""Compare prequential predictions with v0.24 on identical intervals."""
import json
from app.strategy22 import series
from app.strategy24 import study
from app.strategy30 import Learner
from evaluate8 import ROOT, START, STEP, frame


def run():
    reports = {}
    for folder in ('raw8','raw10','raw11','raw12'):
        for path in sorted((ROOT/folder).glob('*.json')):
            bars,rates = json.loads(path.read_text())
            df = frame(path.stem,bars,rates)
            rows = series(df)
            learner = Learner()
            base = study(df,rows,rates,START,learner=learner)
            result = learner.report(rows[-1])
            for a,b in zip(result['periods'],base['periods']):
                a.update(selected=b['selected'],EMA=b['EMA'])
            reports[path.stem]=result['periods']

    def aggregate(blocks):
        count = sum(b['n'] for b in blocks)
        result = dict(n=count,brier=sum(b['n']*b['brier'] for b in blocks)/count)
        for method in ('EMA','selected','fixed','adaptive'):
            stats = {k:sum(b[method][k] for b in blocks)
                     for k in ('n','wins','net','costs','funding','gross')}
            stats['stress'] = stats['net']-stats['costs']
            result[method] = stats
        return result
    return dict(start_ms=START+2100*STEP,period_ms=300*STEP,
                total=aggregate([b for periods in reports.values() for b in periods]),
                periods=[aggregate(list(blocks)) for blocks in zip(*reports.values())],
                symbols={s:aggregate(periods) for s,periods in reports.items()})


if __name__=='__main__':
    print(json.dumps(run(),indent=2,allow_nan=False))
