"""Immutable first forecast per pair and boundary. Score only future full candles."""
from .strategy24 import STEP


def record(db, technical, boundary, now):
    if boundary%STEP or not boundary <= now < boundary+STEP:
        raise ValueError('Stale research snapshot')
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS forecasts30(
            symbol TEXT, anchor INTEGER, created INTEGER, p REAL, side TEXT,
            actual INTEGER, PRIMARY KEY(symbol,anchor)) WITHOUT ROWID""")
        for symbol,row in technical.items():
            if 'study30' not in row:
                continue
            plan = row['study30']['plan']
            db.execute("""INSERT OR IGNORE INTO forecasts30
                VALUES(?,?,?,?,?,NULL)""",(symbol,boundary,now,plan['p_up'],plan['side']))
        # Cached data may arrive later if a symbol leaves and re-enters the shortlist.
        db.execute("""UPDATE forecasts30 AS f SET actual=(
            SELECT CAST(b.close>a.open AS INTEGER)
            FROM candles a JOIN candles b ON b.symbol=a.symbol AND b.interval='4h'
                AND b.start_ms=a.start_ms+?
            WHERE a.symbol=f.symbol AND a.interval='4h' AND a.start_ms=f.anchor+?)
            WHERE actual IS NULL AND anchor<=?""",(2*STEP,STEP,boundary-4*STEP))
        n,done,brier,signals = db.execute("""SELECT count(*),count(actual),
            avg((p-actual)*(p-actual)),count(CASE WHEN side!='HOLD' THEN 1 END)
            FROM forecasts30""").fetchone()
    return dict(n=n,done=done,brier=brier,signals=signals)
