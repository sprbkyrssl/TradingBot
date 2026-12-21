"""Recreate the time-ordered experiment directly from the nine archived markets."""
import json
from collections import Counter
from app.adaptive import breakdown
from app.learning import replay
from compare18 import ROOT, DEV, NEW, NEW10, NEW11, HORIZONS, frame, enriched, evaluate


def run():
    batches={h:[] for h in HORIZONS}
    for folder, symbols in [('raw8',NEW),('raw10',NEW10),('raw11',NEW11)]:
        frames={}
        for s in DEV+symbols:
            path=ROOT/('raw71' if s in DEV else folder)/(s+'.json')
            frames[s]=frame(s,*json.loads(path.read_text()))
        fs={s:enriched(f) for s,f in frames.items()}
        for h in HORIZONS:
            for row in evaluate(frames,fs,h,symbols)[1]:
                t=row['as_of_ms']
                batches[h].append(dict(row,ms=t,known_ms=t+h*3600000,
                                       role='test' if folder=='raw11' else 'train'))
    report={}
    for h,rows in batches.items():
        state,log=replay(rows,max(r['known_ms'] for r in rows),h)
        test=[dict(r,adaptive_p=r['adaptive19']['p']) for r in log if r['role']=='test']
        report[h]=dict(events=Counter(r['event'] for r in state['events']),**breakdown(test))
    return report


if __name__=='__main__':
    (ROOT/'docs'/'comparison19.json').write_text(json.dumps(run(),indent=2,allow_nan=False)+'\n')
