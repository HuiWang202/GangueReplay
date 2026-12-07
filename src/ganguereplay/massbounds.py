"""Whole-piece routes with independent, continuously variable positive masses."""
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from math import lcm

from .balance import BalanceAudit, METRICS, OutletWeighing, _Cell


def class_mass(records, cohort):
    """Bounds from identified outlets alone, allowing every unresolved route."""
    intervals = [(row["outlet_status"], cohort[row["object_id"]].mass_interval_kg) for row in records]
    available = sum(band is not None for _, band in intervals)
    mass = dict(status="incomplete", weighed_objects=available, total_kg=None, reject_kg=None,
                product_kg=None, unresolved_kg=None, reject_fraction=dict(lower=None, upper=None, point=None))
    if available != len(intervals):
        return mass
    groups = {r: [0, 0] for r in ("reject", "product", "unresolved")}
    for status, (low, high) in intervals:
        group = groups[status if status in ("reject", "product") else "unresolved"]
        group[0] += low
        group[1] += high
    reject, product, unknown = groups["reject"], groups["product"], groups["unresolved"]
    lower = Fraction(reject[0], reject[0] + product[1] + unknown[1])
    upper = Fraction(reject[1] + unknown[1], reject[1] + unknown[1] + product[0])
    groups["total"] = [sum(a for a, _ in groups.values()), sum(b for _, b in groups.values())]
    mass.update(status="bounded", reject_fraction_exact=dict(lower=str(lower), upper=str(upper)),
                reject_fraction=dict(lower=float(lower), upper=float(upper), point=float(lower) if lower == upper else None))
    for kind, (lo, hi) in groups.items():
        mass[kind + "_kg_bounds"] = [str(lo), str(hi)]
    return mass


@dataclass(frozen=True)
class _Piece:
    oid: str
    target: bool
    status: str
    low: int
    high: int
    bit: int  # Only pieces with an unresolved outlet receive a bit.


def _include(box, piece):
    tl, th, ol, oh = box
    if piece.target:
        return tl + piece.low, th + piece.high, ol, oh
    return tl, th, ol + piece.low, oh + piece.high


def _corners(box, limits):
    """Attainable (min target, max other) and (max target, min other) pairs."""
    tl, th, ol, oh = box
    floor_mass, ceiling_mass = limits
    if tl + ol > ceiling_mass or th + oh < floor_mass:
        return None
    return ((max(tl, floor_mass - oh), min(oh, ceiling_mass - tl)),
            (min(th, ceiling_mass - ol), max(ol, floor_mass - th)))


class _Bounds:
    def __init__(self, total_box, counts, reject_limits, product_limits, *, track_ranges=False):
        self.total = total_box
        self.counts = counts
        self.reject_limits = reject_limits
        self.product_limits = product_limits
        self.values = {m: [None, None] for m in METRICS}
        self.undefined = set()
        self.paths = {}
        self.ranges = {m: [] for m in METRICS[2:]} if track_ranges else None

    def _record(self, metric, side, numerator, denominator, mask, r, p):
        if not denominator:
            self.undefined.add(metric)
            return
        value = Fraction(numerator, denominator)
        old = self.values[metric][side]
        if old is None or (value < old if side == 0 else value > old):
            self.values[metric][side] = value
            self.paths[metric, side] = (mask, r, p, value)
        return value

    def observe(self, rejected_box, cell):
        product_box = tuple(t - r for t, r in zip(self.total, rejected_box))
        r = _corners(rejected_box, self.reject_limits)
        p = _corners(product_box, self.product_limits)
        if r is None or p is None:
            return False
        example_mask = cell.extrema[0][1]
        for side in (0, 1):
            for cls in (0, 1):
                count, mask = cell.extrema[2 * cls + side]
                self._record(METRICS[cls], side, count, self.counts[cls], mask, r[0], p[0])

        # For a fixed route the feasible continuous masses form a convex set.
        # Each defined ratio takes every value between these two attained endpoints.
        for metric, pairs, amounts in (
                (METRICS[2], ((r[0], p[1]), (r[1], p[0])), lambda a,b: (a[0], a[0]+b[0])),
                (METRICS[3], ((r[1], p[0]), (r[0], p[1])), lambda a,b: (a[1], a[1]+b[1])),
                (METRICS[4], ((r[0], p[0]), (r[1], p[0])), lambda a,b: (a[0], sum(a))),
                (METRICS[5], ((r[0], p[0]), (r[0], p[1])), lambda a,b: (b[0], sum(b)))):
            values = []
            for side, (reject_pair, product_pair) in enumerate(pairs):
                numerator, denominator = amounts(reject_pair, product_pair)
                values.append(self._record(metric, side, numerator, denominator, example_mask,
                                           reject_pair, product_pair))
            if self.ranges is not None and values[0] is not None:
                self.ranges[metric].append(tuple(values))
        return True

    def report(self):
        return {key: dict(lower=str(a) if a is not None else None, upper=str(b) if b is not None else None,
                          undefined_possible=key in self.undefined) for key, (a, b) in self.values.items()}

    def attainable_ranges(self):
        result = {}
        for metric, components in self.ranges.items():
            merged = []
            for low, high in sorted(components):
                if merged and low <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], high)
                else:
                    merged.append([low, high])
            result[metric] = [[str(a), str(b)] for a, b in merged]
        return result

    def witnesses(self, pieces, unit):
        return [_witness_row(metric,side,*path,pieces,unit)
                for (metric,side),path in sorted(self.paths.items())]


