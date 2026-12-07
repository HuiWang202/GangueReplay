"""Exact batch reconciliation from identified outlet events and net outlet weights."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from math import ceil, floor, lcm

DEFAULT_BUDGET = 100_000
ROUTE_FIELDS = ("object_id", "observed_status", "allowed_outlets", "basis")
WITNESS_FIELDS = ("metric", "endpoint", "numerator", "denominator", "reject_kg",
                  "product_kg", "rejected_ids")
METRICS = ("target_reject_count_fraction", "non_target_reject_count_fraction",
           "target_reject_mass_fraction", "non_target_reject_mass_fraction",
           "reject_target_mass_share", "product_target_mass_share")


def _interval(values, field):
    if values is None:
        return None
    if not isinstance(values, (tuple, list)) or len(values) != 2:
        raise ValueError(f"{field} requires a lower and upper net mass in kg")
    result = []
    for value in values:
        if isinstance(value, Fraction) and value >= 0:
            result.append(value)
            continue
        try:
            number = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError(f"{field} requires finite nonnegative decimal kg") from exc
        if not number.is_finite() or number < 0:
            raise ValueError(f"{field} requires finite nonnegative decimal kg")
        result.append(Fraction(number))
    if result[0] > result[1]:
        raise ValueError(f"{field} endpoints are reversed")
    return tuple(result)


@dataclass(frozen=True)
class OutletWeighing:
    """One closed run, two exhaustive outlets, independently tared net kg intervals."""
    run_id: str
    source: str
    reject_kg: tuple | None = None
    product_kg: tuple | None = None

    def __post_init__(self):
        for name in ("run_id", "source"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"outlet weighing {name} must be a nonempty string")
        for name in ("reject_kg", "product_kg"):
            object.__setattr__(self, name, _interval(getattr(self, name), name))
        if self.reject_kg is None and self.product_kg is None:
            raise ValueError("outlet weighing requires reject_kg or product_kg")


@dataclass
class BalanceAudit:
    summary: dict
    routes: list
    witnesses: list


@dataclass(frozen=True)
class _Cell:
    ways: int
    any_reject: int
    all_reject: int
    # Each tracked statistic stores its minimum and maximum with an attaining identity mask.
    extrema: tuple

    @classmethod
    def single(cls, masses_counts=(0, 0, 0), mask=0):
        return cls(1, mask, mask, tuple((v, mask) for v in masses_counts for _ in range(2)))

    def add_reject(self, increments, bit):
        return _Cell(self.ways, self.any_reject | bit, self.all_reject | bit,
                     tuple((v + increments[i // 2], m | bit)
                           for i, (v, m) in enumerate(self.extrema)))

    def merge(self, other):
        extremes = []
        for i, (old, new) in enumerate(zip(self.extrema, other.extrema)):
            better = new[0] < old[0] if i % 2 == 0 else new[0] > old[0]
            extremes.append(new if better else old)
        return _Cell(self.ways + other.ways, self.any_reject | other.any_reject,
                     self.all_reject & other.all_reject, tuple(extremes))


def _endpoints(states, total, target_weight, target_count, other_count):
    bounds = {k: [None, None, False] for k in METRICS}
    witnesses = {}
    for rejected, cell in states:
        # At a fixed rejected mass, each metric is affine in one of the three
        # retained statistics, with a fixed denominator (possibly zero).
        for metric, index, offset, sign, denom in (
            (METRICS[0], 1, 0, 1, target_count),
            (METRICS[1], 2, 0, 1, other_count),
            (METRICS[2], 0, 0, 1, target_weight),
            (METRICS[3], 0, rejected, -1, total - target_weight),
            (METRICS[4], 0, 0, 1, rejected),
            (METRICS[5], 0, target_weight, -1, total - rejected),
        ):
            spread = bounds[metric]
            if not denom:
                spread[2] = True
                continue
            for side in (0, 1):
                v, mask = cell.extrema[2 * index + (side if sign > 0 else 1 - side)]
                value = Fraction(offset + sign * v, denom)
                previous = spread[side]
                if previous is None or (value < previous if side == 0 else value > previous):
                    spread[side] = value
                    witnesses[metric, side] = value, rejected, mask
    exported = {k: dict(lower=str(a) if a is not None else None,
                        upper=str(b) if b is not None else None, undefined_possible=u)
                for k, (a, b, u) in bounds.items()}
    return exported, witnesses


def reconcile(truth, records, ticket, budget=DEFAULT_BUDGET):
    if not isinstance(ticket, OutletWeighing):
        raise ValueError("weighing must be an OutletWeighing")
    if type(budget) is not int or budget < 0:
        raise ValueError("balance budget must be a nonnegative integer")
    if truth and any(o.run_id != ticket.run_id for o in truth):
        raise ValueError("outlet weighing belongs to another run")
    by_id = {o.id: o for o in truth}
    weights = {}
    missing = []
    for oid, o in by_id.items():
        if o.mass_kg is None:
            missing.append(oid)
        else:
            weights[oid] = o.exact_mass_kg
    summary = dict(run_id=ticket.run_id, source=ticket.source, unit="kg",
                   net_intervals_kg={key: [str(x) for x in interval]
                                     for key in ("reject_kg", "product_kg")
                                     if (interval := getattr(ticket, key)) is not None},
                   cohort_objects=len(records), missing_weight_ids=sorted(missing),
                   budget=budget, transitions=0, peak_states=0, feasible_assignments=None,
                   event_only_bounds=None, bounds=None)
    audit = BalanceAudit(summary, [], [])
    if missing:
        summary.update(status="incomplete_masses")
        return audit

    unit = lcm(*(mass.denominator for mass in weights.values()))
    members = sorted(records, key=lambda r: r["object_id"])
    weight = [int(weights[r["object_id"]] * unit) for r in members]
    targets = [r["is_target"] for r in members]
    fixed_ids = [i for i, r in enumerate(members) if r["outlet_status"] == "reject"]
    unknown = [i for i, r in enumerate(members) if r["outlet_status"] not in ("product", "reject")]
    total = sum(weight)
    target_weight = sum(w for w, t in zip(weight, targets) if t)
    counts = (sum(targets), len(targets) - sum(targets))
    fixed_weight = sum(weight[i] for i in fixed_ids)
    fixed_target = sum(weight[i] for i in fixed_ids if targets[i])
    fixed_target_n = sum(targets[i] for i in fixed_ids)
    fixed = _Cell.single((fixed_target, fixed_target_n, len(fixed_ids) - fixed_target_n))
    remaining = sum(weight[i] for i in unknown)
    # Four class-wise corners attain every event-only endpoint, including empty outlets.
    corners = []
    for target_to_reject, other_to_reject in ((False, False), (True, False),
                                              (False, True), (True, True)):
        added = [i for i in unknown if (target_to_reject if targets[i] else other_to_reject)]
        extra_target = sum(weight[i] for i in added if targets[i])
        extra_n = sum(targets[i] for i in added)
        cell = _Cell.single((fixed_target + extra_target, fixed_target_n + extra_n,
                             len(fixed_ids) - fixed_target_n + len(added) - extra_n))
        corners.append((fixed_weight + sum(weight[i] for i in added), cell))
    summary["event_only_bounds"], _ = _endpoints(corners, total, target_weight, *counts)
    low, high = 0, total
    if ticket.reject_kg is not None:
        low = max(low, ceil(ticket.reject_kg[0] * unit))
        high = min(high, floor(ticket.reject_kg[1] * unit))
    if ticket.product_kg is not None:
        low = max(low, ceil(total - ticket.product_kg[1] * unit))
        high = min(high, floor(total - ticket.product_kg[0] * unit))
    summary["incoming_kg"] = str(Fraction(total, unit))
    if low > high or fixed_weight > high or fixed_weight + remaining < low:
        summary.update(status="infeasible", reason="net_intervals_outside_attainable_range", feasible_assignments=0)
        return audit
    states = {fixed_weight: fixed}
    summary["peak_states"] = 1
    for pos, i in enumerate(unknown):
        w = weight[i]
        remaining -= w
        layer = {}
        for previous, cell in states.items():
            for rejected in (False, True):
                if summary["transitions"] == budget:
                    summary.update(status="budget_exhausted")
                    return audit
                summary["transitions"] += 1
                value = previous + (w if rejected else 0)
                if value > high or value + remaining < low:
                    continue
                candidate = cell.add_reject((w if targets[i] else 0, int(targets[i]), int(not targets[i])), 1 << pos) if rejected else cell
                layer[value] = layer[value].merge(candidate) if value in layer else candidate
        states = layer
        summary["peak_states"] = max(summary["peak_states"], len(states))
        if not states:
            summary.update(status="infeasible", reason="no_whole_object_assignment", feasible_assignments=0)
            return audit
    summary["bounds"], witnesses = _endpoints(states.items(), total, target_weight, *counts)
    possible, forced = 0, (1 << len(unknown)) - 1
    for cell in states.values():
        possible |= cell.any_reject
        forced &= cell.all_reject
    position = {i: j for j, i in enumerate(unknown)}
    for i, r in enumerate(members):
        status = r["outlet_status"]
        if i not in position:
            allowed, basis = status, "identified_event"
        else:
            bit = 1 << position[i]
            allowed = "reject" if forced & bit else ("product,reject" if possible & bit else "product")
            basis = "unresolved" if allowed == "product,reject" else "net_mass_and_events"
        audit.routes.append(dict(object_id=r["object_id"], observed_status=status,
                                 allowed_outlets=allowed, basis=basis))
    for (metric, side), (ratio, rejected, mask) in sorted(witnesses.items()):
        ids = fixed_ids + [i for pos, i in enumerate(unknown) if mask & (1 << pos)]
        audit.witnesses.append(dict(metric=metric, endpoint=("lower", "upper")[side],
                                    numerator=ratio.numerator, denominator=ratio.denominator,
                                    reject_kg=str(Fraction(rejected, unit)),
                                    product_kg=str(Fraction(total-rejected, unit)),
                                    rejected_ids=sorted(members[i]["object_id"] for i in ids)))
    summary.update(status="feasible", feasible_assignments=sum(c.ways for c in states.values()),
                   reachable_reject_masses=len(states))
    return audit
