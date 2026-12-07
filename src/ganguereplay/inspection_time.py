"""Exact time/check trade-offs for sequential, independently identified outlet observations."""
import json
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType

OUTLETS = ("product", "reject")


class _StopSearch(Exception):
    def __init__(self, status, detail):
        self.status = status
        self.detail = detail


def _seconds(value, field):
    try:
        number = value if isinstance(value, Fraction) else Fraction(str(value))
    except (ValueError, TypeError, ZeroDivisionError) as exc:
        raise ValueError(f"{field} must be finite nonnegative seconds") from exc
    if number < 0:
        raise ValueError(f"{field} must be finite nonnegative seconds")
    return number


def _keys(value, fields, where):
    if not isinstance(value, Mapping) or set(value) != set(fields):
        raise ValueError(f"{where} requires exactly {', '.join(fields)}")


def _name(value, where):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} must be a nonempty string")
    return value


@dataclass(frozen=True)
class _Check:
    source_id: str
    product_s: Fraction
    reject_s: Fraction


class InspectionTimes:
    """One run's source opening times and outcome-specific identification times, in seconds."""
    def __init__(self, run_id, source, open_s, checks):
        self.run_id = _name(run_id, "run_id")
        self.source = _name(source, "timing source")
        if not isinstance(open_s, Mapping) or not isinstance(checks, Mapping):
            raise ValueError("open_s and checks must be mappings")
        starts = {_name(i, "source ID"): _seconds(v, "open_s") for i, v in open_s.items()}
        readings = {}
        for oid, entry in checks.items():
            _name(oid, "object ID")
            _keys(entry, ("source_id", "product_s", "reject_s"), f"timing for {oid}")
            sid = _name(entry["source_id"], "source ID")
            if sid not in starts:
                raise ValueError(f"undeclared source {sid!r} for {oid!r}")
            readings[oid] = _Check(sid, _seconds(entry["product_s"], "product_s"),
                                  _seconds(entry["reject_s"], "reject_s"))
        self.open_s = MappingProxyType(starts)
        self.checks = MappingProxyType(readings)

    @classmethod
    def from_mapping(cls, data):
        _keys(data, ("run_id", "source", "open_s", "checks"), "inspection time profile")
        return cls(**data)

    @classmethod
    def from_file(cls, path):
        return cls.from_mapping(_timing_file(path))

    def describe(self):
        return dict(run_id=self.run_id, source=self.source,
                    open_s={i:str(v) for i,v in sorted(self.open_s.items())},
                    checks={i:dict(source_id=q.source_id, product_s=str(q.product_s), reject_s=str(q.reject_s))
                            for i,q in sorted(self.checks.items())})


