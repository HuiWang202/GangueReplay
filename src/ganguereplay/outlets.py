"""Audit independently identified terminal outlet readings for one passage cohort."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import fsum
from .model import number
from .balance import BalanceAudit, DEFAULT_BUDGET, reconcile
from .massbounds import class_mass, reconcile_intervals
from .scale import reconcile_scale

OUTLET_FIELDS = ("run_id", "event_id", "object_id", "t_s", "outlet")
OUTLET_OBJECT_FIELDS = ("run_id", "object_id", "label", "is_target", "mass_kg",
                        "outlet_status", "distinct_events", "raw_rows", "event_ids")
OUTLET_EVENT_FIELDS = OUTLET_FIELDS + ("raw_rows",)


@dataclass(frozen=True)
class OutletEvent:
    run_id: str
    event_id: str
    object_id: str
    t_s: float
    outlet: str

    def __post_init__(self):
        for name in ("run_id", "event_id", "object_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"outlet {name} must be a nonempty string")
        object.__setattr__(self, "t_s", number(self.t_s, "outlet time"))
        if self.outlet not in ("product", "reject", "unknown"):
            raise ValueError("outlet must be product, reject or unknown")


@dataclass
class OutletAssessment:
    objects: list
    events: list
    summary: dict
    balance: BalanceAudit | None = None


def _reject_fraction(rejected, unresolved, total):
    if not total:
        return dict(lower=None, upper=None, point=None)
    lower = rejected / total
    # Use the same numerator for both bounds when every object is resolved.
    upper = min(1.0, (rejected + unresolved) / total)
    return dict(lower=lower, upper=upper, point=lower if not unresolved else None)


def _class_summary(objects, cohort):
    statuses = Counter(r["outlet_status"] for r in objects)
    n = len(objects)
    unclassified = n - statuses["reject"] - statuses["product"]
    weighted = [r for r in objects if r["mass_kg"] is not None]
    mass = dict(status="empty_cohort" if not n else ("incomplete" if weighted else "not_recorded"),
                weighed_objects=len(weighted), total_kg=None, reject_kg=None, product_kg=None,
                unresolved_kg=None, reject_fraction=dict(lower=None, upper=None, point=None))
    if any(cohort[r["object_id"]].mass_low_kg is not None for r in objects):
        mass = class_mass(objects, cohort)
    elif n and len(weighted) == n:
        try:
            total = fsum(r["mass_kg"] for r in objects)
            reject = fsum(r["mass_kg"] for r in objects if r["outlet_status"] == "reject")
            product = fsum(r["mass_kg"] for r in objects if r["outlet_status"] == "product")
            unknown = fsum(r["mass_kg"] for r in objects if r["outlet_status"] not in ("reject", "product"))
        except OverflowError as err:
            raise ValueError("cohort mass exceeds the supported numeric range") from err
        mass.update(status="complete", total_kg=total, reject_kg=reject, product_kg=product,
                    unresolved_kg=unknown, reject_fraction=_reject_fraction(reject, unknown, total))
    return dict(cohort_objects=n, reject_objects=statuses["reject"], product_objects=statuses["product"],
                unobserved_objects=statuses["unobserved"], unknown_only_objects=statuses["unknown_only"],
                conflicting_objects=statuses["conflict"], unresolved_objects=unclassified,
                count_reject_fraction=_reject_fraction(statuses["reject"], unclassified, n), mass=mass)


def _event_ledger(truth, events, cfg):
    if truth is None:
        raise ValueError("outlet evidence requires a truth.csv passage cohort")
    truth = tuple(truth)
    cohort = {o.id: o for o in truth}
    if len(cohort) != len(truth):
        raise ValueError("reference ids must be unique")
    run_ids = {o.run_id for o in truth}
    if None in run_ids or len(run_ids) > 1:
        raise ValueError("every truth.csv object needs the same run_id for an outlet audit")
    run_id = next(iter(run_ids), None)
    unique, row_counts = {}, Counter()
    by_object = defaultdict(list)
    for event in events:
        if event.object_id not in cohort:
            raise ValueError(f"outlet event {event.event_id!r} refers to unknown object {event.object_id!r}")
        if event.run_id != run_id:
            raise ValueError(f"outlet event {event.event_id!r} belongs to another run")
        if event.t_s < cohort[event.object_id].zero_s:
            raise ValueError(f"outlet event {event.event_id!r} precedes upstream passage")
        if event.event_id in unique:
            if unique[event.event_id] != event:
                raise ValueError(f"event_id {event.event_id!r} repeats with a different payload")
        else:
            unique[event.event_id] = event
            by_object[event.object_id].append(event)
        row_counts[event.event_id] += 1

    objects = []
    for obj in sorted(truth, key=lambda o: (o.zero_s, o.id)):
        observed = sorted(by_object[obj.id], key=lambda e: (e.t_s, e.event_id))
        channels = {e.outlet for e in observed if e.outlet != "unknown"}
        if len(channels) > 1:
            status = "conflict"
        elif channels:
            status = next(iter(channels))
        else:
            status = "unknown_only" if observed else "unobserved"
        objects.append(dict(run_id=run_id, object_id=obj.id, label=obj.label,
                            is_target=obj.label in cfg.target_labels, mass_kg=obj.mass_kg,
                            outlet_status=status, distinct_events=len(observed),
                            raw_rows=sum(row_counts[e.event_id] for e in observed),
                            event_ids=[e.event_id for e in observed]))
    interval_mode = any(o.mass_low_kg is not None for o in truth)
    if interval_mode:
        for row in objects:
            obj = cohort[row["object_id"]]
            bounds = obj.mass_interval_kg
            row.update(mass_low_kg=str(bounds[0]) if bounds else None,
                       mass_high_kg=str(bounds[1]) if bounds else None, mass_source=obj.mass_source)
    event_rows = [dict(run_id=e.run_id, event_id=e.event_id, object_id=e.object_id, t_s=e.t_s,
                       outlet=e.outlet, raw_rows=row_counts[e.event_id])
                  for e in sorted(unique.values(), key=lambda e: (e.t_s, e.event_id))]
    total_rows = sum(row_counts.values())
    summary = dict(run_id=run_id, evidence="supplied_terminal_outlet_events", cohort_objects=len(objects),
                   raw_event_rows=total_rows, distinct_events=len(unique),
                   duplicate_rows=total_rows-len(unique), target_labels=list(cfg.target_labels),
                   target=_class_summary([r for r in objects if r["is_target"]], cohort),
                   non_target=_class_summary([r for r in objects if not r["is_target"]], cohort))
    return truth, objects, event_rows, summary


def _outlet_balance(truth, objects, weighing, budget, scale_offset, *, require_bounds=False):
    if scale_offset is not None:
        return reconcile_scale(truth, objects, weighing, budget, scale_offset)
    if any(o.mass_low_kg is not None for o in truth) or (require_bounds and weighing is None):
        return reconcile_intervals(truth, objects, weighing, budget), None
    return (reconcile(truth, objects, weighing, budget) if weighing is not None else None), None


def assess_outlets(truth, events, cfg, *, weighing=None, balance_budget=DEFAULT_BUDGET, scale_offset=None):
    """Return whole-cohort count/mass bounds for target removal and non-target loss.

    Each object belongs to exactly one terminal outlet. Unknown or contradictory
    evidence can be completed to either outlet. All comparisons use stable IDs.
    """
    truth, objects, event_rows, summary = _event_ledger(truth, events, cfg)
    balance, measured = _outlet_balance(truth, objects, weighing, balance_budget, scale_offset)
    if measured is not None:
        for flag, name in ((True,"target"),(False,"non_target")):
            if measured[flag] is not None:
                summary[name]["mass"] = measured[flag]
    return OutletAssessment(objects, event_rows, summary, balance)
