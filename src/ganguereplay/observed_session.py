"""Follow an observation-dependent policy or resume a batch from a measured prefix."""
from collections.abc import Mapping
from fractions import Fraction

from .inspection_log import _observations
from .inspection_time import InspectionScenarios, _profile, _seconds
from .observed_policy import _bounds, validate_ready_sources

TRACE_FIELDS = ("step", "node_before", "object_id", "outlet", "source_id", "start_s", "ready_s", "end_s",
                "gap_s", "opening_s", "reading_s", "cumulative_work_s", "compatible_before",
                "compatible_after", "node_after", "next_object_id")
HISTORY_FIELDS = ("step", "object_id", "outlet", "source_id", "start_s", "ready_s", "end_s",
                  "gap_s", "opening_s", "reading_s", "cumulative_work_s", "compatible_before", "compatible_after")


def _survivors(bounds, start, ready, end, outlet, observed):
    k = 1 if outlet == "product" else 2
    if observed == "total":
        return sorted(s for s,b in bounds.items() if end-start <= b[0]+b[k])
    return sorted(s for s,b in bounds.items() if ready-start <= b[0] and end-ready <= b[k])


def _step(index, oid, outlet, source, start, ready, end, last, work, names, survivors, mode=None):
    split = mode != "total"
    row = dict(step=index, object_id=oid, outlet=outlet, source_id=source, start_s=str(start),
               ready_s=str(ready) if ready is not None else None, end_s=str(end),
               gap_s=str(start-last), opening_s=str(ready-start) if split else None,
               reading_s=str(end-ready) if split else None, cumulative_work_s=str(work),
               compatible_before=list(names), compatible_after=list(survivors))
    if mode is not None:
        row.update(timing_observation=mode, active_s=str(end-start))
    return row


def follow_observed(plan, observed):
    policy = plan["observed_policy"] or plan.get("verified_observed_policy")
    summary = dict(run_id=plan["run_id"], checklist=None, status="no_checklist", log_rows=len(observed),
                   matched_steps=0, unprocessed_rows=len(observed), matched_work_s="0", matched_wait_s="0",
                   matched_elapsed_s="0", compatible_scenarios=None, next_node=None, next_object_id=None,
                   possible_outcomes=None, conclusion=None, remaining_worst_s=None, projected_finish_active_s=None,
                   time_limit_s=plan["time_limit_s"], remaining_allowance_s=None, projected_within_limit=None,
                   work_within_limit=None, elapsed_within_limit=None, first_incompatible_step=None, divergence=None)
    steps = []
    if policy is None:
        return summary, steps
    summary["checklist"] = "selected" if plan["observed_policy"] else "verified"
    node = policy["nodes"][policy["root_node"]-1]
    last = work = Fraction(0)
    for index,(oid,outlet,start,ready,end) in enumerate(observed,1):
        if oid != node.get("object_id"):
            summary.update(status="off_checklist", divergence=dict(row=index, observed_object_id=oid,
                expected_object_id=node.get("object_id"),
                reason="after_conclusion" if node["kind"] == "conclusion" else "different_object"))
            break
        bounds = {s:tuple(Fraction(d[key]) for key in ("opening_s","product_read_s","reject_read_s"))
                  for s,d in node["time_bounds"].items()}
        mode = node.get("timing_observation")
        if mode != "total" and ready is None:
            raise ValueError(f"inspection log row {index} requires ready_s for source {node['source_id']!r}; use --resume-log to replan from the total")
        eligible = _survivors(bounds, start, ready, end, outlet, mode)
        work += end-start
        step = _step(index,oid,outlet,node["source_id"],start,ready,end,last,work,node["compatible_scenarios"],eligible,mode)
        step.update(node_before=node["node"],node_after=None,next_object_id=None)
        steps.append(step)
        last = end
        edges = [e for e in node["transitions"] if e["outlet"]==outlet]
        if not eligible:
            # Every timing branch for this outlet has the same material evidence.
            material = policy["nodes"][edges[0]["next_node"]-1]
            summary.update(status="outside_all_declared_scenarios", compatible_scenarios=[],
                           first_incompatible_step=index, possible_outcomes=material["possible_outcomes"])
            node = None
            break
        edge = next(e for e in edges if e["compatible_scenarios"]==eligible)
        node = policy["nodes"][edge["next_node"]-1]
        step.update(node_after=node["node"],next_object_id=node.get("object_id"))
    else:
        summary["status"] = "finished" if node["kind"] == "conclusion" else "prefix"
    summary.update(matched_steps=len(steps), unprocessed_rows=len(observed)-len(steps),
                   matched_work_s=str(work),matched_elapsed_s=str(last),matched_wait_s=str(last-work))
    if node is not None:
        remaining = Fraction(node["worst_remaining_s"])
        summary.update(next_node=node["node"],next_object_id=node.get("object_id"),
                       compatible_scenarios=node["compatible_scenarios"],possible_outcomes=node["possible_outcomes"])
        if summary["status"] != "off_checklist":
            summary.update(remaining_worst_s=str(remaining),projected_finish_active_s=str(work+remaining))
    if summary["possible_outcomes"] is not None and len(summary["possible_outcomes"]) == 1:
        summary["conclusion"], = summary["possible_outcomes"]
    if plan["time_limit_s"] is not None:
        limit = Fraction(plan["time_limit_s"])
        summary["remaining_allowance_s"] = str(limit-work)
        if summary["projected_finish_active_s"] is not None:
            summary["projected_within_limit"] = Fraction(summary["projected_finish_active_s"]) <= limit
        if summary["conclusion"] and summary["status"] != "off_checklist":
            summary.update(work_within_limit=work<=limit, elapsed_within_limit=last<=limit)
    return summary, steps