def _timing_file(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate timing file key {key!r}")
            obj[key] = value
        return obj
    with Path(path).open(encoding="utf-8-sig") as stream:
        return json.load(stream, parse_float=Decimal, object_pairs_hook=unique)


class InspectionScenarios:
    """Alternative duration bounds for a single, unobserved condition held throughout a review."""
    def __init__(self, run_id, source, scenarios):
        self.run_id = _name(run_id, "run_id")
        self.source = _name(source, "timing source")
        if not isinstance(scenarios, Mapping) or not scenarios:
            raise ValueError("scenarios must be a nonempty mapping of names to timing bounds")
        entries = {}
        for name, params in scenarios.items():
            _name(name, "scenario name")
            _keys(params, ("open_s", "checks"), f"scenario {name!r}")
            entries[name] = InspectionTimes(self.run_id, self.source, **params)
        self.profiles = MappingProxyType(dict(sorted(entries.items())))
        self.reference = next(iter(self.profiles.values()))
        sources = {i: q.source_id for i, q in self.reference.checks.items()}
        for name, profile in self.profiles.items():
            if profile.open_s.keys() != self.reference.open_s.keys():
                raise ValueError(f"scenario {name!r} has different source IDs")
            if {i: q.source_id for i, q in profile.checks.items()} != sources:
                raise ValueError(f"scenario {name!r} has different check IDs or object-to-source assignments")

    @classmethod
    def from_mapping(cls, data):
        _keys(data, ("run_id", "source", "scenarios"), "inspection time scenarios")
        return cls(**data)

    @classmethod
    def from_file(cls, path):
        return cls.from_mapping(_timing_file(path))

    def describe(self):
        model = {}
        for name, profile in self.profiles.items():
            fields = profile.describe()
            model[name] = {k:fields[k] for k in ("open_s", "checks")}
        return dict(run_id=self.run_id, source=self.source, scenarios=model)


def _profile(value):
    if isinstance(value, (InspectionTimes, InspectionScenarios)):
        return value
    if isinstance(value, Mapping) and "scenarios" in value:
        return InspectionScenarios.from_mapping(value)
    return InspectionTimes.from_mapping(value)


def load_inspection_times(path):
    """Read either one time profile or a set of coherent session scenarios."""
    return _profile(_timing_file(path))


def timed_settings(timing, cohort, run_id, opened, time_limit, cap):
    profile = _profile(timing)
    reference = profile.reference if isinstance(profile, InspectionScenarios) else profile
    if profile.run_id != run_id or set(reference.checks) - cohort:
        raise ValueError("timing profile contains a different run or an unknown object ID")
    if isinstance(opened, str):
        raise ValueError("opened_sources must be a collection of source IDs")
    names = tuple(opened)
    if any(not isinstance(s, str) or s not in reference.open_s for s in names) or len(set(names)) != len(names):
        raise ValueError("opened_sources contains an unknown or duplicate source ID")
    deadline = _seconds(time_limit, "time_limit_s") if time_limit is not None else None
    metadata = dict(time_profile=profile.describe(), initially_open_sources=sorted(names), max_checks=cap,
                    time_limit_s=str(deadline) if deadline is not None else None,
                    time_limit_verdict="undetermined" if deadline is not None else None,
                    minimum_worst_case_s=None, selected_worst_case_checks=None, time_margin_s=None,
                    time_frontier=None, frontier_complete_through_checks=None,
                    verified_tree=None, verified_worst_case_s=None)
    if isinstance(profile, InspectionScenarios):
        metadata.update(timing_model="fixed_session_scenarios", scenario_comparison=None,
                        scenario_witnesses=None)
    return profile, frozenset(names), deadline, metadata


def _child(facts, oid, outcome):
    return tuple(sorted((*facts, (oid, outcome))))


@dataclass(frozen=True)
class _Choice:
    checks: int
    seconds: Fraction
    oid: str | None = None
    product: "_Choice | None" = None
    reject: "_Choice | None" = None


_LEAF = _Choice(0, Fraction(0))


def _join(available, facts, children, costs):
    """Combine child frontiers at each possible depth cap, then discard dominated points."""
    best = {}
    for oid in available:
        left = children.get(_child(facts, oid, "product"), ())
        right = children.get(_child(facts, oid, "reject"), ())
        if not left or not right:
            continue
        product_cost, reject_cost = costs(oid) if costs is not None else (0, 0)
        # Both branch policies must fit the same cap. Between child breakpoints
        # neither branch's minimum attainable time can change.
        caps = sorted({choice.checks for frontier in (left, right) for choice in frontier})
        lp = rp = -1
        for cap in caps:
            while lp + 1 < len(left) and left[lp + 1].checks <= cap:
                lp += 1
            while rp + 1 < len(right) and right[rp + 1].checks <= cap:
                rp += 1
            if lp < 0 or rp < 0:
                continue
            a, b = left[lp], right[rp]
            depth = 1 + max(a.checks, b.checks)
            value = max(product_cost + a.seconds, reject_cost + b.seconds)
            if depth not in best or value < best[depth].seconds:
                best[depth] = _Choice(depth, value, oid, a, b)
    frontier = []
    for depth, choice in sorted(best.items()):
        if not frontier or choice.seconds < frontier[-1].seconds:
            frontier.append(choice)
    return frontier


def _frontier(layers, costs_at=None, terminal_cost=None):
    children = {}
    for layer in reversed(layers):
        current = {}
        for facts, (evidence, available, _) in layer.items():
            if len(evidence["possible_outcomes"]) == 1:
                current[facts] = (_Choice(0, terminal_cost(facts)),) if terminal_cost else (_LEAF,)
            else:
                current[facts] = _join(available, facts, children, costs_at(facts) if costs_at else None)
        children = current
    return children[()]


def _scalar_frontier(layers, initially_open, profile):
    def costs_at(facts):
        opened = initially_open.union(profile.checks[oid].source_id for oid, _ in facts)
        def costs(oid):
            check = profile.checks[oid]
            opening = 0 if check.source_id in opened else profile.open_s[check.source_id]
            return opening + check.product_s, opening + check.reject_s
        return costs
    return _frontier(layers, costs_at)


def _export(choice, layers, initially_open, profile):
    tree = {}
    pending = [(choice, (), initially_open, Fraction(0), tree)]
    while pending:
        item, facts, opened, elapsed, node = pending.pop()
        evidence = layers[len(facts)][facts][0]
        node.update(evidence, elapsed_before_s=str(elapsed), worst_remaining_s=str(item.seconds))
        if item.oid is None:
            node["kind"] = "conclusion"
            continue
        check = profile.checks[item.oid]
        start = 0 if check.source_id in opened else profile.open_s[check.source_id]
        node.update(kind="inspect", object_id=item.oid, source_id=check.source_id, opening_s=str(start),
                    product_read_s=str(check.product_s), reject_read_s=str(check.reject_s), branches={})
        for outlet, duration, child in (("product", check.product_s, item.product),
                                         ("reject", check.reject_s, item.reject)):
            branch = {}
            node["branches"][outlet] = branch
            pending.append((child, _child(facts, item.oid, outlet), opened | {check.source_id},
                            elapsed + start + duration, branch))
    return tree


def material_layers(condition, root, profile, max_checks):
    evidence, candidates, certificate = root
    if certificate is not None:
        raise _StopSearch("unresolvable_by_outlet_checks", certificate)
    ceiling = len(candidates) if max_checks is None else min(max_checks, len(candidates))
    if len(evidence["possible_outcomes"]) > 1 and ceiling:
        reference = profile.reference if isinstance(profile, InspectionScenarios) else profile
        missing = sorted(set(candidates) - reference.checks.keys())
        if missing:
            raise _StopSearch("incomplete_inspection_times", dict(missing_object_ids=missing))
    layers = [{():root}]
    interruption = None
    # Finish entire layers so that a search limit still leaves all smaller
    # depth optima certified. The number of stored balances respects plan_budget.
    for _ in range(ceiling):
        next_layer = {}
        try:
            for facts, (obs, available, _) in layers[-1].items():
                if len(obs["possible_outcomes"]) == 1:
                    continue
                for oid in available:
                    for outlet in OUTLETS:
                        new = _child(facts, oid, outlet)
                        if new not in next_layer:
                            state = condition(new)
                            if state[2] is not None:
                                raise _StopSearch("unresolvable_by_outlet_checks", state[2])
                            next_layer[new] = state
        except _StopSearch as stop:
            if stop.status not in ("plan_budget_exhausted", "balance_budget_exhausted"):
                raise
            interruption = stop
            break
        if not next_layer:
            break
        layers.append(next_layer)
    return layers, interruption, len(layers)-1 if interruption else ceiling


def solve_timed(condition, root, result, profile, opened, deadline, max_checks):
    layers, interruption, depth = material_layers(condition, root, profile, max_checks)
    result["frontier_complete_through_checks"] = depth
    if isinstance(profile, InspectionScenarios):
        from .scenario_plan import scenario_frontier, scenario_report
        frontier = scenario_frontier(layers, opened, profile)
    else:
        frontier = _scalar_frontier(layers, opened, profile)
    result["time_frontier"] = [dict(worst_case_checks=q.checks, worst_case_s=str(q.seconds),
                                    first_object_id=q.oid) for q in frontier]
    if frontier:
        result["minimum_worst_case_checks"] = frontier[0].checks
        fastest = frontier[-1]
        if isinstance(profile, InspectionScenarios):
            tree, comparison, witnesses = scenario_report(fastest, layers, opened, profile,
                                                         result["frontier_complete_through_checks"])
            result.update(scenario_comparison=comparison, scenario_witnesses=witnesses)
        else:
            tree = _export(fastest, layers, opened, profile)
        if interruption:
            result.update(verified_tree=tree, verified_worst_case_s=str(fastest.seconds))
            if deadline is not None and fastest.seconds <= deadline:
                result["time_limit_verdict"] = "met_by_verified_plan"
        else:
            result.update(status="decided" if not fastest.checks else "plan_found", tree=tree,
                          minimum_worst_case_s=str(fastest.seconds), selected_worst_case_checks=fastest.checks)
            if deadline is not None:
                result.update(time_limit_verdict="meets" if fastest.seconds <= deadline else "exceeds",
                              time_margin_s=str(deadline - fastest.seconds))
    elif not interruption:
        result["status"] = "no_plan_within_check_cap"
        if deadline is not None:
            result["time_limit_verdict"] = "no_plan_within_check_cap"
    if interruption:
        result.update(status=interruption.status, detail=interruption.detail)
