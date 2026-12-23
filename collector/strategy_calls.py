import math
RANGE = 1.596 / math.sqrt(252)
EXP, CHEAP = 1.3, 0.9
PREMIUM = ('FLY', 'CON', 'STR', 'BUPS', 'BECS')   # target / stop as x premium; the others as x max loss


def waking(a5, a20, est, over):
    return bool(over >= 3 or (a5 and (a5 > est or a5 >= 1.25 * a20)))


def trend(close):
    if len(close) < 50:
        return 0
    c, m20, m50, mom = close[-1], sum(close[-20:]) / 20, sum(close[-50:]) / 50, 100 * (close[-1] / close[-21] - 1)
    return 1 if c > m20 > m50 and mom > 6 else -1 if c < m20 < m50 and mom < -6 else 0


def shape(code, s, em):
    return {'FLY': [(-1, 'C', s), (1, 'C', s + 1.5 * em), (-1, 'P', s), (1, 'P', s - 1.5 * em)],
            'CON': [(-1, 'C', s + .5 * em), (1, 'C', s + 1.5 * em), (-1, 'P', s - .5 * em), (1, 'P', s - 1.5 * em)],
            'STR': [(1, 'C', s), (1, 'P', s)],
            'BUPS': [(-1, 'P', s - .3 * em), (1, 'P', s - 1.3 * em)], 'BECS': [(-1, 'C', s + .3 * em), (1, 'C', s + 1.3 * em)],
            'BUCS': [(1, 'C', s), (-1, 'C', s + em)], 'BEPS': [(1, 'P', s), (-1, 'P', s - em)],
            'SYNL': [(1, 'C', s), (-1, 'P', s), (1, 'P', s - em)], 'SYNS': [(1, 'P', s), (-1, 'C', s), (1, 'C', s + em)]}[code]


def levels(code, legs, target, stop):
    """max loss, target, stop per share. target / stop are x premium for straddles, x max loss for the rest"""
    pay = lambda x: sum(q * (max(0, x - k if cp == 'C' else k - x) - p) for q, cp, k, p in legs)
    mx = -min(pay(x) for x in [0] + [l[2] for l in legs] + [10 * legs[0][2]])
    unit = abs(sum(q * p for q, _, _, p in legs)) if code in PREMIUM else mx
    return mx, target * unit, min(stop * unit, 0.95 * mx)
