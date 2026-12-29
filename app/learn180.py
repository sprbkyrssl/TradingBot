"""Offline, time-split probability model. JSON coefficients only."""
import math,json,time
from pathlib import Path
from statistics import mean
from contextlib import closing
from .history import connect
from .observe180 import schema

def prob(w,x):
    if len(x)!=11 or len(w)!=12 or not all(math.isfinite(z) for z in [*w,*x]):raise ValueError("bad vector")
    return 1/(1+math.exp(-max(-30,min(30,w[0]+sum(a*b for a,b in zip(w[1:],x))))))

def fit(rows,boost=False):
    if len(rows)<500 or rows[-1][0]-rows[0][0]<86400000:return dict(status="collecting",n=len(rows))
    cut=rows[int(len(rows)*.75)][0]
    train=[r for r in rows if r[0]+62000<cut]
    test=[r for r in rows if r[0]>=cut]
    if len(train)<300 or len(test)<100 or min(sum((v>0)==k for _,_,v in train) for k in [False,True])<25:
        return dict(status="insufficient_classes",n=len(rows))
    w=[0.]*12
    for _ in range(6):
        for _,x,v in train:
            err=(v>0)-prob(w,x)
            for i,z in enumerate([1,*x]):w[i]=.99999*w[i]+.012*err*z
    p=mean(int(v>0) for _,_,v in train)
    base=mean((p-(v>0))**2 for _,_,v in test)
    def score(ps):
        chosen=[v for (_,_,v),q in zip(test,ps) if q>=.55]
        return dict(brier=mean(float(q-(v>0))**2 for (_,_,v),q in zip(test,ps)),
                    selected=len(chosen),net=mean(chosen) if chosen else None)
    metrics=score([prob(w,x) for _,x,_ in test])
    ok=metrics["brier"]<base and metrics["selected"]>=30 and metrics["net"]>0
    report=dict(status="eligible" if ok else "shadow",weights=w,cut=cut,train=len(train),test=len(test),
                last=rows[-1][0],baseline=base,**metrics)
    if boost:
        for module,name,args in [('catboost','CatBoostClassifier',dict(iterations=40,depth=4,verbose=False,thread_count=1,allow_writing_files=False)),('lightgbm','LGBMClassifier',dict(n_estimators=40,max_depth=4,n_jobs=1,verbosity=-1))]:
            try:
                model=getattr(__import__(module),name)(**args)
                model.fit([x for _,x,_ in train],[int(v>0) for _,_,v in train])
                report[module]=score(list(map(float,model.predict_proba([x for _,x,_ in test])[:,1])))
            except Exception as exc:report[module]=type(exc).__name__
    return report

def train(boost=False,automatic=False):
    result={}
    with closing(connect()) as db:
        schema(db)
        for side in (-1,1):
            rows=db.execute("SELECT stamp,features,net FROM research180 WHERE horizon=60 AND side=? ORDER BY stamp DESC LIMIT 30000",(side,))
            result[str(side)]=fit(list(reversed([(t,json.loads(x),v) for t,x,v in rows])),boost)
    if automatic and not any("weights" in model for model in result.values()):
        return result
    folder=Path("models/research180")
    folder.mkdir(parents=True,exist_ok=True)
    dest=folder/(str(time.time_ns())+".json")
    tmp=dest.with_suffix(".tmp")
    with tmp.open("x") as f:json.dump(result,f,allow_nan=False)
    tmp.replace(dest)
    if not automatic:print(dest,json.dumps(result,indent=2))
    return result

def latest():
    path=max(Path("models/research180").glob("*.json"),default=None)
    if not path:return {}
    try:return json.loads(path.read_text())
    except Exception:return {}

def veto(model,x,stamp):
    if not model or model.get("status")!="eligible" or not 0<=stamp-model["last"]<=7*86400000:return False
    return prob(model["weights"],x)<.55

if __name__=="__main__":
    import sys
    train("--boost" in sys.argv)
