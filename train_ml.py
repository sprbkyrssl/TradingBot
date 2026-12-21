"""Run from the project root. No live market data or model promotion."""
import os
for var in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[var]='1'
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from statistics import NormalDist
import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression,Ridge
from sklearn.ensemble import RandomForestClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler
from app.models import STEP,HORIZONS

SYMS=['BTCUSDT','ETHUSDT','SOLUSDT']
ROOT=Path(__file__).resolve().parent
FOLDS=[(2700,3420,4140),(3420,4140,4860),(4140,4860,6576)]


def load():
    frames=[]
    for s in SYMS:
        file='BTCUSDT.sqlite' if s=='BTCUSDT' else 'ml.sqlite'
        with closing(sqlite3.connect((ROOT/'samples'/file).as_uri()+'?mode=ro',uri=True)) as db:
            frame=pd.read_sql_query("SELECT start_ms,high,low,close,volume FROM candles WHERE symbol=? AND interval='4h' ORDER BY start_ms",db,params=(s,))
        if len(frame)!=6576 or not np.all(np.diff(frame.start_ms)==STEP) or (
                frames and not frames[0].start_ms.equals(frame.start_ms)):
            raise ValueError('Unaligned training sample')
        frames.append(frame)
    return frames


def features(f):
    x=np.log(f.close)
    r=x.diff()
    m=x.rolling(42)
    pos=r.clip(lower=0).ewm(alpha=1/14,adjust=False).mean()
    neg=(-r.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    z=pd.DataFrame({f'return_{n}':x.diff(n) for n in (1,6,42,180)})
    z['rsi_log']=pos/(pos+neg+1e-12)
    z['ema_gap']=x.ewm(span=20,adjust=False).mean()-x.ewm(span=50,adjust=False).mean()
    z['zscore']=(x-m.mean())/(m.std()+1e-12)
    z['range']=(f.high-f.low)/f.close
    z['volume']=np.log1p(f.volume)-np.log1p(f.volume.rolling(42).median())
    z['vol42']=r.rolling(42).std()
    z['vol180']=r.rolling(180).std()
    if not np.isfinite(z.iloc[719:]).all().all():
        raise ValueError('Invalid features')
    return z


def splits(k,fold):
    a,b,c=fold
    # Last label of each period must close before the next period.
    return np.arange(719,a-k),np.arange(a,b-k),np.arange(b,c-k,k)


def models():
    from xgboost import XGBClassifier
    from lightgbm import LGBMClassifier
    from catboost import CatBoostClassifier
    return dict(logistic=LogisticRegression(C=.1,max_iter=500),
        forest=RandomForestClassifier(n_estimators=48,max_depth=5,min_samples_leaf=40,random_state=7,n_jobs=1),
        xgboost=XGBClassifier(n_estimators=45,max_depth=3,learning_rate=.05,random_state=7,n_jobs=1),
        lightgbm=LGBMClassifier(n_estimators=45,num_leaves=8,learning_rate=.05,random_state=7,n_jobs=1,verbosity=-1),
        catboost=CatBoostClassifier(iterations=45,depth=3,learning_rate=.05,random_seed=7,verbose=False,allow_writing_files=False,thread_count=1),
        mlp=MLPClassifier(hidden_layer_sizes=(12,),alpha=.1,max_iter=150,random_state=7),
        ridge=Ridge(alpha=100))


def scores(y,p):
    groups=np.minimum((p*10).astype(int),9)
    bins=[]
    for g in np.unique(groups):
        mask=groups==g
        bins.append(dict(n=int(mask.sum()),p=float(p[mask].mean()),observed=float(y[mask].mean())))
    return dict(brier=float(np.mean((y-p)**2)),accuracy=float(np.mean((p>.5)==y)),
        ece=sum(b['n']*abs(b['observed']-b['p']) for b in bins)/len(y),bins=bins)


def arima(x,i,k):
    r=np.diff(np.log(x[i-719:i+1]))
    phi=np.clip(r[:-1]@r[1:]/max(r[:-1]@r[:-1],1e-14),-.99,.99)
    mu=r[-1]*phi*(1-phi**k)/(1-phi)
    return NormalDist().cdf(mu/max(r.std()*np.sqrt(k),1e-12))


def raw(model,x):
    if isinstance(model,Ridge):
        return model.predict(x)
    return model.predict_proba(x)[:,1]


def fold_eval(frames,fs,h,fold,dest=None):
    k=h//4
    train,cal,test=splits(k,fold)
    def data(rows):
        x=pd.concat([f.iloc[rows] for f in fs],ignore_index=True)
        y=np.concatenate([f.close.values[rows+k]/f.close.values[rows]-1 for f in frames])
        return x,y
    xt,yt=data(train)
    xc,yc=data(cal)
    xv,yv=data(test)
    scaler=StandardScaler().set_output(transform='pandas').fit(xt)
    xt,xc,xv=[scaler.transform(t) for t in (xt,xc,xv)]
    y=yv>0
    def report(p):
        s=scores(y,p)
        s['by_asset']={sym:scores(a,b)['brier'] for sym,a,b in zip(SYMS,np.split(y,3),np.split(p,3))}
        return s
    baseline=np.array([arima(f.close.values,i,k) for f in frames for i in test])
    results={'flat':report(np.full(len(y),.5)),'arima':report(baseline)}
    for name,model in models().items():
        model.fit(xt,yt if name=='ridge' else yt>0)
        rc=raw(model,xc)
        center,scale=float(rc.mean()),max(float(rc.std()),1e-9)
        platt=LogisticRegression(C=.1).fit(((rc-center)/scale)[:,None],yc>0)
        def predict(x):
            return platt.predict_proba(((raw(model,x)-center)/scale)[:,None])[:,1]
        results[name]=report(predict(xv))
        if name=='ridge':
            results[name]['return_mae']=float(np.mean(abs(raw(model,xv)-yv)))
            results['flat']['return_mae']=float(np.mean(abs(yv)))
        if dest:
            # Permute validation features within each asset, never refit.
            base=np.mean((predict(xc)-(yc>0))**2)
            imp={}
            for col in xc.columns:
                altered=xc.copy()
                altered[col]=np.concatenate([np.roll(g,len(g)//2) for g in np.split(xc[col].values,3)])
                imp[col]=float(np.mean((predict(altered)-(yc>0))**2)-base)
            results[name]['calibration_importance']=imp
            joblib.dump((scaler,model,center,scale,platt),dest/f'{h}-{name}.joblib',compress=3)
    return dict(origins_per_asset=len(test),first_ms=int(frames[0].start_ms.iloc[test[0]])+STEP,
                last_label_ms=int(frames[0].start_ms.iloc[test[-1]+k])+STEP,models=results)


def main():
    frames=load()
    fs=[features(f) for f in frames]
    digest=hashlib.sha256(Path(__file__).read_bytes()+(ROOT/'requirements-ml.txt').read_bytes())
    for f in frames:
        digest.update(f.to_numpy().tobytes())
    version='ml-0.7-'+digest.hexdigest()[:12]
    dest=ROOT/'data'/'models'/version
    dest.mkdir(parents=True,exist_ok=True)
    output=dict(version=version,symbols=SYMS,features=list(fs[0].columns),hours={})
    for h in HORIZONS:
        dev=[fold_eval(frames,fs,h,f) for f in FOLDS[:2]]
        def loss(name):
            return np.mean([f['models'][name]['brier'] for f in dev])
        candidate=min(models(),key=loss)
        final=fold_eval(frames,fs,h,FOLDS[-1],dest)
        output['hours'][h]=dict(validation=dev,candidate=candidate,final=final)
        print(h,candidate,loss(candidate),final['models'][candidate]['brier'],flush=True)
    (dest/'report.json').write_text(json.dumps(output,indent=2,allow_nan=False))


if __name__=='__main__':
    main()
