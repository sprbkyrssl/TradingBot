import sqlite3
from pathlib import Path
from contextlib import closing
from app.history import window

path = Path(__file__).resolve().parent / "samples" / "BTCUSDT.sqlite"
with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
    for iv,count,end in db.execute("SELECT interval,count(*),max(end_ms) FROM candles GROUP BY interval"):
        print(iv,count,window(db,"BTCUSDT",iv,end+1,1)[0])
