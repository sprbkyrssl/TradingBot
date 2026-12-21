"""Experimental, strictly pre-outcome mixture. Never routes signals or orders."""
from collections import defaultdict, deque
from statistics import fmean

MIN_DATES = 20
WINDOW = 60


class Trust:
    """Fit a bounded least-squares weight per promoted model, one vote per date."""
    def __init__(self):
        self.history = defaultdict(lambda: deque(maxlen=WINDOW))

    def settle(self, checks):
        version = checks[0]['active']
        if version == 'base':
            return
        # These are the estimates made at issuance, never re-fitted probabilities.
        pairs = [(r['active_p']-r['p_up'], r['actual']-r['p_up']) for r in checks]
        self.history[version].append((fmean(d*y for d,y in pairs), fmean(d*d for d,y in pairs)))

    def state(self, version):
        scores = self.history[version]
        weight = 0.
        if len(scores) >= MIN_DATES:
            weight = min(1.,max(0.,sum(n for n,_ in scores)/(.02+sum(d for _,d in scores))))
        return dict(version=version, dates=len(scores), weight=weight)

    def predict(self, row):
        state = self.state(row['active'])
        w = state['weight']
        return dict(**state, p=(1-w)*row['p_up'] + w*row['active_p'])


def breakdown(rows):
    done = [r for r in rows if r['actual'] is not None]
    def scores(part):
        def loss(key):
            return fmean((r[key]-r['actual'])**2 for r in part) if part else None
        return dict(n=len(part), base=loss('p_up'), learned=loss('active_p'),
                    adaptive=loss('adaptive_p'),
                    bias=fmean(r['adaptive_p']-r['actual'] for r in part) if part else None)
    by_symbol = defaultdict(list)
    for r in done:
        by_symbol[r['symbol']].append(r)
    # Rank probability errors, including HOLD. A large error is not a trade loss.
    worst = sorted(done,key=lambda r: (abs(r['adaptive_p']-r['actual']),r['ms']),reverse=True)[:10]
    return dict(**scores(done), pending=len(rows)-len(done),
                dates=len({r['ms'] for r in done}),
                adjusted=sum(r['adaptive_p']!=r['p_up'] for r in done),
                regimes={k:scores([r for r in done if r['regime']==k]) for k in ('normal','volatile')},
                symbols={s:scores(group) for s,group in sorted(by_symbol.items())},
                worst=[{k:r[k] for k in ('ms','symbol','decision','actual','adaptive_p','p_up')} for r in worst])


def record(db, h, log, inserted):
    """Preserve first estimates. Never backfill issued forecasts from an old journal."""
    for r in log:
        if (h,r['ms'],r['symbol']) in inserted:
            a=r['adaptive19']
            db.execute('INSERT OR IGNORE INTO issued19 VALUES(?,?,?,?,?,?,?)',
                       (h,r['ms'],r['symbol'],r['active_p'],a['p'],a['weight'],a['version']))
    saved={(t,s):(p,q,w,v) for t,s,p,q,w,v in db.execute(
        'SELECT anchor,symbol,learned,adaptive,weight,version FROM issued19 WHERE h=?',(h,))}
    rows=[]
    for r in log:
        key=(r['ms'],r['symbol'])
        if key in saved:
            p,q,w,v=saved[key]
            rows.append(dict(ms=r['ms'],symbol=r['symbol'],decision=r['decision'],actual=r['actual'],
                             p_up=r['p_up'],active_p=p,adaptive_p=q,regime=r['regime'],weight=w,version=v))
    return dict(**breakdown(rows), latest=[r for r in rows if r['ms']==rows[-1]['ms']])