def resume_outlet_checks(truth, events, cfg, *, history, timing, opened_sources=(), reviewed=(),
                         max_checks=None, time_limit_s=None, policy_budget=None, ready_sources=None, capture_costs=None, capture_rule="adaptive",
                         armed_sources=(), max_captures=None, **options):
    """Replan from any independently recorded sequence, using session-wide check and active-time limits."""
    from .inspection import plan_outlet_checks
    if capture_costs is not None:
        if ready_sources is not None:
            raise ValueError("ready_sources and capture_costs define different protocols")
        from .capture_session import resume_capture
        return resume_capture(truth,events,cfg,history=history,timing=timing,capture_costs=capture_costs,
            capture_rule=capture_rule,armed_sources=armed_sources,max_captures=max_captures,opened_sources=opened_sources,
            reviewed=reviewed,max_checks=max_checks,time_limit_s=time_limit_s,policy_budget=policy_budget,**options)
    if capture_rule!="adaptive" or max_captures is not None or armed_sources:
        raise ValueError("capture configuration requires capture_costs")
    if timing is None:
        raise ValueError("resuming a review requires named whole-session timing scenarios")
    profile = _profile(timing)
    if not isinstance(profile, InspectionScenarios):
        raise ValueError("resuming a review requires named whole-session timing scenarios")
    ready_sources = validate_ready_sources(ready_sources, profile)
    if max_checks is not None and (type(max_checks) is not int or max_checks<0):
        raise ValueError("max_checks must be a nonnegative integer")
    if policy_budget is not None and (type(policy_budget) is not int or policy_budget<0):
        raise ValueError("policy_budget must be a nonnegative integer")
    deadline = _seconds(time_limit_s,"time_limit_s") if time_limit_s is not None else None
    truth = tuple(truth)
    if not truth or profile.run_id != truth[0].run_id:
        raise ValueError("the history, timing profile and passage cohort must belong to the same run")
    ids = {obj.id for obj in truth}
    if set(profile.reference.checks)-ids:
        raise ValueError("timing profile contains an unknown object ID")
    if isinstance(opened_sources,str):
        raise ValueError("opened_sources must be a collection of source IDs")
    initial = list(opened_sources)
    if any(not isinstance(s,str) or s not in profile.reference.open_s for s in initial) or len(set(initial))!=len(initial):
        raise ValueError("opened_sources contains an unknown or duplicate source ID")
    facts = {}
    for oid,outlet in (reviewed.items() if isinstance(reviewed,Mapping) else reviewed):
        if oid not in ids or oid in facts or outlet not in ("product","reject"):
            raise ValueError("reviewed checks require unique cohort IDs and product or reject")
        facts[oid] = outlet
    preconfirmed = dict(facts)
    active = set(initial)
    names = list(profile.profiles)
    last = work = Fraction(0)
    steps = []
    first_failure = None
    for index,(oid,outlet,start,ready,end) in enumerate(_observations(profile.run_id,history,ready_optional=ready_sources is not None),1):
        if oid not in ids or oid not in profile.reference.checks:
            raise ValueError(f"review history row {index} needs a cohort ID with a declared timing source")
        if oid in facts and facts[oid] != outlet:
            raise ValueError(f"review history row {index} contradicts the earlier identification of {oid!r}")
        facts[oid] = outlet
        source = profile.reference.checks[oid].source_id
        bounds = _bounds(profile.profiles,names,oid,source in active) if names else {}
        mode = None
        if ready_sources is not None:
            mode = "components" if source in ready_sources and ready is not None else "total"
        eligible = _survivors(bounds,start,ready,end,outlet,mode)
        if names and not eligible:
            first_failure = index
        work += end-start
        steps.append(_step(index,oid,outlet,source,start,ready,end,last,work,names,eligible,mode))
        active.add(source)
        names = eligible
        last = end
    checks_left = None if max_checks is None else max_checks-len(steps)
    allowance = None if deadline is None else deadline-work
    future_cap = None if checks_left is None else max(0,checks_left)
    shared = dict(reviewed=facts,max_checks=future_cap,**options)
    if names:
        raw = profile.describe()
        raw["scenarios"] = {s:raw["scenarios"][s] for s in names}
        result = plan_outlet_checks(truth,events,cfg,**shared,timing=raw,observe_times=True,policy_budget=policy_budget,
                                    ready_sources=ready_sources,opened_sources=active,time_limit_s=None if allowance is None else max(0,allowance))
    else:
        result = plan_outlet_checks(truth,events,cfg,**shared)
    material = result["root"]
    possible = material["possible_outcomes"] if material is not None else None
    done = possible is not None and len(possible)==1
    next_id = None
    remaining = result.get("minimum_worst_case_s")
    bound_kind = "optimal" if remaining is not None else None
    if names:
        policy = result["observed_policy"] or result["verified_observed_policy"]
        if policy:
            next_id = policy["nodes"][policy["root_node"]-1].get("object_id")
        if remaining is None and result["verified_worst_case_s"] is not None:
            remaining = result["verified_worst_case_s"]
            bound_kind = "verified"
    elif result["tree"]:
        next_id = result["tree"].get("object_id")
    if done:
        remaining = "0"
        bound_kind = "finished"
    projected = None if remaining is None else work+Fraction(remaining)
    verdict = None
    if deadline is not None:
        verdict = "undetermined"
        if work > deadline:
            verdict = "already_exceeded"
        elif projected is not None and projected <= deadline:
            verdict = "meets"
        elif projected is not None and bound_kind in ("finished","optimal"):
            verdict = "exceeds"
    result["plan_scope"] = "remaining_after_recorded_history"
    result["session"] = dict(run_id=profile.run_id, declared_profile=profile.describe(),
                             initial_open_sources=sorted(initial), preconfirmed=preconfirmed,
                             history_steps=steps, spent_checks=len(steps), confirmed_outlets=dict(sorted(facts.items())),
                             open_sources=sorted(active), compatible_scenarios=names, first_incompatible_step=first_failure,
                             timing_status="within_declared_scenarios" if names else "outside_all_declared_scenarios",
                             spent_active_s=str(work), spent_wait_s=str(last-work), elapsed_s=str(last),
                             session_max_checks=max_checks, checks_left=checks_left,
                             check_cap_already_exceeded=checks_left<0 if checks_left is not None else None,
                             session_time_limit_s=str(deadline) if deadline is not None else None,
                             remaining_allowance_s=str(allowance) if allowance is not None else None,
                             remaining_work_bound_s=remaining, bound_kind=bound_kind,
                             projected_finish_active_s=str(projected) if projected is not None else None,
                             session_time_verdict=verdict, next_object_id=next_id, possible_outcomes=possible,
                             conclusion=possible[0] if done else None)
    if ready_sources is not None:
        result["session"]["ready_sources"] = list(ready_sources)
    return result
