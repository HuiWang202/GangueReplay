"""Measured preparation, footage access and ready-event logging for optional capture policies."""
from collections.abc import Mapping
from fractions import Fraction

from .capture import CaptureCosts, capture_settings
from .inspection_log import _observations
from .inspection_time import _profile, _seconds, timed_settings
from .observed_policy import _bounds
from .observed_session import _survivors

CAPTURE_LOG_FIELDS = ("run_id","object_id","outlet","capture_mode","work_start_s","start_s","end_s","work_end_s")
CAPTURE_WITNESS_FIELDS = ("run_id","object_id","outlet","capture_mode","work_start_s","start_s","ready_s","end_s","work_end_s")
CAPTURE_FIELDS = ("step","object_id","outlet","source_id","capture_mode","timing_observation","work_start_s","start_s",
                  "ready_s","end_s","work_end_s","gap_s","setup_s","opening_s","reading_s","clip_s","record_s",
                  "work_s","cumulative_work_s","setup_bound_s","record_bound_s","overhead_overrun","compatible_after")


def witness_rows(plan, witness):
    clock = Fraction(0)
    for step in witness["steps"]:
        start = clock+Fraction(step["setup_s"])
        end = start+Fraction(step["clip_s"])
        finish = end+Fraction(step["record_s"])
        ready = start+Fraction(step["opening_s"]) if step["capture_mode"]=="components" else None
        yield dict(run_id=plan["run_id"],object_id=step["object_id"],outlet=step["outlet"],capture_mode=step["capture_mode"],
                   work_start_s=str(clock),start_s=str(start),ready_s=str(ready) if ready is not None else None,
                   end_s=str(end),work_end_s=str(finish))
        clock = finish


def _ledger(rows, profile, costs, opened, armed):
    rows = list(rows)
    observed = _observations(profile.run_id,rows,ready_optional=True)
    names = list(profile.profiles)
    opened,armed = set(opened),set(armed)
    last = work = Fraction(0)
    entries = []
    for i,(raw,(oid,outlet,start,ready,end)) in enumerate(zip(rows,observed),1):
        if oid not in profile.reference.checks:
            raise ValueError(f"capture row {i} has no declared footage source for {oid!r}")
        sid = profile.reference.checks[oid].source_id
        mode = raw["capture_mode"]
        if mode not in ("total","components"):
            raise ValueError(f"capture row {i} requires capture_mode total or components")
        begin,finish = (_seconds(raw[k],k) for k in ("work_start_s","work_end_s"))
        if not last<=begin<=start<=end<=finish:
            raise ValueError(f"capture row {i} has overlapping or out-of-order work timestamps")
        setup_bound,rec_bound = costs.charges(sid,armed,mode)
        setup,clip,rec = start-begin,end-start,finish-end
        visibility = "components" if mode=="components" and ready is not None else "total"
        bounds = _bounds(profile.profiles,names,oid,sid in opened) if names else {}
        names = _survivors(bounds,start,ready,end,outlet,visibility)
        effort = finish-begin
        work += effort
        entries.append(dict(step=i,object_id=oid,outlet=outlet,source_id=sid,capture_mode=mode,timing_observation=visibility,
                            work_start_s=str(begin),start_s=str(start),ready_s=str(ready) if ready is not None else None,
                            end_s=str(end),work_end_s=str(finish),gap_s=str(begin-last),setup_s=str(setup),
                            opening_s=str(ready-start) if visibility=="components" else None,
                            reading_s=str(end-ready) if visibility=="components" else None,clip_s=str(clip),record_s=str(rec),
                            work_s=str(effort),cumulative_work_s=str(work),setup_bound_s=str(setup_bound),record_bound_s=str(rec_bound),
                            overhead_overrun=setup>setup_bound or rec>rec_bound,compatible_after=list(names)))
        last = finish
        opened.add(sid)
        if mode=="components":
            armed.add(sid)
    return entries,opened,armed


