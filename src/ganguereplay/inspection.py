"""Minimum worst-case number of independent outlet checks for one product-mass decision."""
from collections.abc import Mapping
from fractions import Fraction
from functools import lru_cache

from .capture import capture_settings
from .balance import DEFAULT_BUDGET
from .inspection_time import OUTLETS as _OUTLETS, _StopSearch, solve_timed, timed_settings
from .outlets import _event_ledger, _outlet_balance
from .observed_policy import DEFAULT_POLICY_BUDGET, observed_metadata, solve_observed, validate_ready_sources

DEFAULT_PLAN_BUDGET = 512
_METRIC = "product_target_mass_share"


def _limit(value):
    try:
        ratio = value if isinstance(value, Fraction) else Fraction(str(value))
    except (TypeError, ValueError, ZeroDivisionError) as exc:
        raise ValueError("limit must be a fraction or decimal between 0 and 1") from exc
    if not 0 <= ratio <= 1:
        raise ValueError("limit must be between 0 and 1")
    return ratio


def _outcomes(bounds, limit):
    results = []
    if bounds["lower"] is not None and Fraction(bounds["lower"]) <= limit:
        results.append("at_or_below_limit")
    if bounds["upper"] is not None and Fraction(bounds["upper"]) > limit:
        results.append("above_limit")
    if bounds["undefined_possible"]:
        results.append("empty_product")
    return results


