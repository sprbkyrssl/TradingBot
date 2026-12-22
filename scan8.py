"""Research snapshot for scanner-selected pairs, not an order or forecast log."""
import json
import re
import time
import tempfile
from pathlib import Path
from evaluate8 import DEV,START,STEP,ROOT,frame,enriched,evaluate,HORIZONS
from app.scanner import latest,path
from collect8 import collect


def current(symbols,end,directory,horizons=HORIZONS,technical=False):
    start=end-3000*STEP
    if start<START:
        raise ValueError('Requested before training snapshot')
    frames={s:frame(s,*json.loads((ROOT/'raw71'/(s+'.json')).read_text())) for s in DEV}
    # Internal keys distinguish new observations from fixed development histories.
    missing={}
    targets=[]
    funding24={}
    for s in symbols:
        try:
            bars,rates=json.loads((directory/(s+'.json')).read_text())
            frames['current:'+s]=frame(s,bars,rates,start)
            if technical:
                funding24[s]=rates
            targets.append('current:'+s)
        except (ValueError,KeyError,IndexError,FileNotFoundError):
            missing[s]='incomplete_history'
    result=dict(trading=False,as_of_ms=end,missing=missing,hours={})
    if technical:
        from app.strategy22 import series
        from app.strategy23 import select
        from app.strategy24 import study
        from app.strategy30 import Learner
        result['technical22'] = {}
        for key in targets:
            symbol = key.split(':')[1]
            rows = series(frames[key])
            row = rows[-1]
            row['plan23'] = select(row,float(frames[key].close.iloc[-1]))
            try:
                learner = Learner()
                row['study24'] = study(frames[key],rows,funding24[symbol],start,learner=learner)
                row['study30'] = learner.report(row)
            except (ValueError,KeyError,TypeError):
                row['study24'] = {'error':'incomplete_data'}
            result['technical22'][symbol] = row
    if targets:
        fs={s:enriched(f) for s,f in frames.items()}
        for h in horizons:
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


def additional(scan, symbols):
    selected = set(symbols)
    extra = []
    for item in scan.get('excluded', []):
        symbol = item.get('symbol', '')
        if (item.get('reason') == 'below_cutoff' and symbol not in selected
                and re.fullmatch(r'[A-Z0-9]{1,24}USDT', symbol)):
            selected.add(symbol)
            extra.append(symbol)
            if len(selected) >= 9 or len(extra) == 3:
                break
    return extra if len(symbols)<9 else []


def research(scan, symbols, end, directory):
    extra = additional(scan, symbols)
    if extra:
        collect(directory, extra, end)
    report = current(symbols+extra, end, directory, horizons=(4,8,12,24),technical=True)
    report['extra'] = extra
    return {k:report[k] for k in ('hours','missing','extra','technical22')}


def publish(result):
    target=path().with_name('ensemble_current.json')
    temp=target.with_suffix('.tmp')
    temp.write_text(json.dumps(result,allow_nan=False))
    temp.replace(target)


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
        # Release the original snapshot before optional market requests.
        publish(result)
        try:
            report = research(scan,symbols,end,Path(tmp))
            report['completed_ms'] = int(time.time()*1000)
            result['research21'] = report
            try:
                from app.journal30 import record
                from app.history import save
                with closing(connect()) as db:
                    for symbol in report['extra']:
                        if symbol not in report['technical22']:
                            continue
                        bars,_ = json.loads((Path(tmp)/(symbol+'.json')).read_text())
                        for i in (0,1500):
                            start = end-(3000-i)*STEP
                            save(db,symbol,'4h',start,start+1500*STEP,bars[i:i+1500])
                    report['journal30'] = record(db,report['technical22'],end,int(time.time()*1000))
            except Exception as exc:
                print('Forecast journal failed',type(exc).__name__,flush=True)
                report['journal30'] = {'error': True}
        except Exception as exc:
            print('Research scan failed',type(exc).__name__,flush=True)
            result['research21'] = {'error': True}
        publish(result)


if __name__=='__main__':
    main()
