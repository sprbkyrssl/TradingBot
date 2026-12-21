"""Cross-asset ML research, no trading."""
from train_ml import (np,pd,features,ROOT,HORIZONS,StandardScaler,LogisticRegression,
                      RandomForestClassifier,scores,arima,joblib,hashlib,json)
from collect71 import START,STEP,DEV,TEST
from pathlib import Path

FOLDS=((1200,1500,1800),(1500,1800,2100),(1800,2100,3000))
GRID=[(algo,x,split) for algo,values in [('logit',[.01,.1]),('forest',[3,6])]
      for x in values for split in [False,True]]


def frame(s,bars,rates,start=START):
    if len(bars)!=3000 or any(b[0]!=start+i*STEP or b[6]!=b[0]+STEP-1 for i,b in enumerate(bars)):
        raise ValueError('Candle gap')
    f=pd.DataFrame([[b[i] for i in [1,2,3,4,5,8,9]] for b in bars],
                   columns=['open','high','low','close','volume','trades','buy'],dtype=float)
    if (not np.isfinite(f).all().all() or (f.min(axis=1)<0).any() or (f.low<=0).any()
        or (f.low>f[['open','close']].min(axis=1)).any() or (f.high<f[['open','close']].max(axis=1)).any()
        or (f.buy>f.volume).any()):
        raise ValueError('Market data')
    stamps=np.array([r['fundingTime'] for r in rates])
    if not rates or any(r['symbol']!=s for r in rates) or (np.diff(stamps)<=0).any():
        raise ValueError('Rate ordering')
    # Only rates published before the current bar OPEN, not at its close.
    opens=start+np.arange(len(f))*STEP
    idx=np.searchsorted(stamps,opens,side='left')-1
    if (idx<0).any() or (opens-stamps[idx]>3*STEP).any():
        raise ValueError('Missing funding')
    f['funding']=np.array([float(r['fundingRate']) for r in rates])[idx]
    if not np.isfinite(f.funding).all():
        raise ValueError('Rate')
    return f


def enriched(f):
    x=features(f)
    x['funding']=f.funding
    x['funding_change']=f.funding.diff(6)
    x['imbalance']=2*f.buy/(f.volume+1e-12)-1
    x['flow24']=x.imbalance.rolling(6).mean()
    x['trade_intensity']=np.log1p(f.trades)-np.log1p(f.trades.rolling(42).mean())
    x['position20']=(f.close-f.low.rolling(20).min())/(f.high.rolling(20).max()-f.low.rolling(20).min()+1e-12)
    x['vol_ratio']=x.vol42/(x.vol180+1e-12)
    x['autocorr']=x.return_1.rolling(42).corr(x.return_1.shift()).fillna(0)
    if not np.isfinite(x.iloc[200:]).all().all():
        raise ValueError('Nonfinite features')
    return x


def split(fold,k):
    a,b,c=fold
    return np.arange(200,a-k),np.arange(a,b-k),np.arange(b,c-k,k)


def dataset(frames,fs,symbols,ids,k):
    x=np.vstack([fs[s].values[ids] for s in symbols])
    y=np.concatenate([frames[s].close.values[ids+k]>frames[s].close.values[ids] for s in symbols])
    regime=np.concatenate([fs[s].vol_ratio.values[ids]>1.2 for s in symbols])
    return x,y,regime


def raw(bundle,data):
    scaler,estimators=bundle
    x,_,regime=data
    x=scaler.transform(x)
    p=np.zeros(len(x))
    for i,est in enumerate(estimators):
        mask=regime==i if len(estimators)==2 else np.ones(len(x),bool)
        if mask.any():
            p[mask]=est.predict_proba(x[mask])[:,1]
    return p


def fit(cfg,train,cal):
    kind,par,separate=cfg
    x,y,regime=train
    scaler=StandardScaler().fit(x)
    x=scaler.transform(x)
    estimators=[]
    for i in range(2 if separate else 1):
        mask=regime==i if separate else np.ones(len(x),bool)
        est=(LogisticRegression(C=par,max_iter=500) if kind=='logit' else
             RandomForestClassifier(max_depth=par,n_estimators=36,min_samples_leaf=30,n_jobs=1,random_state=71))
        estimators.append(est.fit(x[mask],y[mask]))
    base=(scaler,estimators)
    p=raw(base,cal)
    layer=LogisticRegression(C=1).fit(p[:,None],cal[1])
    return base,layer


def predict(bundle,data):
    base,layer=bundle
    return layer.predict_proba(raw(base,data)[:,None])[:,1]


def summary(y,p):
    mask=np.abs(p-.5)>=.05-1e-12
    return dict(n=len(y),brier=float(np.mean((p-y)**2)),coverage=float(mask.mean()),
                retained=int(mask.sum()),selective=scores(y[mask],p[mask]) if mask.any() else None)


def run():
    root=ROOT/'raw71'
    digest=hashlib.sha256()
    for f in ['experiment71.py','collect71.py','train_ml.py','requirements-ml.txt']:
        digest.update((ROOT/f).read_bytes())
    for s in DEV+TEST:
        digest.update((root/(s+'.json')).read_bytes())
    version='ml-0.7.1-'+digest.hexdigest()[:12]
    dest=ROOT/'data'/'models'/version
    dest.mkdir(parents=True,exist_ok=True)
    frames={}
    fs={}
    def load(symbols):
        for s in symbols:
            frames[s]=frame(s,*json.loads((root/(s+'.json')).read_text()))
            fs[s]=enriched(frames[s])
    load(DEV)
    out=dict(version=version,development=DEV,holdout=TEST,features=list(fs[DEV[0]]),hours={})
    winners={}
    for h in HORIZONS:
        k=h//4
        val={str(cfg):[] for cfg in GRID}
        for fold in FOLDS[:2]:
            tr,ca,va=[dataset(frames,fs,DEV,ids,k) for ids in split(fold,k)]
            for cfg in GRID:
                val[str(cfg)].append(summary(va[1],predict(fit(cfg,tr,ca),va))['brier'])
        winners[h]=min(GRID,key=lambda cfg:np.mean(val[str(cfg)]))
        out['hours'][h]=dict(validation=val,chosen=winners[h])
        print('locked',h,winners[h],flush=True)
    load(TEST)
    for h in HORIZONS:
        k=h//4
        a,b,c=split(FOLDS[-1],k)
        tr,ca=[dataset(frames,fs,DEV,ids,k) for ids in (a,b)]
        test=dataset(frames,fs,TEST,c,k)
        model=fit(winners[h],tr,ca)
        joblib.dump(model,dest/f'{h}.joblib',compress=3)
        p=predict(model,test)
        y=test[1]
        original_count=len(features(frames[DEV[0]]).columns)
        def basic(data):
            return data[0][:,:original_count],data[1],data[2]
        control=predict(fit(winners[h],basic(tr),basic(ca)),basic(test))
        ref=np.array([arima(frames[s].close.values,i,k) for s in TEST for i in c])
        result=summary(y,p)
        result.update(arima=float(np.mean((ref-y)**2)),flat=.25,control=float(np.mean((control-y)**2)),
                      by_asset={s:summary(u,v) for s,u,v in zip(TEST,np.split(y,2),np.split(p,2))})
        out['hours'][h]['final']=result
        print(h,result['brier'],result['retained'],len(y),flush=True)
    (dest/'report.json').write_text(json.dumps(out,indent=2,allow_nan=False))


if __name__=='__main__':
    run()