def _witness_row(metric, side, mask, reject_pair, product_pair, value, pieces, unit):
    """Distribute class totals among individual pieces inside their true-mass bounds."""
    r,p = reject_pair,product_pair
    groups = {(route, target): [] for route in (True, False) for target in (True, False)}
    rejected_ids = []
    for piece in pieces:
        rejected = piece.status == "reject" or bool(mask & piece.bit)
        groups[rejected, piece.target].append(piece)
        if rejected:
            rejected_ids.append(piece.oid)
    masses = {}
    for route, pair in ((True, r), (False, p)):
        for qty, target in zip(pair, (True, False)):
            members = groups[route, target]
            remaining = qty - sum(x.low for x in members)
            for x in members:
                extra = min(remaining, x.high - x.low)
                masses[x.oid] = str(Fraction(x.low + extra, unit))
                remaining -= extra
            if remaining:
                raise ArithmeticError("could not realize the endpoint masses")
    return dict(metric=metric, endpoint=("lower","upper")[side], numerator=value.numerator,
                     denominator=value.denominator, reject_kg=str(Fraction(sum(r), unit)),
                     product_kg=str(Fraction(sum(p), unit)), rejected_ids=rejected_ids,
                     object_masses_kg=masses)


def _event_bounds(pieces, total, counts):
    unrestricted = (0, total[1] + total[3])
    result = _Bounds(total, counts, unrestricted, unrestricted)
    # For each class, routing every unresolved piece to either outlet
    # attains the event-only extrema, including a possibly empty bin.
    for reject_target, reject_other in ((False, False), (False, True), (True, False), (True, True)):
        box, numbers, mask = (0, 0, 0, 0), [0, 0], 0
        for x in pieces:
            if x.status == "reject" or (x.bit and (reject_target if x.target else reject_other)):
                box = _include(box, x)
                numbers[0 if x.target else 1] += 1
                mask |= x.bit
        result.observe(box, _Cell.single(numbers, mask))
    return result


def _piece_routes(pieces, possible, forced):
    rows = []
    for x in pieces:
        if x.bit == 0:
            allowed, basis = x.status, "identified_event"
        elif x.bit & forced:
            allowed, basis = "reject", "net_mass_and_events"
        elif x.bit & possible:
            allowed, basis = "product,reject", "unresolved"
        else:
            allowed, basis = "product", "net_mass_and_events"
        rows.append(dict(object_id=x.oid, observed_status=x.status, allowed_outlets=allowed, basis=basis))
    return rows


def _count(value):
    # Decimal conversion also works for counts above Python's integer-to-text limit.
    return value if value.bit_length() < 2000 else str(Decimal(value))


