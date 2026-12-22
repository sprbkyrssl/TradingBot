"""Observation only. Inputs through the signal candle, never the next open."""


def select(row, close):
    side = row['signals']['combined']
    if side == 'HOLD':
        return dict(side='HOLD', reason='Нет исходного сигнала')
    trend = row['regime'] != 'range'
    distance = row['atr'] * (2 if trend else 1.5)
    reward = distance * (2 if trend else 1.5)
    if not 0 < max(distance, reward) < close:
        return dict(side='HOLD', reason='Недопустимая дистанция')
    if reward < 3 * .0014 * close:
        return dict(side='HOLD', reason='Цель меньше тройных расходов на оборот')
    if abs(row['macd_hist']) < .05 * row['atr']:
        return dict(side='HOLD', reason='Слабый импульс MACD')
    return dict(side=side, reason='Прошёл фильтры', risk=distance, reward=reward)


def resolve(plan, bars):
    """Three (open, high, low, close) bars. Stop first on ambiguous touches."""
    entry = bars[0][0]
    d = 1 if plan['side'] == 'LONG' else -1
    stop = entry - d * plan['risk']
    target = entry + d * plan['reward']
    if min(stop,target) <= 0:
        return None
    for i,(opening,high,low,close) in enumerate(bars):
        if d*(opening-stop) <= 0:
            return i,opening,'gap_stop'
        if d*(opening-target) >= 0:
            return i,target,'target'
        worst,best = (low,high) if d == 1 else (high,low)
        if d*(worst-stop) <= 0:
            return i,stop,'stop'
        if d*(best-target) >= 0:
            return i,target,'target'
    return i,close,'horizon'
