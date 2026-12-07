"""Certified bin assignments by outcome and earliest feasible review time."""
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from itertools import product

from .inspection_time import OUTLETS, _StopSearch, _child, _name, _timing_file

OUTCOMES = ('above_limit', 'at_or_below_limit', 'empty_product')
DEFAULT_FRONTIER_BUDGET = 200_000
ZERO = (0, 0, 0)


def by_name(counts):
    return dict(zip(OUTCOMES, counts))


def read_priorities(path):
    """Read the exact JSON numbers and reject duplicate keys."""
    return _timing_file(path)


@dataclass(frozen=True)
class ReviewPriorities:
    run_id: str
    source: str
    weights: tuple
    minimum: tuple

    @classmethod
    def from_mapping(cls, raw, run_id):
        required = {'run_id', 'source', 'weights'}
        if not isinstance(raw, Mapping) or not required <= set(raw) <= required | {'minimum_certified'}:
            raise ValueError("priorities require run_id, source and weights, with optional minimum_certified")
        if raw['run_id'] != run_id:
            raise ValueError("priorities belong to a different run")
        source = _name(raw['source'], 'priority source')
        values = raw['weights']
        if not isinstance(values, Mapping) or set(values) != set(OUTCOMES):
            raise ValueError("weights must specify above_limit, at_or_below_limit and empty_product")
        try:
            weights = tuple(Fraction(str(values[k])) for k in OUTCOMES)
        except (TypeError, ValueError, ZeroDivisionError) as exc:
            raise ValueError("weights must be finite nonnegative rational numbers") from exc
        if min(weights) < 0 or not any(weights):
            raise ValueError("weights must be nonnegative and at least one must be positive")
        floors = raw.get('minimum_certified', {})
        if not isinstance(floors, Mapping) or set(floors) - set(OUTCOMES):
            raise ValueError("minimum_certified must map valid outcome names to integer counts")
        minimum = tuple(floors.get(k, 0) for k in OUTCOMES)
        if any(type(n) is not int or n < 0 for n in minimum):
            raise ValueError("minimum_certified counts must be nonnegative integers")
        return cls(run_id, source, weights, minimum)

    def describe(self):
        return dict(run_id=self.run_id, source=self.source, weights=by_name(tuple(map(str,self.weights))),
                    minimum_certified=by_name(self.minimum))

    def score(self, counts):
        return sum(w*n for w,n in zip(self.weights,counts))

    def met(self, counts):
        return all(n >= required for n,required in zip(counts,self.minimum))


@dataclass(frozen=True)
class _Choice:
    covered: int
    finish: Fraction
    depth: int
    kind: str
    candidate: str | None = None
    branches: tuple = ()
    reason: str | None = None
    counts: tuple | None = None


def _covers(a, b):
    return all(x >= y for x,y in zip(a,b))


def _insert(frontier, candidate):
    """Keep attainable count/time trade-offs with one concrete tree for each pair."""
    for old in frontier:
        if old.finish <= candidate.finish and _covers(old.counts, candidate.counts):
            if old.counts != candidate.counts or old.finish != candidate.finish or old.depth <= candidate.depth:
                return
    frontier[:] = [p for p in frontier if not (candidate.finish <= p.finish and _covers(candidate.counts,p.counts))]
    frontier.append(candidate)


def priority_search(state, horizon, result, policy_budget, frontier_budget):
    """Combine independently selectable outlet branches; a fixed horizon applies to every leaf."""
    interruption = None

    @lru_cache(None)
    def solve(facts):
        nonlocal interruption
        stop, actions = state(facts, horizon)
        if not actions:
            return (stop,)
        if interruption is None and result['policy_states'] >= policy_budget:
            interruption = _StopSearch('policy_budget_exhausted', dict(hypothetical_checks=dict(facts)))
        if interruption:
            return (_Choice(0,stop.finish,0,'defer',reason='search_incomplete',counts=ZERO),)
        result['policy_states'] += 1
        alternatives = [stop]
        for oid in actions:
            try:
                children = [solve(_child(facts,oid,outlet)) for outlet in OUTLETS]
            except _StopSearch as exc:
                interruption = exc
                break
            for left,right in product(*children):
                if result['frontier_pairs'] >= frontier_budget:
                    if interruption is None:
                        interruption = _StopSearch('frontier_budget_exhausted',dict(hypothetical_checks=dict(facts)))
                    break
                result['frontier_pairs'] += 1
                vec = tuple(x+y for x,y in zip(left.counts,right.counts))
                _insert(alternatives,_Choice(sum(vec),max(left.finish,right.finish),1+max(left.depth,right.depth),
                                             'inspect',oid,(left,right),counts=vec))
            if interruption:
                break
        if interruption:
            alternatives = [(_Choice(0,p.finish,0,'defer',reason='search_incomplete',counts=ZERO)
                             if p.kind=='defer' else p) for p in alternatives]
        return tuple(alternatives)

    try:
        return solve(()), interruption
    finally:
        solve.cache_clear()


def cutoff_frontier(choices, cutoff):
    """Return the undominated coverage vectors affordable at this cutoff."""
    by_vector = {}
    for p in choices:
        if p.finish <= cutoff:
            old = by_vector.get(p.counts)
            if old is None or (p.finish,p.depth) < (old.finish,old.depth):
                by_vector[p.counts] = p
    return [by_vector[v] for v in sorted(by_vector, reverse=True)
            if not any(w != v and _covers(w,v) for w in by_vector)]


