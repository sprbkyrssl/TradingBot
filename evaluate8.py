"""Offline ensemble training and evaluation. No cached future labels enter the pool."""
from experiment71 import (np,ROOT,json,DEV,frame,enriched,fit,predict,dataset,arima,
                          HORIZONS,STEP,START)
from app.ensemble import Pool
from app.calibration import Calibration
from collections import Counter
from pathlib import Path

NEW=['LINKUSDT','AVAXUSDT','DOTUSDT']
GROUPS=[(('logit',.01,False),[0,1,2,3,4,5,6,7,9,10,16,17,18]),
        (('logit',.01,False),[8,11,12,13,14,15]),
        (('forest',3,False),list(range(19)))]


def subset(data,cols):
    return data[0][:,cols],data[1],data[2]


def build(frames,fs,k):
    def part(a,b):
        return dataset(frames,fs,DEV,np.arange(a,b-k),k)
    train,cal=part(200,1200),part(1200,1500)
    return [(fit(cfg,subset(train,c),subset(cal,c)),c) for cfg,c in GROUPS]


def votes(models,frames,fs,s,ids,k):
    x=fs[s].values[ids]
    data=x,None,fs[s].vol_ratio.values[ids]>1.2
    p=[predict(m,subset(data,c)) for m,c in models]
    p.append([arima(frames[s].close.values,i,k) for i in ids])
    return np.column_stack(p)


def summary(rows):
    selected=[r for r in rows if r['decision']!='HOLD']
    return dict(n=len(rows),counts=dict(Counter(r['decision'] for r in rows)),
                brier=float(np.mean([(r['p_up']-r['actual'])**2 for r in rows])),
                equal_brier=float(np.mean([(np.mean(list(r['votes'].values()))-r['actual'])**2 for r in rows])),
                selective_accuracy=(float(np.mean([(r['decision']=='LONG')==bool(r['actual'])
                                                   for r in selected])) if selected else None))


def evaluate(frames,fs,h,targets=NEW,start=START):
    k=h//4
    pool=Pool()
    calibration=Calibration()
    models=build(frames,fs,k)
    records=[]
    for symbols,a,b in [(DEV,1500,2100),(targets,2100,3000)]:
        ids=np.arange(a,b-k,k)
        origin=START if a==1500 else start
        matrix={s:votes(models,frames,fs,s,ids,k) for s in symbols}
        for j,i in enumerate(ids):
            # Resolve every symbol at this origin as a batch before updating.
            batch=[]
            groups={'normal':[], 'volatile':[]}
            for s in symbols:
                regime='volatile' if fs[s].vol_ratio.iloc[i]>1.2 else 'normal'
                p=matrix[s][j]
                r=pool.decide(origin+(i+1)*STEP,regime,p)
                r['shadow18']=calibration.score(r)
                y=int(frames[s].close.iloc[i+k]>frames[s].close.iloc[i])
                groups[regime].append((p,y))
                batch.append(dict(**r,symbol=s,actual=y))
            calibration.settle(int(origin+(i+k+1)*STEP),batch)
            if a==2100:
                records.extend(batch)
            for regime,items in groups.items():
                if items:
                    pool.observe(int(origin+(i+k+1)*STEP),regime,*zip(*items))
    latest={}
    for s in targets:
        p=votes(models,frames,fs,s,np.array([2999]),k)[0]
        regime='volatile' if fs[s].vol_ratio.iloc[-1]>1.2 else 'normal'
        latest[s]=pool.decide(start+3000*STEP,regime,p)
        latest[s]['shadow18']=calibration.score(latest[s])
    return dict(**summary(records),latest=latest,
                by_asset={s:summary([r for r in records if r['symbol']==s]) for s in targets}),records


def run(targets=NEW,folder='raw8',output=ROOT/'data'/'ensemble'):
    frames={}
    for s in DEV+targets:
        file=ROOT/('raw71' if s in DEV else folder)/(s+'.json')
        frames[s]=frame(s,*json.loads(file.read_text()))
    fs={s:enriched(f) for s,f in frames.items()}
    output.mkdir(exist_ok=True,parents=True)
    report=dict(trading=False,as_of_ms=START+3000*STEP,hours={})
    for h in HORIZONS:
        result,records=evaluate(frames,fs,h,targets)
        report['hours'][str(h)]=result
        print(h,result['n'],result['counts'],result['brier'],result['equal_brier'])
        (output/f'{h}.json').write_text(json.dumps(records,allow_nan=False))
    (output/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False))


if __name__=='__main__':
    run()
