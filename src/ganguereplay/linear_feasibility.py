"""Rational witnesses for a bounded intersection of open and closed linear half-spaces."""
from fractions import Fraction

ZERO = Fraction(0)


class SearchBudget:
    def __init__(self, limit):
        if type(limit) is not int or limit < 1:
            raise ValueError('search_budget must be a positive integer')
        self.limit = limit
        self.used = 0

    def spend(self, count=1):
        self.used += count
        if self.used > self.limit:
            raise ValueError(f'retare search_budget {self.limit} exceeded; increase it to obtain a complete result')


def holds(row, point):
    coefficients, bound, strict = row
    value = sum((a*x for a,x in zip(coefficients, point, strict=True)), ZERO)
    return value < bound if strict else value <= bound


def _store(rows, coefficients, bound, strict):
    """Canonicalise a direction and keep only its most restrictive upper bound."""
    first = next((abs(Fraction(x)) for x in coefficients if x), None)
    if first is None:
        return bound > 0 or (bound == 0 and not strict)
    key = tuple(x/first for x in coefficients)
    value = (bound/first, not strict)
    if key not in rows or value < rows[key]:
        rows[key] = value
    return True


def witness(box, conditions, budget):
    """Project variables out exactly, then choose a rational point on the feasible fibres."""
    rows = {}
    for coefficients, bound, strict in conditions:
        if not _store(rows, coefficients, bound, strict):
            return None
    for index,(lo,hi) in enumerate(box):
        unit = [ZERO]*len(box)
        unit[index] = Fraction(1)
        _store(rows, unit, hi, False)
        unit[index] = Fraction(-1)
        _store(rows, unit, -lo, False)
    history = []
    for _ in box:
        lower, upper, reduced = [], [], {}
        for coefficients,(bound,closed) in rows.items():
            last = coefficients[-1]
            if last:
                row = (tuple(a/abs(last) for a in coefficients[:-1]), bound/abs(last), not closed)
                (upper if last > 0 else lower).append(row)
            elif not _store(reduced,coefficients[:-1],bound,not closed):
                return None
        history.append((lower,upper))
        budget.spend(len(lower)*len(upper))
        for a,b,strict1 in lower:
            for c,d,strict2 in upper:
                coefficients = tuple(i+j for i,j in zip(a,c,strict=True))
                if not _store(reduced,coefficients,b+d,strict1 or strict2):
                    return None
        rows = reduced
    point = []
    for lower,upper in reversed(history):
        lo = max(sum((a*x for a,x in zip(c,point,strict=True)),ZERO)-b for c,b,_ in lower)
        hi = min(b-sum((a*x for a,x in zip(c,point,strict=True)),ZERO) for c,b,_ in upper)
        point.append((lo+hi)/2)
    return tuple(point)
