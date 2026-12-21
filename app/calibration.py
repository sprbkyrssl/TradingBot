"""Forward-only comparison. Never changes the decision passed to Paper."""
from collections import defaultdict, deque
from statistics import fmean


class Calibration:
    def __init__(self):
        self.rows = defaultdict(lambda: deque(maxlen=120))

    def score(self, row):
        past = self.rows[row['regime']]
        if past and past[-1][0] > row['as_of_ms']:
            raise ValueError('Unresolved outcome in calibration history')
        p = row['p_up']
        if not 0 <= p <= 1:
            raise ValueError('Bad probability')
        # Least squares about 0.5 with a ridge prior toward the original estimate.
        factor = 1.
        if len(past) >= 20:
            factor = min(1., max(0., (.02 + sum(x[1] for x in past)) /
                                    (.02 + sum(x[2] for x in past))))
        adjusted = .5 + factor * (p - .5)
        return dict(p_up=adjusted, factor=factor, dates=len(past),
                    decision=row['decision'] if abs(adjusted-.5) >= .05-1e-12 else 'HOLD')

    def settle(self, due, rows):
        # Cross-sectional averaging gives one date one vote per regime.
        groups = defaultdict(list)
        for row in rows:
            if row['actual'] not in (0, 1) or due <= row['as_of_ms'] or not 0 <= row['p_up'] <= 1:
                raise ValueError('Invalid settlement')
            groups[row['regime']].append((row['p_up']-.5, row['actual']-.5))
        if any(self.rows[r] and self.rows[r][-1][0] >= due for r in groups):
            raise ValueError('Repeated settlement')
        for regime, pairs in groups.items():
            self.rows[regime].append((due, fmean(x*y for x,y in pairs), fmean(x*x for x,y in pairs)))


def paired(rows):
    eligible = [r for r in rows if 'shadow18' in r]
    done = [r for r in eligible if r['actual'] is not None]
    def error(candidate):
        if not done:
            return None
        return fmean(((r['shadow18'] if candidate else r)['p_up']-r['actual'])**2 for r in done)
    return dict(n=len(done), dates=len({r['as_of_ms'] for r in done}),
                pending=len(eligible)-len(done), baseline=error(False), candidate=error(True))
