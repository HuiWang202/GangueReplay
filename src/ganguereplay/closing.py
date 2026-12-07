"""Independent closing classes for a fixed roster with incomplete outlets, labels or weights."""
from dataclasses import dataclass, replace
from fractions import Fraction
from math import inf

from .priority import OUTCOMES
from .review_audit import closing_mass_range


@dataclass(frozen=True)
class Piece:
    object_id: str
    outlet: str
    target: bool | None
    mass: tuple | None


def _upper_product(piece, limit, direction):
    """Supremum of signed surplus for this piece if in product, with endpoint attainment."""
    roles = (False, True) if piece.target is None else (piece.target,)
    best = []
    for target in roles:
        coefficient = direction * (int(target) - limit)
        if coefficient == 0:
            best.append((Fraction(0), True))
        elif piece.mass is None:
            # An unmeasured mass may be any finite strictly positive value.
            best.append((inf if coefficient > 0 else Fraction(0), False))
        else:
            endpoint = piece.mass[1] if coefficient > 0 else piece.mass[0]
            best.append((coefficient * endpoint, True))
    return max(best)


def _supremum(pieces, limit, direction):
    # Keep empty product separate: a zero surplus alone does not imply a physical fraction.
    empty_possible = True
    nonempty = None
    for piece in pieces:
        allow_reject = piece.outlet != 'product'
        candidates = [nonempty] if allow_reject and nonempty is not None else []
        if piece.outlet != 'reject':
            item = _upper_product(piece, limit, direction)
            if empty_possible:
                candidates.append(item)
            if nonempty is not None:
                value = inf if nonempty[0] == inf or item[0] == inf else nonempty[0] + item[0]
                candidates.append((value, nonempty[1] and item[1]))
        nonempty = max(candidates, default=None)
        empty_possible = empty_possible and allow_reject
    return empty_possible, nonempty


def possible_classes(pieces, limit):
    empty, upper = _supremum(pieces, limit, 1)
    _, minus_lower = _supremum(pieces, limit, -1)
    outcomes = []
    if upper is not None:
        if upper[0] > 0:
            outcomes.append(OUTCOMES[0])
        if minus_lower[0] > 0 or (minus_lower[0] == 0 and minus_lower[1]):
            outcomes.append(OUTCOMES[1])
    if empty:
        outcomes.append(OUTCOMES[2])
    return outcomes, minus_lower, upper


def _single_observation(pieces, limit, field, answers):
    """Offer an item question only if either recorded answer settles the closing class."""
    candidates = [i for i,p in enumerate(pieces)
                  if (not p.outlet if field == 'outlet' else p.outlet != 'reject' and p.target is None)]
    if len(candidates) != 1:
        return None
    i, = candidates
    result = {}
    for name,value in answers:
        revised = list(pieces)
        revised[i] = replace(pieces[i], **{field:value})
        classes, _, _ = possible_classes(revised, limit)
        if len(classes) != 1:
            return None
        result[name] = classes[0]
    if len(set(result.values())) < 2:
        return None
    return dict(kind=field, object_id=pieces[i].object_id, answers=result)


def _mass_question(pieces, limit):
    if any(not p.outlet or (p.outlet == 'product' and p.target is None) for p in pieces):
        return None
    constant = Fraction(0)
    unknown = []
    for p in pieces:
        if p.outlet != 'product':
            continue
        coefficient = int(p.target) - limit
        if not coefficient:
            continue
        if p.mass is None or p.mass[0] != p.mass[1]:
            unknown.append((p,coefficient))
        else:
            constant += coefficient * p.mass[0]
    if len(unknown) != 1:
        return None
    p, coefficient = unknown[0]
    threshold = -constant/coefficient
    if threshold <= 0:
        return None
    above, within = OUTCOMES[:2]
    answers = {}
    if p.mass is None or p.mass[0] < threshold:
        answers['below'] = within if coefficient > 0 else above
    answers['equal'] = within
    if p.mass is None or p.mass[1] > threshold:
        answers['above'] = above if coefficient > 0 else within
    return dict(kind='mass_kg', object_id=p.object_id, threshold_kg=str(threshold),
                mass_min_kg=str(p.mass[0]) if p.mass else '0', min_inclusive=p.mass is not None,
                mass_max_kg=str(p.mass[1]) if p.mass else 'inf', answers=answers)


def closing_pieces(roster, rows, targets):
    """Only the independent closing table can constrain the outcome; no plan or trace is an input."""
    pieces = []
    for oid in sorted(roster):
        row = rows.get(oid, {})
        label = row.get('label','')
        pieces.append(Piece(oid, row.get('outlet',''), label in targets if label.strip() else None,
                            closing_mass_range(row, oid)))
    return pieces


def closing_envelope(roster, rows, targets, limit):
    pieces = closing_pieces(roster, rows, targets)
    outcomes, minus_lower, upper = possible_classes(pieces,limit)
    questions = []
    if len(outcomes) > 1:
        options = (_single_observation(pieces,limit,'outlet',[('product','product'),('reject','reject')]),
                   _single_observation(pieces,limit,'target',[('target',True),('non_target',False)]),
                   _mass_question(pieces,limit))
        questions = [q for q in options if q is not None]
    return dict(possible_outcomes=outcomes, outcome_if_unique=outcomes[0] if len(outcomes)==1 else None,
                nonempty_possible=upper is not None, empty_possible=OUTCOMES[2] in outcomes,
                surplus_min_kg=str(-minus_lower[0]) if minus_lower is not None else None,
                surplus_min_attained=minus_lower[1] if minus_lower is not None else None,
                surplus_max_kg=str(upper[0]) if upper is not None else None,
                surplus_max_attained=upper[1] if upper is not None else None,
                sufficient_item_checks=questions)