def _inputs(objects, eligible_ids, reviewed):
    cohort = {row["object_id"] for row in objects}
    if isinstance(eligible_ids, str):
        raise ValueError("eligible_ids must be a collection of object IDs")
    ids = sorted(cohort) if eligible_ids is None else list(eligible_ids)
    if any(not isinstance(i, str) or i not in cohort for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("eligible_ids contains an unknown or duplicate object ID")
    facts = {}
    for oid, outlet in (reviewed.items() if isinstance(reviewed, Mapping) else reviewed):
        if oid not in cohort or oid in facts or outlet not in _OUTLETS:
            raise ValueError("reviewed checks require unique cohort IDs and product or reject")
        facts[oid] = outlet
    return tuple(sorted(ids)), facts


def _mass_check(rows, routes, weighing, limit):
    """An exact product net gives an equivalent cutoff on either constituent group."""
    if weighing is None or weighing.product_kg is None:
        return None
    low, high = weighing.product_kg
    if low != high or low <= 0 or any(v not in _OUTLETS for v in routes.values()):
        return None
    product = [r for r in rows if routes[r["object_id"]] == "product"]
    groups = [[r["object_id"] for r in product if r["is_target"] == target] for target in (True, False)]
    side = 0 if len(groups[0]) <= len(groups[1]) else 1
    share = limit if side == 0 else 1 - limit
    return dict(object_ids=sorted(groups[side]), group="target" if side == 0 else "non_target",
                known_product_net_kg=str(low), comparison="<=" if side == 0 else ">=",
                cutoff_kg=str(share * low), quantity="sum_of_true_masses_kg")


def _condition_material(truth, objects, eligible, confirmed, weighing, scale_offset, balance_budget, limit, facts):
    """One exact material state shared by full and deadline-limited inspection."""
    known = dict(confirmed)
    known.update(facts)
    rows = [dict(row, outlet_status=known.get(row["object_id"], row["outlet_status"])) for row in objects]
    audit, _ = _outlet_balance(truth, rows, weighing, balance_budget, scale_offset, require_bounds=True)
    meta = audit.summary
    if meta["status"] != "feasible":
        detail = {key:meta[key] for key in ("reason", "missing_weight_ids", "input_conflict") if meta.get(key)}
        detail["hypothetical_checks"] = dict(facts)
        status = "balance_budget_exhausted" if meta["status"] == "budget_exhausted" else meta["status"]
        raise _StopSearch(status, detail)
    bounds = meta["bounds"][_METRIC]
    evidence = dict(bounds=bounds, possible_outcomes=_outcomes(bounds, limit),
                    feasible_assignments=meta["feasible_assignments"])
    routes = {r["object_id"]:r["allowed_outlets"] for r in audit.routes}
    available = tuple(i for i in eligible if routes[i] == "product,reject")
    if len(evidence["possible_outcomes"]) > 1 and not available:
        # All feasible explanations agree on every accessible outlet, yet disagree on the decision.
        certificate = dict(eligible_signature={i:routes[i] for i in eligible},
                           hypothetical_checks=dict(facts), **evidence,
                           endpoints=[r for r in audit.witnesses if r["metric"] == _METRIC])
        fixed = all(outlet in _OUTLETS for outlet in routes.values())
        certificate["reason"] = "mass_uncertainty_at_fixed_outlets" if fixed else "accessible_outlets_identical"
        certificate["sufficient_mass_check"] = _mass_check(rows, routes, weighing, limit)
        if bounds["undefined_possible"]:
            certificate["empty_product_rejected_ids"] = sorted(routes)
    else:
        certificate = None
    return evidence, available, certificate


def plan_outlet_checks(truth, events, cfg, *, limit, weighing=None, scale_offset=None,
                       eligible_ids=None, reviewed=(), plan_budget=DEFAULT_PLAN_BUDGET,
                       balance_budget=DEFAULT_BUDGET, timing=None, opened_sources=(),
                       time_limit_s=None, max_checks=None, observe_times=False, policy_budget=None, ready_sources=None,
                       capture_costs=None, capture_rule="adaptive", armed_sources=(), max_captures=None):
    """Plan conclusive independent outlet inspections for one complete cohort.

    A nonempty product is classified by an inclusive target-mass fraction limit.
    An empty product is a separate possible answer. reviewed fixes previously
    checked outlets without modifying raw events. eligible_ids restricts future checks.
    With a timing profile, minimize worst-case remaining seconds subject to max_checks.
    With named timing scenarios, select one common policy. observe_times allows the next ID
    to depend on measured source-opening and identification durations as well as the outlet.
    Specifying ready_sources observes the component times only at those sources and the total elsewhere.
    Without timing, minimize the number of additional inspections.
    """
    limit = _limit(limit)
    for name, value in (("plan_budget", plan_budget), ("balance_budget", balance_budget)):
        if type(value) is not int or value < 0:
            raise ValueError(f"{name} must be a nonnegative integer")
    if max_checks is not None and (type(max_checks) is not int or max_checks < 0):
        raise ValueError("max_checks must be a nonnegative integer")
    if type(observe_times) is not bool:
        raise ValueError("observe_times must be boolean")
    costs, armed = None, frozenset()
    if capture_costs is None and (capture_rule!="adaptive" or max_captures is not None or armed_sources):
        raise ValueError("capture rules, armed sources and capture limits require capture_costs")
    if capture_costs is not None and (ready_sources is not None or observe_times):
        raise ValueError("capture_costs selects the observation protocol independently of ready_sources and observe_times")
    if ready_sources is not None or capture_costs is not None:
        observe_times = True
    if policy_budget is not None and (not observe_times or type(policy_budget) is not int or policy_budget < 0):
        raise ValueError("policy_budget requires observe_times and a nonnegative integer")
    if observe_times and timing is None:
        raise ValueError("observing durations requires named whole-session timing scenarios")
    if timing is None and (opened_sources or time_limit_s is not None):
        raise ValueError("source opening and time limits require an inspection time profile")
    truth, objects, _, event_summary = _event_ledger(truth, events, cfg)
    if not truth:
        raise ValueError("outlet inspection planning requires a nonempty passage cohort")
    eligible, confirmed = _inputs(objects, eligible_ids, reviewed)
    result = dict(run_id=event_summary["run_id"], metric=_METRIC, target_labels=list(cfg.target_labels),
                  limit=str(limit), comparison="<=", eligible_ids=list(eligible), reviewed=dict(sorted(confirmed.items())),
                  balance_budget=balance_budget, plan_budget=plan_budget, evaluated_states=0, root=None,
                  status=None, minimum_worst_case_checks=None, tree=None, detail=None)
    if timing is not None:
        profile, opened, deadline, metadata = timed_settings(timing, {o.id for o in truth}, result["run_id"],
                                                            opened_sources, time_limit_s, max_checks)
        result.update(metadata)
        if observe_times:
            result.update(observed_metadata(profile, DEFAULT_POLICY_BUDGET if policy_budget is None else policy_budget))
            if capture_costs is not None:
                costs,armed = capture_settings(capture_costs,profile,capture_rule,armed_sources,max_captures)
                result.update(timing_model="costed_capture_scenarios",capture_costs=costs.describe(),
                              capture_rule=capture_rule,initially_armed_sources=sorted(armed),max_captures=max_captures)
            ready_sources = validate_ready_sources(ready_sources, profile)
            if ready_sources is not None:
                result["ready_sources"] = list(ready_sources)
    elif max_checks is not None:
        result["max_checks"] = max_checks
    for row in objects:
        oid, observed = row["object_id"], row["outlet_status"]
        if oid in confirmed and observed in _OUTLETS and confirmed[oid] != observed:
            result.update(status="infeasible", detail=dict(reason="review_contradicts_identified_outlet",
                          object_id=oid, observed=observed, reviewed=confirmed[oid]))
            return result

    @lru_cache(maxsize=None)
    def condition(facts):
        if result["evaluated_states"] >= plan_budget:
            raise _StopSearch("plan_budget_exhausted", dict(hypothetical_checks=dict(facts)))
        result["evaluated_states"] += 1
        return _condition_material(truth, objects, eligible, confirmed, weighing, scale_offset,
                                   balance_budget, limit, facts)

    @lru_cache(maxsize=None)
    def tree_within(facts, depth):
        evidence, available, certificate = condition(facts)
        if len(evidence["possible_outcomes"]) == 1:
            return dict(kind="conclusion", **evidence)
        if certificate is not None:
            raise _StopSearch("unresolvable_by_outlet_checks", certificate)
        if depth == 0:
            return None
        for oid in available:
            branches = {}
            for outlet in _OUTLETS:
                child = tuple(sorted((*facts, (oid, outlet))))
                tree = tree_within(child, depth-1)
                if tree is None:
                    break
                branches[outlet] = tree
            if len(branches) == len(_OUTLETS):
                return dict(kind="inspect", object_id=oid, branches=branches, **evidence)
        return None

    try:
        root_state = condition(())
        root, candidates, _ = root_state
        result["root"] = root
        if timing is not None:
            if observe_times:
                solve_observed(condition, root_state, result, profile, opened, deadline, max_checks, ready_sources,
                               costs,capture_rule,armed,max_captures)
            else:
                solve_timed(condition, root_state, result, profile, opened, deadline, max_checks)
            return result
        # The first successful depth certifies the minimum. Identical subproblems
        # share both their conditional material balance and their depth test.
        ceiling = len(candidates) if max_checks is None else min(max_checks, len(candidates))
        for depth in range(ceiling+1):
            tree = tree_within((), depth)
            if tree is not None:
                result.update(status="decided" if depth == 0 else "plan_found",
                              minimum_worst_case_checks=depth, tree=tree)
                break
        else:
            if ceiling < len(candidates):
                result["status"] = "no_plan_within_check_cap"
            else:
                raise ArithmeticError("fully inspected feasible branch lacks a decision or a certificate")
    except _StopSearch as stop:
        result.update(status=stop.status, detail=stop.detail)
    finally:
        tree_within.cache_clear()
        condition.cache_clear()
    return result