def _rank(p, rules):
    # Prefer broader coverage at an exact score tie, then the earlier worst finish.
    return (-rules.score(p.counts),-p.covered,p.finish,p.depth,p.candidate or '',p.counts)


def _weight_ranges(qualifying, policy_ids, rules):
    """Intersect the exact half-lines on which each policy wins all score comparisons."""
    ranges = []
    other_weights = rules.weights[1:]
    def intercept(p):
        return sum(w*n for w,n in zip(other_weights,p.counts[1:]))
    def tie(p):
        return (-p.covered,p.finish,p.depth,p.candidate or '',p.counts)
    for policy in qualifying:
        low, high = Fraction(0), None
        # The all-zero weight vector is outside the input domain.
        low_closed, high_closed = any(other_weights), False
        possible = True
        for other in qualifying:
            if other is policy:
                continue
            slope = policy.counts[0]-other.counts[0]
            diff = intercept(policy)-intercept(other)
            wins_tie = tie(policy) < tie(other)
            if slope == 0:
                if diff < 0 or (diff == 0 and not wins_tie):
                    possible = False
                    break
                continue
            boundary = -diff/slope
            if slope > 0:
                if boundary > low:
                    low, low_closed = boundary, wins_tie
                elif boundary == low:
                    low_closed = low_closed and wins_tie
            elif high is None or boundary < high:
                high, high_closed = boundary, wins_tie
            elif boundary == high:
                high_closed = high_closed and wins_tie
        if possible and (high is None or low < high or (low == high and low_closed and high_closed)):
            ranges.append(dict(policy_id=policy_ids[id(policy)],above_weight_min=str(low),min_inclusive=low_closed,
                               above_weight_max=None if high is None else str(high),max_inclusive=high_closed))
    return sorted(ranges,key=lambda x:(Fraction(x['above_weight_min']),not x['min_inclusive']))


def priority_report(choices, rules, deadline, exhaustive, valid_model, result, export):
    info = result['priority_review']
    current = cutoff_frontier(choices,deadline)
    qualifying = [p for p in current if rules.met(p.counts)]
    selected = min(qualifying,key=lambda p:_rank(p,rules)) if qualifying else None
    complete = exhaustive and valid_model
    status = 'met' if selected is not None else ('infeasible_at_deadline' if complete else 'undetermined')
    # Each routing can earn at most one reward. An ambiguous mass interval can
    # prevent it from earning any. The bound also holds for interrupted searches.
    total = result['assignments']
    possible = result['root']['possible_outcomes']
    upper = total*max(w for k,w in zip(OUTCOMES,rules.weights) if k in possible)
    score = rules.score(selected.counts) if selected is not None else None
    exact_score = selected is not None and valid_model and (complete or score == upper)
    info.update(requirements_status=status, score=None if score is None else str(score),
                score_upper_bound=(str(score) if selected is not None and complete else None if complete else str(upper)),
                score_optimal=exact_score, frontier_complete=complete,
                scope='routings_compatible_at_replanning_time')
    pool = list(current)
    earliest = None
    if any(rules.minimum):
        attainable = [p for p in choices if rules.met(p.counts)]
        if attainable:
            time = min(p.finish for p in attainable)
            earliest = min((p for p in attainable if p.finish==time),key=lambda p:_rank(p,rules))
            if all(p is not earliest for p in pool):
                pool.append(earliest)
            info.update(earliest_witness_s=str(time), extra_time_for_witness_s=str(max(0,time-deadline)),
                        earliest_proven=complete)
        info['requirements_within_horizon'] = 'met' if earliest else ('infeasible_through_horizon' if complete else 'undetermined')
    info['policies'] = []
    policy_ids = {}
    for index,p in enumerate(pool,1):
        label = 'P'+str(index)
        policy_ids[id(p)] = label
        nodes = []
        at_request = index<=len(current)
        evaluated_cutoff = deadline if at_request else p.finish
        export(p,(),nodes,evaluated_cutoff)
        rec = dict(policy_id=label,counts=by_name(p.counts),certified_assignments=p.covered,
                   score=str(rules.score(p.counts)),latest_finish_s=str(p.finish),first_object_id=p.candidate,
                   worst_checks=p.depth,at_requested_frontier=at_request,fits_requested_deadline=p.finish<=deadline,
                   evaluated_cutoff_s=str(evaluated_cutoff),
                   meets_minimum=rules.met(p.counts),selected_at_deadline=p is selected,
                   earliest_witness=p is earliest,nodes=nodes)
        info['policies'].append(rec)
        if p is selected:
            info['selected_policy_id'] = label
            result.update(root_node=1,nodes=nodes,certified_assignments=p.covered,
                          deferred_assignments=total-p.covered,worst_finish_elapsed_s=str(p.finish))
        if p is earliest:
            info['earliest_policy_id'] = label
    info['above_weight_ranges'] = _weight_ranges(qualifying,policy_ids,rules)
    info['sensitivity_scope'] = 'complete_frontier' if complete else 'available_witnesses'
    max_count = max((p.covered for p in current),default=0)
    result.update(search_complete=complete, coverage_upper_bound=max_count if complete else total,
                  coverage_optimal=selected is not None and valid_model and
                  (selected.covered==total or (complete and selected.covered==max_count)))
    return selected