def _totals(steps):
    def total(field):
        return sum((Fraction(s[field]) for s in steps),Fraction(0))
    return dict(checks=len(steps),captures=sum(s["capture_mode"]=="components" for s in steps),
                active_s=str(total("work_s")),setup_s=str(total("setup_s")),clip_s=str(total("clip_s")),
                record_s=str(total("record_s")),waiting_s=str(total("gap_s")),
                elapsed_s=steps[-1]["work_end_s"] if steps else "0",
                first_overhead_overrun=next((s["step"] for s in steps if s["overhead_overrun"]),None),
                first_incompatible_step=next((s["step"] for s in steps if not s["compatible_after"]),None),
                missed_markers=sum(s["capture_mode"]=="components" and s["ready_s"] is None for s in steps))


def _time_verdict(deadline, spent, projected, exact, conditional):
    if deadline is None:
        return None
    if spent>deadline:
        return "already_exceeded"
    if projected is None:
        return "undetermined"
    if projected<=deadline:
        return "conditional_meets" if conditional else "meets"
    if exact:
        return "conditional_exceeds" if conditional else "exceeds"
    return "undetermined"


def audit_capture_log(plan, rows):
    profile = _profile(plan["time_profile"])
    costs = CaptureCosts(plan["capture_costs"],profile)
    entries,_,_ = _ledger(rows,profile,costs,plan["initially_open_sources"],plan["initially_armed_sources"])
    policy = plan["observed_policy"] or plan["verified_observed_policy"]
    node = policy["nodes"][0] if policy else None
    used = []
    missing = divergence = None
    possible = None
    status = "no_checklist"
    if policy:
        for step in entries:
            if step["object_id"]!=node.get("object_id") or step["capture_mode"]!=node.get("timing_observation"):
                divergence = dict(row=step["step"],expected_id=node.get("object_id"),expected_mode=node.get("timing_observation"),
                                  observed_id=step["object_id"],observed_mode=step["capture_mode"])
                status = "off_checklist"
                break
            used.append(step)
            edges = [e for e in node["transitions"] if e["outlet"]==step["outlet"]]
            if not step["compatible_after"] or step["capture_mode"]!=step["timing_observation"]:
                possible = policy["nodes"][edges[0]["next_node"]-1]["possible_outcomes"]
                status = "outside_all_declared_scenarios" if not step["compatible_after"] else "missing_ready"
                missing = step["step"] if step["ready_s"] is None and step["capture_mode"]=="components" else None
                node = None
                break
            edge = next(e for e in edges if e["compatible_scenarios"]==step["compatible_after"])
            node = policy["nodes"][edge["next_node"]-1]
        else:
            status = "finished" if node["kind"]=="conclusion" else "prefix"
        if node is not None:
            possible = node["possible_outcomes"]
    totals = _totals(used)
    spent = Fraction(totals["active_s"])
    conclusion = possible[0] if possible is not None and len(possible)==1 else None
    remaining = node["worst_remaining_s"] if node and divergence is None else None
    if conclusion and divergence is None:
        remaining = "0"
    projected = spent+Fraction(remaining) if remaining is not None else None
    deadline = None if plan["time_limit_s"] is None else Fraction(plan["time_limit_s"])
    conditional = totals["first_overhead_overrun"] is not None and conclusion is None
    verdict = _time_verdict(deadline,spent,projected,status=="finished" or plan["observed_policy"] is not None,conditional)
    return dict(run_id=profile.run_id,status=status,matched_steps=len(used),unprocessed_rows=len(entries)-len(used),
                next_object_id=node.get("object_id") if node else None,next_mode=node.get("timing_observation") if node else None,
                compatible_scenarios=used[-1]["compatible_after"] if used else list(profile.profiles),
                possible_outcomes=possible,conclusion=conclusion,divergence=divergence,missing_ready_step=missing,
                remaining_worst_s=remaining,projected_finish_active_s=str(projected) if projected is not None else None,
                time_limit_s=plan["time_limit_s"],time_verdict=verdict,**totals),used


