"""Compare the placement of clip-ready timestamps on a common material cohort."""
from collections.abc import Mapping
from itertools import combinations, islice
from math import comb

from .inspection import plan_outlet_checks
from .inspection_time import InspectionScenarios, _profile, _seconds


def compare_ready_sources(truth, events, cfg, *, timing, time_limit_s, layout_budget=64,
                          reviewed=(), eligible_ids=None, opened_sources=(), **plan_options):
    """Enumerate timestamp layouts in order of size, certifying the minimum when smaller layouts are excluded."""
    if type(layout_budget) is not int or layout_budget < 1:
        raise ValueError("layout_budget must be a positive integer")
    profile = _profile(timing)
    if not isinstance(profile, InspectionScenarios):
        raise ValueError("comparing ready sources requires named whole-session timing scenarios")
    if time_limit_s is None:
        raise ValueError("comparing ready sources requires a time limit")
    deadline = _seconds(time_limit_s, "time_limit_s")
    truth, events = tuple(truth), tuple(events)
    if isinstance(opened_sources, str) or isinstance(eligible_ids, str):
        raise ValueError("opened_sources and eligible_ids must be collections of IDs")
    shared = dict(reviewed=dict(reviewed) if isinstance(reviewed,Mapping) else tuple(reviewed),
                  eligible_ids=None if eligible_ids is None else tuple(eligible_ids),
                  opened_sources=tuple(opened_sources), timing=profile, time_limit_s=deadline, **plan_options)
    sources = sorted({check.source_id for check in profile.reference.checks.values()})
    n = len(sources)
    layouts = (items for k in range(n+1) for items in combinations(sources,k))
    rows = []
    for items in islice(layouts, layout_budget):
        plan = plan_outlet_checks(truth, events, cfg, ready_sources=items, **shared)
        decision = "undetermined"
        verdict = plan["time_limit_verdict"]
        if verdict in ("meets","met_by_verified_plan"):
            decision = "meets"
        elif verdict in ("exceeds","no_plan_within_check_cap") or plan["status"] == "unresolvable_by_outlet_checks":
            decision = "excluded"
        policy = plan["observed_policy"] or plan["verified_observed_policy"]
        first = policy["nodes"][0].get("object_id") if policy else None
        rows.append(dict(ready_sources=list(items),source_count=len(items),status=plan["status"],
                         time_result=decision,minimum_worst_s=plan["minimum_worst_case_s"],
                         verified_worst_s=plan["verified_worst_case_s"],first_object_id=first))
    passing = [row for row in rows if row["time_result"]=="meets"]
    best = min((row["source_count"] for row in passing), default=None)
    minimum = None
    all_minima = False
    complete = len(rows)==2**n
    status = "undetermined"
    if best is not None:
        smaller = [row for row in rows if row["source_count"]<best]
        if len(smaller)==sum(comb(n,k) for k in range(best)) and all(r["time_result"]=="excluded" for r in smaller):
            minimum = best
        same = [row for row in rows if row["source_count"]==best]
        all_minima = minimum is not None and len(same)==comb(n,best) and all(r["time_result"]!="undetermined" for r in same)
        status = "minimum_proved" if minimum is not None else "achievable"
    elif complete and all(row["time_result"]=="excluded" for row in rows):
        status = "no_layout_meets"
    return dict(run_id=profile.run_id, time_limit_s=str(deadline), source_ids=sources, total_layouts=2**n,
                layouts_evaluated=len(rows), enumeration_complete=complete, layout_budget=layout_budget, status=status,
                minimum_ready_sources=minimum, smallest_verified_count=best, minimum_layouts_complete=all_minima,
                best_verified_layouts=[row["ready_sources"] for row in passing if row["source_count"]==best], layouts=rows)
