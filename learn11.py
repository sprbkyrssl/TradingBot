"""Historical, offline replay of probability model versions, separated from the local journal."""
from app.learning import replay,HOURS
from collect8 import END
from pathlib import Path
import json,gzip
from collections import Counter

ROOT=Path(__file__).resolve().parent


def run():
    output=ROOT/'data'/'learning'
    output.mkdir(exist_ok=True,parents=True)
    report={'trading':False,'end':END,'hours':{}}
    for h in HOURS:
        rows=[]
        for group in ('ensemble','new10','new11'):
            for r in json.loads((ROOT/'data'/group/f'{h}.json').read_text()):
                rows.append(dict(r,ms=r['as_of_ms'],known_ms=r['as_of_ms']+h*3600000,
                                 role='test' if group=='new11' else 'train'))
        result,log=replay(rows,END,h)
        report['hours'][h]=result
        with gzip.open(output/f'{h}.json.gz','wt') as f:
            json.dump(log,f,allow_nan=False)
        print(h,result['active'],Counter(e['event'] for e in result['events']),result['diagnostics']['brier'])
    (ROOT/'app'/'learning.json').write_text(json.dumps(report,indent=2,allow_nan=False))


    html=(ROOT/"docs/learning.tpl").read_text().replace("LEARNING_JSON",json.dumps(report))
    (ROOT/"app/learning.html").write_text(html)

if __name__=='__main__':
    run()
