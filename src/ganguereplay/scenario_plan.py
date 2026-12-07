"""One outlet-dependent review checklist across fixed, initially unknown timing conditions."""
from fractions import Fraction

from .inspection_time import OUTLETS, InspectionTimes, _child, _frontier, _scalar_frontier


def _path_cost(facts, profile, opened):
    # Once-open sources and the observed IDs/outlets determine the total,
    # independently of the order in which those observations were obtained.
    sources = {profile.checks[oid].source_id for oid, _ in facts}
    opening = sum(profile.open_s[s] for s in sources - opened)
    reading = sum(getattr(profile.checks[oid], outlet + "_s") for oid, outlet in facts)
    return Fraction(opening + reading)


def scenario_frontier(layers, opened, scenarios):
    def terminal_cost(facts):
        return max(_path_cost(facts, p, opened) for p in scenarios.profiles.values())
    # Absolute completion time at each leaf preserves one condition along the
    # entire path. Allow the two branches to choose different future IDs.
    return _frontier(layers, terminal_cost=terminal_cost)


def _envelope(scenarios):
    profiles = tuple(scenarios.profiles.values())
    starts = {sid:max(p.open_s[sid] for p in profiles) for sid in scenarios.reference.open_s}
    checks = {}
    for oid, record in scenarios.reference.checks.items():
        checks[oid] = dict(source_id=record.source_id,
                           product_s=max(p.checks[oid].product_s for p in profiles),
                           reject_s=max(p.checks[oid].reject_s for p in profiles))
    return InspectionTimes(scenarios.run_id, "Componentwise maxima across declared scenarios", starts, checks)


def _export_choice(choice, layers, opened, scenarios):
    root = {}
    zero = {s:Fraction(0) for s in scenarios.profiles}
    pending = [(root, choice, (), opened, zero)]
    nodes = []
    while pending:
        node, item, facts, active, elapsed = pending.pop()
        node.update(layers[len(facts)][facts][0], scenario_times={})
        nodes.append(node)
        if item.oid is None:
            node["kind"] = "conclusion"
            node["scenario_times"] = {s:dict(elapsed_before_s=str(t), worst_remaining_s="0",
                                             worst_finish_s=str(t)) for s,t in elapsed.items()}
            node["worst_finish_s"] = str(max(elapsed.values()))
            continue
        source = scenarios.reference.checks[item.oid].source_id
        node.update(kind="inspect", object_id=item.oid, source_id=source, branches={})
        next_elapsed = {outlet:{} for outlet in OUTLETS}
        for s, profile in scenarios.profiles.items():
            rec = profile.checks[item.oid]
            opening = 0 if source in active else profile.open_s[source]
            info = dict(elapsed_before_s=str(elapsed[s]), opening_s=str(opening))
            for outlet in OUTLETS:
                reading = getattr(rec, outlet + "_s")
                info[outlet + "_read_s"] = str(reading)
                next_elapsed[outlet][s] = elapsed[s] + opening + reading
            node["scenario_times"][s] = info
        for outlet in OUTLETS:
            branch = {}
            node["branches"][outlet] = branch
            pending.append((branch, getattr(item, outlet), _child(facts, item.oid, outlet),
                            active | {source}, next_elapsed[outlet]))
    # Price the actual selected common tree in each scenario. Distinct scenarios
    # may have different worst paths, even at the same node.
    for node in reversed(nodes):
        if node["kind"] == "conclusion":
            continue
        finishes = []
        for s, info in node["scenario_times"].items():
            ends = {o: Fraction(node["branches"][o]["scenario_times"][s]["worst_finish_s"]) for o in OUTLETS}
            critical = max(OUTLETS, key=ends.get)
            finish = ends[critical]
            info.update(critical_outlet=critical, worst_finish_s=str(finish),
                        worst_remaining_s=str(finish - Fraction(info["elapsed_before_s"])))
            finishes.append(finish)
        node["worst_finish_s"] = str(max(finishes))
    return root


def scenario_report(fastest, layers, opened, scenarios, depth):
    tree = _export_choice(fastest, layers, opened, scenarios)
    known, witnesses = {}, {}
    for name, profile in scenarios.profiles.items():
        best = _scalar_frontier(layers, opened, profile)[-1]
        known[name] = dict(worst_s=str(best.seconds), first_object_id=best.oid, checks=best.checks)
        node = tree
        path = []
        while node["kind"] == "inspect":
            outlet = node["scenario_times"][name]["critical_outlet"]
            path.append(dict(object_id=node["object_id"], outlet=outlet))
            node = node["branches"][outlet]
        witnesses[name] = dict(path=path, active_s=node["scenario_times"][name]["elapsed_before_s"],
                               conclusion=node["possible_outcomes"][0])
    lower = max(Fraction(rec["worst_s"]) for rec in known.values())
    envelope = _scalar_frontier(layers, opened, _envelope(scenarios))[-1]
    comparison = dict(through_checks=depth, known_scenario_optima=known,
                      advance_information_lower_bound_s=str(lower),
                      common_policy_worst_s=str(fastest.seconds),
                      uncertainty_cost_s=str(fastest.seconds - lower),
                      componentwise_upper_bound_s=str(envelope.seconds),
                      envelope_excess_s=str(envelope.seconds - fastest.seconds))
    return tree, comparison, witnesses