def reconcile_intervals(truth, records, ticket, budget):
    if type(budget) is not int or budget < 0:
        raise ValueError("balance budget must be a nonnegative integer")
    if ticket is not None:
        if not isinstance(ticket, OutletWeighing):
            raise ValueError("weighing must be an OutletWeighing")
        if any(x.run_id != ticket.run_id for x in truth):
            raise ValueError("outlet weighing belongs to another run")
    by_id = {o.id: o.mass_interval_kg for o in truth}
    missing = sorted(oid for oid, band in by_id.items() if band is None)
    net = {name: band for name in ("reject_kg","product_kg")
           if ticket is not None and (band := getattr(ticket, name)) is not None}
    report = dict(run_id=truth[0].run_id, source=ticket.source if ticket else None, unit="kg",
                  mass_model="independent_closed_intervals", net_intervals_kg={k:list(map(str,v)) for k,v in net.items()},
                  cohort_objects=len(records), missing_weight_ids=missing, budget=budget, transitions=0,
                  peak_states=0, feasible_assignments=None, event_only_bounds=None, bounds=None, attainable_mass_ranges=None)
    audit = BalanceAudit(report, [], [])
    if missing:
        report.update(status="incomplete_masses")
        return audit
    unit = lcm(*(v.denominator for pair in (*by_id.values(), *net.values()) for v in pair))
    total = fixed_box = (0, 0, 0, 0)
    fixed_counts, counts = [0, 0], [0, 0]
    pieces, unknown = [], []
    for row in sorted(records, key=lambda r: r["object_id"]):
        oid, target, status = row["object_id"], row["is_target"], row["outlet_status"]
        low, high = by_id[oid]
        bit = 0 if status in ("product","reject") else 1 << len(unknown)
        x = _Piece(oid, target, status, int(low * unit), int(high * unit), bit)
        pieces.append(x)
        total = _include(total, x)
        cls = 0 if target else 1
        counts[cls] += 1
        if bit:
            unknown.append(x)
        elif status == "reject":
            fixed_box = _include(fixed_box, x)
            fixed_counts[cls] += 1
    total_low, total_high = total[0] + total[2], total[1] + total[3]
    report["incoming_kg_bounds"] = [str(Fraction(t, unit)) for t in (total_low, total_high)]
    event_bounds = _event_bounds(pieces, total, counts)
    report["event_only_bounds"] = event_bounds.report()
    all_bits = (1 << len(unknown)) - 1
    if ticket is None:
        report.update(status="feasible", feasible_assignments=_count(1 << len(unknown)), bounds=event_bounds.report())
        audit.routes = _piece_routes(pieces, all_bits, 0)
        audit.witnesses = event_bounds.witnesses(pieces, unit)
        return audit

    def limits(key):
        return tuple(int(v * unit) for v in net[key]) if key in net else (0, total_high)
    reject, product = limits("reject_kg"), limits("product_kg")
    remaining_low = sum(x.low for x in unknown)
    remaining_high = sum(x.high for x in unknown)

    def viable(box):
        r_low, r_high = box[0] + box[2], box[1] + box[3]
        return (r_low <= reject[1] and r_high + remaining_high >= reject[0] and
                total_low - r_low - remaining_low <= product[1] and total_high - r_high >= product[0])

    if (reject[0] + product[0] > total_high or reject[1] + product[1] < total_low or not viable(fixed_box)):
        report.update(status="infeasible", reason="net_intervals_outside_attainable_range", feasible_assignments=0)
        return audit
    states = {fixed_box: _Cell.single(fixed_counts)}
    report["peak_states"] = 1
    for x in unknown:
        remaining_low -= x.low
        remaining_high -= x.high
        layer = {}
        increments = (int(x.target), int(not x.target))
        for box, cell in states.items():
            for to_reject in (False, True):
                if report["transitions"] == budget:
                    report.update(status="budget_exhausted")
                    return audit
                report["transitions"] += 1
                key = _include(box, x) if to_reject else box
                if viable(key):
                    node = cell.add_reject(increments, x.bit) if to_reject else cell
                    layer[key] = layer[key].merge(node) if key in layer else node
        states = layer
        report["peak_states"] = max(report["peak_states"], len(states))
        if not states:
            break
    fitted = _Bounds(total, counts, reject, product, track_ranges=True)
    ways, possible, forced = 0, 0, all_bits
    for box, cell in states.items():
        if fitted.observe(box, cell):
            ways += cell.ways
            possible |= cell.any_reject
            forced &= cell.all_reject
    if not ways:
        report.update(status="infeasible", reason="no_whole_object_assignment", feasible_assignments=0)
        return audit
    report.update(status="feasible", feasible_assignments=_count(ways), bounds=fitted.report(),
                  attainable_mass_ranges=fitted.attainable_ranges())
    audit.routes = _piece_routes(pieces, possible, forced)
    audit.witnesses = fitted.witnesses(pieces, unit)
    return audit
