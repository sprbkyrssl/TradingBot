"""Symmetric technical signals on closed four-hour candles, observation only."""
from .technical import smooth, rsi, wilder

METHODS = ('trend', 'reversal', 'range_rsi', 'combined')


def classify(gap, histogram, oscillator, atr):
    if atr <= 0:
        return 'range', dict.fromkeys(METHODS,'HOLD')
    regime = 'up' if gap > atr/2 else 'down' if gap < -atr/2 else 'range'
    trend = reversal = 'HOLD'
    if regime == 'up' and histogram > 0 and 50 < oscillator < 70:
        trend = 'LONG'
    elif regime == 'down' and histogram < 0 and 30 < oscillator < 50:
        trend = 'SHORT'
    if regime == 'range':
        if oscillator < 40 and histogram > 0:
            reversal = 'LONG'
        elif oscillator > 60 and histogram < 0:
            reversal = 'SHORT'
    range_rsi = 'HOLD'
    if regime == 'range':
        if oscillator < 40:
            range_rsi = 'LONG'
        elif oscillator > 60:
            range_rsi = 'SHORT'
    return regime, dict(trend=trend, reversal=reversal, range_rsi=range_rsi,
                        combined=range_rsi if regime=='range' else trend)


def series(frame):
    close = frame.close.tolist()
    high = frame.high.tolist()
    low = frame.low.tolist()
    if len(close)<50:
        raise ValueError('Need 50 closed candles')
    def difference(fast, slow):
        a, b = smooth(close, fast), smooth(close, slow)
        return [x-y for x,y in zip(a[slow-fast:], b)]
    macd = difference(12,26)
    histogram = [x-y for x,y in zip(macd[8:],smooth(macd,9))]
    atr = wilder([max(h,p)-min(l,p) for h,l,p in zip(high[1:],low[1:],close)])
    rows = [None]*49
    for gap,hist,osc,vol in zip(difference(20,50),histogram[16:],rsi(close)[35:],atr[35:]):
        regime, signals = classify(gap,hist,osc,vol)
        rows.append(dict(regime=regime, signals=signals, rsi=osc, atr=vol,
                         macd_hist=hist, ema_gap=gap))
    return rows
