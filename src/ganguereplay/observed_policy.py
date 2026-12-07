"""Exact minimax inspection decisions after observing the outlet and two component durations."""
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from itertools import product

from .inspection_time import OUTLETS, InspectionScenarios, _StopSearch, _child, _scalar_frontier, material_layers
from .scenario_plan import scenario_frontier

DEFAULT_POLICY_BUDGET = 200_000


def observed_metadata(profile, budget):
    if not isinstance(profile, InspectionScenarios):
        raise ValueError("observing durations requires named whole-session timing scenarios")
    return dict(timing_model="observed_session_scenarios", policy_budget=budget,
                policy_work=dict(subproblems=0, timing_corners=0), observed_policy=None,
                verified_observed_policy=None, information_comparison=None, material_complete_through_checks=None)


def validate_ready_sources(values, profile):
    """None preserves the original all-component observation protocol."""
    if values is None:
        return None
    if isinstance(values, (str, bytes)):
        raise ValueError("ready_sources must contain unique declared source IDs")
    sources = tuple(values)
    if any(not isinstance(s, str) or s not in profile.reference.open_s for s in sources) or len(set(sources)) != len(sources):
        raise ValueError("ready_sources must contain unique declared source IDs")
    return tuple(sorted(sources))


@dataclass(frozen=True)
class _Observation:
    survivors: tuple
    seconds: Fraction
    opening: Fraction | None = None
    reading: Fraction | None = None


@dataclass(frozen=True)
class _Step:
    seconds: Fraction
    depth: int = 0
    oid: str | None = None
    branches: tuple = ()
    mode: str | None = None
    marks: int = 0
    setup: Fraction = Fraction(0)
    record: Fraction = Fraction(0)


_END = _Step(Fraction(0))


def _bounds(profiles, names, oid, is_open):
    source = profiles[names[0]].checks[oid].source_id
    return {s:(Fraction(0) if is_open else profiles[s].open_s[source],
               profiles[s].checks[oid].product_s, profiles[s].checks[oid].reject_s) for s in names}


def _export(root, layers, opened, scenarios, initial_names, ready_sources, costs, initial_armed, mark_cap):
    """Breadth-first graph. A state reached by different histories is stored once."""
    queue = []
    ids = {}
    def register(decision, facts, names, armed, left):
        key = facts, names, id(decision), armed, left
        if key not in ids:
            ids[key] = len(queue)+1
            queue.append((decision, facts, names, armed, left))
        return ids[key]
    register(root, (), initial_names, initial_armed, mark_cap)
    nodes = []
    for index, (choice, facts, names, armed, left) in enumerate(queue, 1):
        active = opened.union(scenarios.reference.checks[oid].source_id for oid,_ in facts)
        evidence = layers[len(facts)][facts][0]
        node = dict(node=index, kind="conclusion" if choice.oid is None else "inspect", **evidence,
                    reviewed_here=dict(facts), compatible_scenarios=list(names), open_sources=sorted(active),
                    worst_remaining_s=str(choice.seconds), max_remaining_checks=choice.depth)
        if costs is not None:
            node.update(armed_sources=sorted(armed), captures_left=left, max_remaining_captures=choice.marks)
        nodes.append(node)
        if choice.oid is None:
            continue
        sid = scenarios.reference.checks[choice.oid].source_id
        bounds = _bounds(scenarios.profiles, names, choice.oid, sid in active)
        node.update(object_id=choice.oid, source_id=sid,
                    time_bounds={s:dict(opening_s=str(u), product_read_s=str(p), reject_read_s=str(r))
                                 for s,(u,p,r) in bounds.items()}, transitions=[])
        if ready_sources is not None or costs is not None:
            node["timing_observation"] = choice.mode
        following, available_marks = armed, left
        if costs is not None:
            node.update(setup_bound_s=str(choice.setup),record_bound_s=str(choice.record))
            if choice.mode=="components":
                following = armed | {sid}
                available_marks = None if left is None else left-1
        for outlet, obs, sub in choice.branches:
            dest = register(sub, _child(facts, choice.oid, outlet), obs.survivors, following, available_marks)
            step = obs.seconds+choice.setup+choice.record
            edge = dict(outlet=outlet, compatible_scenarios=list(obs.survivors),
                        max_opening_s=str(obs.opening) if obs.opening is not None else None,
                        max_reading_s=str(obs.reading) if obs.reading is not None else None,
                        max_step_s=str(step), next_node=dest, worst_within_class_s=str(step+sub.seconds))
            if costs is not None:
                edge["max_clip_s"] = str(obs.seconds)
            node["transitions"].append(edge)
    # An attaining stopwatch trace also proves that one fixed scenario can
    # support the complete path. Each selected class retains a nested nonempty set.
    node = nodes[0]
    witness = []
    while node["kind"] == "inspect":
        edge = max(node["transitions"], key=lambda e:Fraction(e["worst_within_class_s"]))
        item = dict(object_id=node["object_id"], outlet=edge["outlet"])
        if node.get("timing_observation") == "total":
            item["clip_s" if costs is not None else "active_s"] = edge.get("max_clip_s",edge["max_step_s"])
        else:
            item.update(opening_s=edge["max_opening_s"], reading_s=edge["max_reading_s"])
        if costs is not None:
            item.update(capture_mode=node["timing_observation"],setup_s=node["setup_bound_s"],
                        record_s=node["record_bound_s"],clip_s=edge["max_clip_s"])
        witness.append(item)
        node = nodes[edge["next_node"]-1]
    worst = dict(steps=witness, active_s=str(root.seconds), compatible_scenarios=node["compatible_scenarios"],
                 conclusion=node["possible_outcomes"][0])
    if ready_sources is not None or costs is not None:
        name = node["compatible_scenarios"][0]
        profile = scenarios.profiles[name]
        sources = set(opened)
        physical = []
        for item in witness:
            oid = item["object_id"]
            sid = profile.checks[oid].source_id
            if "opening_s" not in item:
                total = Fraction(item["clip_s"] if costs is not None else item["active_s"])
                opening = min(Fraction(0) if sid in sources else profile.open_s[sid], total)
                reading = total-opening
            else:
                opening, reading = item["opening_s"], item["reading_s"]
            physical.append(dict(object_id=oid, outlet=item["outlet"], opening_s=str(opening), reading_s=str(reading)))
            if costs is not None:
                physical[-1].update(setup_s=item["setup_s"],record_s=item["record_s"])
            sources.add(sid)
        worst["one_feasible_realization"] = dict(scenario=name, steps=physical)
    return dict(root_node=1, nodes=nodes, worst_case_witness=worst)


