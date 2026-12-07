"""Outlet checklists that can stop with a bounded composition range at a wall-clock deadline."""
from fractions import Fraction
from functools import lru_cache

from .balance import DEFAULT_BUDGET
from .inspection import DEFAULT_PLAN_BUDGET, _condition_material, _inputs, _limit
from .inspection_log import _observations
from .inspection_time import OUTLETS, InspectionScenarios, _StopSearch, _child, _seconds, timed_settings
from .outlets import _event_ledger
from .priority import (DEFAULT_FRONTIER_BUDGET, OUTCOMES, ZERO, ReviewPriorities, _Choice,
                       by_name, priority_report, priority_search)

DEFAULT_DEADLINE_STATES = 50_000
HISTORY_FIELDS = ("run_id", "object_id", "outlet", "start_s", "end_s")


def _prefix(rows, run_id, models, initially_open, wait, known):
    """An old paid log and an ordinary start/end log share the same elapsed time base."""
    rows = list(rows)
    records = _observations(run_id, rows, ready_optional=True)
    facts = dict(known)
    opened = set(initially_open)
    survivors = list(models)
    ref = next(iter(models.values()))
    previous = work = waiting = Fraction(0)
    wait_overruns, steps = [], []
    for index, (raw, (oid, outlet, start, ready, end)) in enumerate(zip(rows, records), 1):
        if oid not in ref.checks:
            raise ValueError(f"history row {index} has no timed check for {oid!r}")
        if oid in facts and facts[oid] != outlet:
            raise ValueError(f"history row {index} conflicts with a confirmed outlet for {oid!r}")
        has_outer = ('work_start_s' in raw, 'work_end_s' in raw)
        if has_outer[0] != has_outer[1]:
            raise ValueError("history requires both outer work timestamps when either column is present")
        begin, finish = (_seconds(raw[k], k) for k in ("work_start_s", "work_end_s")) if has_outer[0] else (start, end)
        if not previous <= begin <= start <= end <= finish:
            raise ValueError(f"history row {index} has overlapping or out-of-order work timestamps")
        sid = ref.checks[oid].source_id
        visible_ready = ready if raw.get('capture_mode', 'components') == 'components' else None
        if raw.get('capture_mode', 'total') not in ('total', 'components'):
            raise ValueError(f"history row {index} has an invalid capture mode")
        def compatible(name):
            model = models[name]
            opening = 0 if sid in opened else model.open_s[sid]
            reading = getattr(model.checks[oid], outlet + '_s')
            if visible_ready is None:
                return end-start <= opening+reading
            return visible_ready-start <= opening and end-visible_ready <= reading
        survivors = [name for name in survivors if compatible(name)]
        gap = begin-previous
        if gap > wait:
            wait_overruns.append(index)
        waiting += gap
        work += finish-begin
        facts[oid] = outlet
        opened.add(sid)
        previous = finish
        steps.append(dict(step=index, object_id=oid, outlet=outlet, source_id=sid,
                          gap_s=str(gap), work_s=str(finish-begin), clip_s=str(end-start),
                          end_elapsed_s=str(finish), compatible_scenarios=list(survivors)))
    return facts, opened, survivors, dict(steps=steps, active_s=str(work), waiting_s=str(waiting),
            end_elapsed_s=str(previous), past_wait_overrun_steps=wait_overruns,
            first_outside_step=next((r['step'] for r in steps if not r['compatible_scenarios']), None))


