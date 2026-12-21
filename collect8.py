"""Fixed historical research snapshot. Public data only."""
import json,time
from pathlib import Path
import httpx
from app.market import market
DEV=['BTCUSDT','ETHUSDT','SOLUSDT','XRPUSDT','ADAUSDT','DOGEUSDT']
TEST=['LTCUSDT','BCHUSDT']
STEP=14400000
END=1797739200000
START=END-3000*STEP


def collect(root, symbols=None, end=END):
    start=end-3000*STEP
    root.mkdir(exist_ok=True)
    with httpx.Client(base_url='https://fapi.binance.com/fapi/v1/',timeout=35) as c:
        def fetch(path,**kw):
            time.sleep(3.1)
            return market.get(c,path,**kw)
        for s in (DEV+TEST if symbols is None else symbols):
            dest=root/(s+'.json')
            if dest.exists():
                continue
            bars=[]
            for t in [start,start+1500*STEP]:
                bars+=fetch('klines',symbol=s,interval='4h',startTime=t,endTime=t+1500*STEP-1,limit=1500)
            rates=[]
            t=start-48*3600000
            while t<end:
                page=fetch('fundingRate',symbol=s,startTime=t,endTime=end-1,limit=1000)
                rates+=page
                if len(page)<1000:
                    break
                if page[-1]['fundingTime']<t:
                    raise ValueError('Funding cursor')
                t=page[-1]['fundingTime']+1
            print(s,len(bars),len(rates),flush=True)
            dest.write_text(json.dumps([bars,rates]))


if __name__=='__main__':
    collect(Path('raw8'), ['LINKUSDT','AVAXUSDT','DOTUSDT'])