def solve_observed(condition, root, result, scenarios, opened, deadline, max_checks, ready_sources=None,
                   costs=None, rule=None, initial_armed=frozenset(), mark_cap=None):
    layers, material_stop, covered = material_layers(condition, root, scenarios, max_checks)
    result["material_complete_through_checks"] = covered
    names = tuple(scenarios.profiles)
    counts = result["policy_work"]
    def charge(kind):
        if counts["subproblems"] + counts["timing_corners"] >= result["policy_budget"]:
            raise _StopSearch("policy_budget_exhausted", dict(resource="observation-dependent policy search"))
        counts[kind] += 1

    @lru_cache(None)
    def classes(oid, is_open, active_names, outlet, mode):
        bounds = _bounds(scenarios.profiles, active_names, oid, is_open)
        k = 1 if outlet == "product" else 2
        if mode == "total":
            # The projected feasible interval in a fixed condition is [0, U+V].
            limits = {s:b[0]+b[k] for s,b in bounds.items()}
            records = []
            for total in sorted(set(limits.values())):
                charge("timing_corners")
                group = tuple(s for s,cap in limits.items() if total <= cap)
                records.append(_Observation(group, total))
            return tuple(records)
        us = sorted({b[0] for b in bounds.values()})
        vs = sorted({b[k] for b in bounds.values()})
        corners = {}
        for u,v in product(us,vs):
            charge("timing_corners")
            survivors = tuple(s for s,b in bounds.items() if u <= b[0] and v <= b[k])
            if survivors and (survivors not in corners or u+v > sum(corners[survivors])):
                corners[survivors] = (u,v)
        return tuple(_Observation(group, u+v, u, v) for group,(u,v) in sorted(corners.items()))

    def modes(sid, is_open, active_names, left):
        if costs is None:
            return ("components",) if ready_sources is None or sid in ready_sources else ("total",)
        if sid not in costs.terms or rule=="never":
            return ("total",)
        if rule=="always":
            return ("components",) if left!=0 else ()
        # With an open clip the start equals the ready time. With one condition a
        # split cannot eliminate a condition. Skipping it also saves a capture.
        if left==0 or is_open or len(active_names)==1:
            return ("total",)
        return ("total","components")

    @lru_cache(None)
    def within(facts, active_names, cap, armed, left):
        evidence, available, _ = layers[len(facts)][facts]
        if len(evidence["possible_outcomes"]) == 1:
            return _END
        if cap == 0:
            return None
        charge("subproblems")
        active_sources = opened.union(scenarios.reference.checks[i].source_id for i,_ in facts)
        best, best_key = None, None
        for oid in available:
            sid = scenarios.reference.checks[oid].source_id
            for mode in modes(sid, sid in active_sources, active_names, left):
                bought = costs is not None and mode=="components"
                setup,record = costs.charges(sid,armed,mode) if costs is not None else (0,0)
                after_armed = armed | {sid} if bought else armed
                after_marks = left-1 if bought and left is not None else left
                edges = []
                valid = True
                for outlet in OUTLETS:
                    afterwards = _child(facts, oid, outlet)
                    for obs in classes(oid, sid in active_sources, active_names, outlet, mode):
                        sub = within(afterwards, obs.survivors, cap-1, after_armed, after_marks)
                        if sub is None:
                            valid = False
                            break
                        edges.append((outlet,obs,sub))
                    if not valid:
                        break
                if valid:
                    value = setup+record+max(obs.seconds+sub.seconds for _,obs,sub in edges)
                    depth = 1+max(sub.depth for _,_,sub in edges)
                    marks = int(bought)+max(sub.marks for _,_,sub in edges)
                    key = (value,depth,marks,oid,bought)
                    if best_key is None or key < best_key:
                        best = _Step(value,depth,oid,tuple(edges),mode,marks,setup,record)
                        best_key = key
        return best

    frontier = []
    completed = 0
    stop = material_stop
    try:
        for cap in range(covered+1):
            try:
                choice = within((),names,cap,initial_armed,mark_cap)
            except _StopSearch as exc:
                stop = exc
                break
            completed = cap
            if choice is not None and (not frontier or choice.seconds < frontier[-1].seconds):
                frontier.append(choice)
            if choice is _END:
                completed = covered
                break
        result["frontier_complete_through_checks"] = completed
        result["time_frontier"] = [dict(worst_case_checks=x.depth,worst_case_s=str(x.seconds),first_object_id=x.oid)
                                   for x in frontier]
        if frontier:
            chosen = frontier[-1]
            policy = _export(chosen, layers, opened, scenarios, names, ready_sources, costs, initial_armed, mark_cap)
            result["minimum_worst_case_checks"] = frontier[0].depth
            if costs is None:
                same_layers = layers[:completed+1]
                common = scenario_frontier(same_layers,opened,scenarios)[-1]
                known = {s:_scalar_frontier(same_layers,opened,p)[-1].seconds for s,p in scenarios.profiles.items()}
                lower = max(known.values())
                result.update(information_comparison=dict(through_checks=completed,
                                  known_scenario_optima_s={s:str(cost) for s,cost in known.items()},
                                  advance_information_lower_bound_s=str(lower), outlet_only_worst_s=str(common.seconds),
                                  outlet_only_first_id=common.oid, observed_times_worst_s=str(chosen.seconds),
                                  observed_times_first_id=chosen.oid, time_saved_s=str(common.seconds-chosen.seconds),
                                  remaining_information_gap_s=str(chosen.seconds-lower)))
            if stop:
                result.update(verified_observed_policy=policy,verified_worst_case_s=str(chosen.seconds))
                if deadline is not None and chosen.seconds <= deadline:
                    result["time_limit_verdict"] = "met_by_verified_plan"
            else:
                result.update(status="decided" if chosen.oid is None else "plan_found",
                              observed_policy=policy, minimum_worst_case_s=str(chosen.seconds),
                              selected_worst_case_checks=chosen.depth)
                if deadline is not None:
                    result.update(time_margin_s=str(deadline-chosen.seconds),
                                  time_limit_verdict="meets" if chosen.seconds<=deadline else "exceeds")
        elif stop is None:
            result["status"] = "no_plan_within_review_caps" if costs is not None and mark_cap is not None else "no_plan_within_check_cap"
            if deadline is not None:
                result["time_limit_verdict"] = result["status"]
        if stop:
            result.update(status=stop.status,detail=stop.detail)
    finally:
        within.cache_clear()
        classes.cache_clear()
