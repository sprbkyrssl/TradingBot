"""Research snapshot for scanner-selected pairs, not an order or forecast log."""
import json
import re
import time
import tempfile
from pathlib import Path
from evaluate8 import DEV,START,STEP,ROOT,frame,enriched,evaluate,HORIZONS
from app.scanner import latest,path
from collect8 import collect


def current(symbols,end,directory):
    start=end-3000*STEP
    if start<START:
        raise ValueError('Requested before training snapshot')
    frames={s:frame(s,*json.loads((ROOT/'raw71'/(s+'.json')).read_text())) for s in DEV}
    # Internal keys distinguish new observations from fixed development histories.
    missing={}
    targets=[]
    for s in symbols:
        try:
            frames['current:'+s]=frame(s,*json.loads((directory/(s+'.json')).read_text()),start)
            targets.append('current:'+s)
        except (ValueError,KeyError,IndexError,FileNotFoundError):
            missing[s]='incomplete_history'
    result=dict(trading=False,as_of_ms=end,missing=missing,hours={})
    if targets:
        fs={s:enriched(f) for s,f in frames.items()}
        for h in HORIZONS:
            report,_=evaluate(frames,fs,h,targets,start)
            result['hours'][str(h)]={s.split(':')[1]:r for s,r in report['latest'].items()}
    return result


def persist(db, result, directory, now):
    from app.history import save
    from app.learning import update
    end = result['as_of_ms']
    if not end <= now < end + STEP:
        raise ValueError('Stale scan')
    # Keep only validated symbols. Missing instruments stay pending until available.
    for symbol in result['hours'].get('4', {}):
        bars, _ = json.loads((directory / (symbol+'.json')).read_text())
        for i in (0, 1500):
            start = end - (3000-i)*STEP
            save(db, symbol, '4h', start, start+1500*STEP, bars[i:i+1500])
    result['generated_ms'] = now
    result['comparison18'] = update(db, now, result)


def main():
    scan=latest()
    if scan['stale']:
        raise RuntimeError('Refresh the scanner first')
    symbols=[r['symbol'] for r in scan['ranked']]
    if not symbols or not all(re.fullmatch(r'[\w-]{1,50}',s) for s in symbols):
        raise ValueError('Invalid shortlist')
    end=scan['as_of_ms']//STEP*STEP
    with tempfile.TemporaryDirectory() as tmp:
        collect(Path(tmp),symbols,end)
        result=current(symbols,end,Path(tmp))
        result['scan_ms']=scan['as_of_ms']
        from app.history import connect, closing
        with closing(connect()) as db:
            persist(db,result,Path(tmp),int(time.time()*1000))
    target=path().with_name('ensemble_current.json')
    temp=target.with_suffix('.tmp')
    temp.write_text(json.dumps(result,indent=2,allow_nan=False))
    temp.replace(target)


if __name__=='__main__':
    main()