def plan_deadline_checks(truth, events, cfg, *, limit, timing, deadline_s, wait_s=0, history=(), as_of_s=None,
                         reviewed=(), eligible_ids=None, opened_sources=(), max_checks=None,
                         weighing=None, scale_offset=None, plan_budget=DEFAULT_PLAN_BUDGET,
                         balance_budget=DEFAULT_BUDGET, policy_budget=DEFAULT_DEADLINE_STATES,
                         priorities=None, search_until_s=None, frontier_budget=None):
    """Maximize the number of feasible routings classified by a hard session deadline.

    Future actions depend on observed outlets. A new check must fit for both outlets
    under every surviving whole-session timing profile. The per-check waiting bound
    includes the first check. Past work and waiting enter at their measured times.
    A priorities mapping adds weights and minimum coverage for each material outcome.
    An optional search horizon evaluates future feasibility without moving the cutoff.
    """
    for label, value in (('plan_budget', plan_budget), ('balance_budget', balance_budget), ('policy_budget', policy_budget)):
        if type(value) is not int or value < 0:
            raise ValueError(f"{label} must be a nonnegative integer")
    if max_checks is not None and (type(max_checks) is not int or max_checks < 0):
        raise ValueError("max_checks must be a nonnegative integer")
    if priorities is None and (search_until_s is not None or frontier_budget is not None):
        raise ValueError("search_until_s and frontier_budget require priorities")
    if frontier_budget is not None and (type(frontier_budget) is not int or frontier_budget < 0):
        raise ValueError("frontier_budget must be a nonnegative integer")
    limit, wait = _limit(limit), _seconds(wait_s, 'wait_s')
    deadline = _seconds(deadline_s, 'deadline_s')
    horizon = deadline if search_until_s is None else _seconds(search_until_s,'search_until_s')
    if horizon < deadline:
        raise ValueError("search_until_s must be at or after the requested deadline")
    truth, objects, _, meta = _event_ledger(truth, events, cfg)
    if not truth or timing is None:
        raise ValueError("deadline planning requires a nonempty cohort and a timing profile")
    legal, supplied = _inputs(objects, eligible_ids, reviewed)
    run_id = meta['run_id']
    rules = ReviewPriorities.from_mapping(priorities,run_id) if priorities is not None else None
    profile, initially_open, _, _ = timed_settings(timing, {o.id for o in truth}, run_id, opened_sources, None, max_checks)
    models = profile.profiles if isinstance(profile, InspectionScenarios) else {'fixed': profile}
    ref = next(iter(models.values()))
    known, open_at_start, names, past = _prefix(history, run_id, models, initially_open, wait, supplied)
    end = Fraction(past['end_elapsed_s'])
    now = end if as_of_s is None else _seconds(as_of_s, 'as_of_s')
    if now < end:
        raise ValueError("as_of_s precedes the end of the recorded work")
    past.update(as_of_s=str(now), idle_after_history_s=str(now-end), confirmed_outlets=dict(sorted(known.items())),
                open_sources=sorted(open_at_start), compatible_scenarios=list(names))
    count_left = None if max_checks is None else max_checks-len(past['steps'])
    result = dict(run_id=run_id, metric='product_target_mass_share', comparison='<=', limit=str(limit),
                  target_labels=list(cfg.target_labels), deadline_s=str(deadline), per_check_wait_bound_s=str(wait),
                  max_checks=max_checks, checks_left=count_left, history=past, time_profile=profile.describe(),
                  eligible_ids=list(legal), initially_open_sources=sorted(initially_open), root=None, root_node=None,
                  assignments=None, certified_assignments=None, deferred_assignments=None, coverage_upper_bound=None,
                  coverage_optimal=False, search_complete=False, worst_finish_elapsed_s=None, nodes=[],
                  status=None, detail=None, material_states=0, policy_states=0)
    if rules is not None:
        frontier_budget = DEFAULT_FRONTIER_BUDGET if frontier_budget is None else frontier_budget
        result.update(frontier_pairs=0, frontier_budget=frontier_budget,
            priority_review=dict(configuration=rules.describe(), searched_until_s=str(horizon),
                selected_policy_id=None, requirements_status='not_evaluated', score=None, score_upper_bound=None,
                score_optimal=False, frontier_complete=False, policies=[], earliest_witness_s=None,
                earliest_policy_id=None, earliest_proven=False, extra_time_for_witness_s=None,
                above_weight_ranges=[], sensitivity_scope='not_evaluated',
                requirements_within_horizon=None))
    for row in objects:
        oid, observed = row['object_id'], row['outlet_status']
        if oid in known and observed in OUTLETS and known[oid] != observed:
            result.update(status='infeasible', detail=dict(reason='review_contradicts_identified_outlet', object_id=oid))
            return result

    @lru_cache(None)
    def material(facts):
        if result['material_states'] >= plan_budget:
            raise _StopSearch('plan_budget_exhausted', dict(hypothetical_checks=dict(facts)))
        result['material_states'] += 1
        return _condition_material(truth, objects, legal, known, weighing, scale_offset, balance_budget, limit, facts)

    def finishing(facts):
        # For a given set of outlet facts, opening each distinct source once,
        # reading each piece once and one queue wait per check do not depend on order.
        sources = {ref.checks[i].source_id for i, _ in facts} - open_at_start
        base = now + len(facts)*wait
        values = {}
        for name in names:
            model = models[name]
            readings = sum(getattr(model.checks[i], out + '_s') for i, out in facts)
            values[name] = base + sum(model.open_s[s] for s in sources) + readings
        return values

    @lru_cache(None)
    def options(facts):
        _, available, _ = material(facts)
        at = finishing(facts)
        opened = open_at_start | {ref.checks[i].source_id for i,_ in facts}
        candidates = {}
        for oid in available:
            if oid not in ref.checks:
                continue
            sid = ref.checks[oid].source_id
            candidates[oid] = max(at[name] + wait + (0 if sid in opened else models[name].open_s[sid])
                                  + max(models[name].checks[oid].product_s, models[name].checks[oid].reject_s)
                                  for name in names)
        return candidates

    interrupted = None

    def state(facts, cutoff):
        evidence, _, certificate = material(facts)
        finish = max(finishing(facts).values(), default=now)
        labels = evidence['possible_outcomes']
        if len(labels) == 1:
            n = evidence['feasible_assignments']
            counts = tuple(n if k==labels[0] else 0 for k in OUTCOMES) if rules else None
            return _Choice(n,finish,0,'classify',counts=counts), ()
        feasible = ()
        if not names:
            reason = 'no_compatible_timing_scenario'
        elif certificate:
            reason = certificate['reason']
        elif count_left is not None and len(facts) >= count_left:
            reason = 'check_allowance_used'
        else:
            costs = options(facts)
            feasible = tuple(oid for oid in costs if costs[oid] <= cutoff)
            reason = ('no_additional_classification' if feasible else
                      'no_whole_check_fits' if costs else 'no_timed_eligible_check')
        return _Choice(0,finish,0,'defer',reason=reason,counts=ZERO if rules else None), feasible

    @lru_cache(None)
    def solve(facts):
        nonlocal interrupted
        best, feasible = state(facts,deadline)
        if not feasible:
            return best
        finish = best.finish
        if result['policy_states'] >= policy_budget:
            interrupted = _StopSearch('policy_budget_exhausted', dict(hypothetical_checks=dict(facts)))
        if interrupted:
            return _Choice(0, finish, 0, 'defer', reason='search_incomplete')
        result['policy_states'] += 1
        for oid in feasible:
            try:
                branches = tuple(solve(_child(facts, oid, out)) for out in OUTLETS)
            except _StopSearch as stop:
                interrupted = stop
                break
            covered = sum(b.covered for b in branches)
            last = max(b.finish for b in branches)
            depth = 1+max(b.depth for b in branches)
            if (covered, -last, -depth) > (best.covered, -best.finish, -best.depth):
                best = _Choice(covered, last, depth, 'inspect', oid, branches)
            if interrupted:
                break
        if interrupted and best.kind == 'defer':
            return _Choice(0, finish, 0, 'defer', reason='search_incomplete')
        return best

    def export(choice, facts, nodes, cutoff=deadline):
        evidence, available, cert = material(facts)
        index = len(nodes)+1
        bound = finishing(facts)
        n = dict(node=index, kind=choice.kind, checked=dict(facts), **evidence,
                 certified_below_node=choice.covered, finish_by_s={k:str(v) for k,v in bound.items()},
                 worst_terminal_elapsed_s=str(choice.finish), object_id=choice.candidate, reason=choice.reason,
                 branches={}, checkable_ids=list(available), earliest_safe_next_finish_s=None,
                 extra_s_to_start_one_check=None, earliest_check_ids=[], mass_check=None)
        if rules is not None:
            n.update(certified_by_outcome=by_name(choice.counts),priority_score=str(rules.score(choice.counts)))
        nodes.append(n)
        if choice.kind == 'inspect':
            for outlet, sub in zip(OUTLETS, choice.branches):
                n['branches'][outlet] = export(sub, _child(facts, choice.candidate, outlet), nodes, cutoff)
        elif choice.kind == 'defer':
            if rules is not None:
                stopped, affordable = state(facts,cutoff)
                n['reason'] = ('search_incomplete' if choice.reason=='search_incomplete' else 'stop_on_selected_policy') if affordable else stopped.reason
            n['mass_check'] = cert.get('sufficient_mass_check') if cert else None
            if names and (count_left is None or len(facts) < count_left):
                costs = options(facts)
                if costs:
                    earliest = min(costs.values())
                    n.update(earliest_safe_next_finish_s=str(earliest), earliest_check_ids=sorted(i for i,v in costs.items() if v == earliest),
                             extra_s_to_start_one_check=str(max(Fraction(0), earliest-cutoff)))
        return index

    try:
        root, _, _ = material(())
        total = root['feasible_assignments']
        result.update(root=root, assignments=total)
        if now > deadline:
            result.update(status='deadline_passed', detail=dict(reason='deadline_precedes_replanning_time',
                          elapsed_past_deadline_s=str(now-deadline)))
            return result
        if count_left is not None and count_left < 0:
            result.update(status='check_cap_already_exceeded', detail=dict(excess_checks=-count_left))
            return result
        valid_model = bool(names) or len(root['possible_outcomes']) == 1
        if rules is not None:
            choices, stopped = priority_search(state,horizon,result,policy_budget,frontier_budget)
            selected = priority_report(choices,rules,deadline,stopped is None,valid_model,result,export)
            if stopped:
                result.update(status=stopped.status,detail=stopped.detail)
            elif not valid_model:
                result['status'] = 'no_compatible_timing_scenario'
            elif selected is None:
                result['status'] = 'priority_requirements_infeasible'
            else:
                result['status'] = ('all_classified' if selected.covered==total else
                                    'partly_classified' if selected.covered else 'none_classified')
            return result
        choice = solve(())
        covered = choice.covered
        result['root_node'] = export(choice, (), result['nodes'])
        complete = interrupted is None
        result.update(certified_assignments=covered, deferred_assignments=total-covered,
                      worst_finish_elapsed_s=str(choice.finish), search_complete=complete and valid_model,
                      coverage_upper_bound=covered if complete and valid_model else total,
                      coverage_optimal=valid_model and (complete or covered==total))
        if interrupted:
            result.update(status=interrupted.status, detail=interrupted.detail)
        elif not valid_model:
            result['status'] = 'no_compatible_timing_scenario'
        else:
            result['status'] = 'all_classified' if covered == total else 'partly_classified' if covered else 'none_classified'
    except _StopSearch as stop:
        result.update(status=stop.status, detail=stop.detail)
    finally:
        solve.cache_clear()
        options.cache_clear()
        material.cache_clear()
    return result
