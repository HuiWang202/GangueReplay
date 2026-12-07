"""Per-source bounds for requesting a clip-ready timestamp during a review."""
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

from .inspection_time import InspectionScenarios, _keys, _name, _seconds, _timing_file

CAPTURE_RULES = ("never", "always", "adaptive")


@dataclass(frozen=True)
class CaptureTerms:
    setup: Fraction
    record: Fraction


class CaptureCosts:
    def __init__(self, data, profile):
        if not isinstance(profile, InspectionScenarios):
            raise ValueError("capture costs require named whole-session timing scenarios")
        _keys(data,("run_id","source","sources"),"capture costs")
        if data["run_id"] != profile.run_id:
            raise ValueError("capture costs belong to a different run")
        self.run_id = profile.run_id
        self.source = _name(data["source"],"capture cost provenance")
        if not isinstance(data["sources"],Mapping):
            raise ValueError("capture sources must be a mapping")
        self.terms = {}
        for sid,entry in data["sources"].items():
            if sid not in profile.reference.open_s:
                raise ValueError(f"unknown capture source {sid!r}")
            _keys(entry,("setup_s","record_s"),"capture terms")
            self.terms[sid] = CaptureTerms(_seconds(entry["setup_s"],"setup_s"),_seconds(entry["record_s"],"record_s"))

    def describe(self):
        return dict(run_id=self.run_id,source=self.source,
                    sources={s:dict(setup_s=str(t.setup),record_s=str(t.record)) for s,t in sorted(self.terms.items())})

    def charges(self, source, armed, mode):
        if mode == "total":
            return Fraction(0),Fraction(0)
        if source not in self.terms:
            raise ValueError(f"source {source!r} has no ready-event capture facility")
        term = self.terms[source]
        return (Fraction(0) if source in armed else term.setup),term.record


def read_capture_costs(path):
    """Read JSON without accepting duplicate keys or floating-point rounding."""
    return _timing_file(path)


def capture_settings(raw, profile, rule, armed, cap):
    costs = CaptureCosts(raw,profile)
    if rule not in CAPTURE_RULES:
        raise ValueError("capture_rule must be never, always or adaptive")
    if cap is not None and (type(cap) is not int or cap < 0):
        raise ValueError("max_captures must be a nonnegative integer")
    if isinstance(armed,(str,bytes)):
        raise ValueError("armed_sources must be a collection of source IDs")
    names = tuple(armed)
    if any(not isinstance(s,str) or s not in costs.terms for s in names) or len(set(names)) != len(names):
        raise ValueError("armed_sources contains an unknown or duplicate capture source")
    return costs,frozenset(names)


def compare_capture_policies(truth, events, cfg, *, capture_costs, reviewed=(), eligible_ids=None,
                             opened_sources=(), armed_sources=(), **options):
    """Price three decision rules with identical evidence, resources and source costs."""
    from .inspection import plan_outlet_checks
    truth,events = tuple(truth),tuple(events)
    if any(isinstance(x,(str,bytes)) for x in (eligible_ids,opened_sources,armed_sources)):
        raise ValueError("source and object selections must be collections of IDs")
    shared = dict(capture_costs=capture_costs,reviewed=dict(reviewed) if isinstance(reviewed,Mapping) else tuple(reviewed),
                  eligible_ids=None if eligible_ids is None else tuple(eligible_ids),
                  opened_sources=tuple(opened_sources),armed_sources=tuple(armed_sources),**options)
    rows = []
    for rule in CAPTURE_RULES:
        plan = plan_outlet_checks(truth,events,cfg,capture_rule=rule,**shared)
        policy = plan["observed_policy"] or plan["verified_observed_policy"]
        root = policy["nodes"][0] if policy else {}
        rows.append(dict(rule=rule,status=plan["status"],minimum_worst_s=plan["minimum_worst_case_s"],
                         verified_worst_s=plan["verified_worst_case_s"],time_verdict=plan["time_limit_verdict"],
                         first_object_id=root.get("object_id"),first_mode=root.get("timing_observation"),
                         max_checks=root.get("max_remaining_checks"),max_captures=root.get("max_remaining_captures")))
    best = rows[-1]["minimum_worst_s"]
    def savings(other):
        q = other["minimum_worst_s"]
        return str(Fraction(q)-Fraction(best)) if q is not None and best is not None else None
    return dict(run_id=plan["run_id"],capture_costs=plan["capture_costs"],time_limit_s=plan["time_limit_s"],
                max_checks=plan["max_checks"],max_captures=plan["max_captures"],
                saved_vs_never_s=savings(rows[0]),saved_vs_always_s=savings(rows[1]),policies=rows)