def resume_capture(truth,events,cfg,*,history,timing,capture_costs,capture_rule,armed_sources,max_captures,
                   opened_sources,reviewed,max_checks,time_limit_s,policy_budget,**options):
    from .inspection import plan_outlet_checks
    truth = tuple(truth)
    if not truth:
        raise ValueError("a capture session requires a nonempty cohort")
    if max_checks is not None and (type(max_checks) is not int or max_checks<0):
        raise ValueError("max_checks must be a nonnegative integer")
    if policy_budget is not None and (type(policy_budget) is not int or policy_budget<0):
        raise ValueError("policy_budget must be a nonnegative integer")
    ids = {x.id for x in truth}
    profile,initial_open,deadline,_ = timed_settings(timing,ids,truth[0].run_id,opened_sources,time_limit_s,max_checks)
    costs,initial_armed = capture_settings(capture_costs,profile,capture_rule,armed_sources,max_captures)
    steps,opened,armed = _ledger(history,profile,costs,initial_open,initial_armed)
    facts = {}
    for oid,outlet in (reviewed.items() if isinstance(reviewed,Mapping) else reviewed):
        if oid not in ids or oid in facts or outlet not in ("product","reject"):
            raise ValueError("reviewed checks require unique cohort IDs and product or reject")
        facts[oid] = outlet
    for step in steps:
        oid,outlet = step["object_id"],step["outlet"]
        if oid in facts and facts[oid]!=outlet:
            raise ValueError(f"capture row {step['step']} contradicts the earlier identification of {oid!r}")
        facts[oid] = outlet
    totals = _totals(steps)
    spent = Fraction(totals["active_s"])
    allowance = None if deadline is None else deadline-spent
    left = None if max_checks is None else max_checks-totals["checks"]
    marks = None if max_captures is None else max_captures-totals["captures"]
    shared = dict(reviewed=facts,max_checks=None if left is None else max(0,left),**options)
    names = steps[-1]["compatible_after"] if steps else list(profile.profiles)
    if names:
        raw = profile.describe()
        raw["scenarios"] = {s:raw["scenarios"][s] for s in names}
        answer = plan_outlet_checks(truth,events,cfg, timing=raw, capture_costs=costs.describe(),capture_rule=capture_rule,
                                    opened_sources=opened,armed_sources=armed,max_captures=None if marks is None else max(0,marks),
                                    time_limit_s=None if allowance is None else max(0,allowance),policy_budget=policy_budget,**shared)
        graph = answer["observed_policy"] or answer["verified_observed_policy"]
        root = graph["nodes"][0] if graph else {}
    else:
        answer = plan_outlet_checks(truth,events,cfg,**shared)
        root = answer.get("tree") or {}
    possible = answer["root"]["possible_outcomes"] if answer["root"] else None
    conclusion = possible[0] if possible is not None and len(possible)==1 else None
    remaining = "0" if conclusion else answer.get("minimum_worst_case_s")
    exact = remaining is not None
    if remaining is None:
        remaining = answer.get("verified_worst_case_s")
    projected = None if remaining is None else spent+Fraction(remaining)
    conditional = totals["first_overhead_overrun"] is not None and conclusion is None
    answer["plan_scope"] = "remaining_after_recorded_history"
    answer["capture_session"] = dict(run_id=profile.run_id,capture_rule=capture_rule,capture_costs=costs.describe(),history_steps=steps,
        per_session_time_limit_s=None if deadline is None else str(deadline),per_session_check_cap=max_checks,per_session_capture_cap=max_captures,
        confirmed_outlets=dict(sorted(facts.items())),initially_open_sources=sorted(initial_open),initially_armed_sources=sorted(initial_armed),
        currently_open_sources=sorted(opened),currently_armed_sources=sorted(armed),compatible_scenarios=names,checks_left=left,captures_left=marks,
        cap_already_exceeded=bool((left is not None and left<0) or (marks is not None and marks<0)),
        remaining_allowance_s=None if allowance is None else str(allowance),remaining_worst_s=remaining,
        bound_kind=("finished" if conclusion else "optimal" if exact else "verified" if remaining is not None else None),
        projected_finish_active_s=str(projected) if projected is not None else None,
        time_verdict=_time_verdict(deadline,spent,projected,exact,conditional), next_object_id=root.get("object_id"),
        next_mode=root.get("timing_observation"),possible_outcomes=possible,conclusion=conclusion,**totals)
    return answer
