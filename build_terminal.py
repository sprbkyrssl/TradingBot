from pathlib import Path
import sqlite3,json,shutil,tempfile
from scan8 import current
root=Path(__file__).resolve().parent
def read(f):
    return json.loads((root/f).read_text())
scan=read('samples/scan.json')
symbols=[r['symbol'] for r in scan['ranked']]
with tempfile.TemporaryDirectory() as tmp:
    for s in symbols:
        src='raw12' if s in ('ZECUSDT','HYPEUSDT') else 'raw71'
        shutil.copy(root/src/(s+'.json'),tmp)
    forecasts=current(symbols,1797739200000,Path(tmp))
print(forecasts['missing'])
db=sqlite3.connect((root/'samples/technical.sqlite').as_uri()+'?mode=ro',uri=True)
bars={s:{iv:db.execute('SELECT start_ms,open,high,low,close,volume FROM candles WHERE symbol=? AND interval=? ORDER BY start_ms DESC LIMIT 500',(s,iv)).fetchall()[::-1] for iv in ('1h','4h','1d')} for s in symbols}
db.close()
data=dict(scan=scan,bars=bars,tech={x['symbol']:x['frames'] for x in read('samples/technical.json')},pred=forecasts,
          back=read('app/backtest.json'),learning=read('app/learning.json'),runs={g:{k:read('data/backtest/'+g+'-'+k+'.json') for k in ('ensemble','equal','momentum','cash')} for g in ('prior','fresh')})
(root/'app/terminal.html').write_text((root/'docs/terminal.tpl').read_text().replace('BUNDLE_JSON',json.dumps(data,separators=(',',':')).replace('</','<\\/')))
