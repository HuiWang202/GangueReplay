"""Compare a separately recorded review session to the selected inspection checklist."""
from fractions import Fraction

from .inspection_time import OUTLETS, _seconds

LOG_FIELDS = ("run_id", "object_id", "outlet", "start_s", "ready_s", "end_s")
STEP_FIELDS = ("step", "object_id", "outlet", "source_id", "start_s", "ready_s", "end_s",
               "gap_s", "opening_s", "allowed_opening_s", "reading_s", "allowed_reading_s",
               "opening_overrun_s", "reading_overrun_s", "cumulative_work_s")


SCENARIO_STEP_FIELDS = ("scenario_id", *STEP_FIELDS, "step_within_bounds", "consistent_through_step")


def _observations(run_id, rows, *, ready_optional=False):
    observed = []
    last = Fraction(0)
    for index, row in enumerate(rows, 1):
        if row["run_id"] != run_id:
            raise ValueError(f"inspection log row {index} belongs to another run")
        if row["outlet"] not in OUTLETS or not isinstance(row["object_id"], str) or not row["object_id"].strip():
            raise ValueError(f"inspection log row {index} needs an object ID and a conclusive outlet")
        start, end = (_seconds(row[k], k) for k in ("start_s", "end_s"))
        ready_text = row.get("ready_s")
        if ready_text in (None, ""):
            if not ready_optional:
                raise ValueError(f"inspection log row {index} requires ready_s")
            ready = None
        else:
            ready = _seconds(ready_text, "ready_s")
        if not last <= start <= end or (ready is not None and not start <= ready <= end):
            raise ValueError(f"inspection log row {index} has out-of-order or overlapping timestamps")
        observed.append((row["object_id"], row["outlet"], start, ready, end))
        last = end
    return observed


def _audit_one(plan, observed, scenario=None):
    node = plan["tree"] or plan.get("verified_tree")
    selection = ("selected" if plan["tree"] is not None else "verified") if node is not None else None
    summary = dict(run_id=plan["run_id"], checklist=selection, log_rows=len(observed),
                   status="no_checklist", matched_steps=0, matched_work_s="0", matched_wait_s="0",
                   matched_elapsed_s="0", matched_planned_work_s="0", component_overruns=0,
                   next_object_id=None, conclusion=None, divergence=None, time_limit_s=plan["time_limit_s"],
                   work_within_limit=None, elapsed_within_limit=None)
    entries = []
    if node is None:
        return summary, entries
    last = work = planned = Fraction(0)
    for index, (oid, outlet, start, ready, end) in enumerate(observed, 1):
        if oid != node.get("object_id"):
            summary.update(status="off_checklist", divergence=dict(row=index, observed_object_id=oid,
                           expected_object_id=node.get("object_id"),
                           reason="after_conclusion" if node["kind"]=="conclusion" else "different_object"))
            break
        opening, reading = ready-start, end-ready
        bounds = node["scenario_times"][scenario] if scenario is not None else node
        allowed_open = Fraction(bounds["opening_s"])
        allowed_read = Fraction(bounds[outlet+"_read_s"])
        work += opening + reading
        planned += allowed_open + allowed_read
        extra_open, extra_read = max(0, opening-allowed_open), max(0, reading-allowed_read)
        entries.append(dict(step=index, object_id=oid, outlet=outlet, source_id=node["source_id"], start_s=str(start),
                            ready_s=str(ready), end_s=str(end), gap_s=str(start-last), opening_s=str(opening),
                            allowed_opening_s=str(allowed_open), reading_s=str(reading), allowed_reading_s=str(allowed_read),
                            opening_overrun_s=str(extra_open), reading_overrun_s=str(extra_read),
                            cumulative_work_s=str(work)))
        summary["component_overruns"] += int(extra_open>0) + int(extra_read>0)
        last = end
        node = node["branches"][outlet]
    else:
        summary["status"] = "finished" if node["kind"] == "conclusion" else "prefix"
    summary.update(matched_steps=len(entries), matched_work_s=str(work), matched_wait_s=str(last-work),
                   matched_elapsed_s=str(last), matched_planned_work_s=str(planned))
    if node["kind"] == "inspect":
        summary["next_object_id"] = node["object_id"]
    if summary["status"] == "finished":
        summary["conclusion"], = node["possible_outcomes"]
        if plan["time_limit_s"] is not None:
            allowance = Fraction(plan["time_limit_s"])
            summary.update(work_within_limit=work<=allowance, elapsed_within_limit=last<=allowance)
    return summary, entries

def audit_inspection_log(plan, rows):
    """Check a separate stopwatch log; under scenarios each must cover the whole matched prefix."""
    if "time_profile" not in plan:
        raise ValueError("an inspection log requires a timed plan")
    if plan.get("timing_model")=="costed_capture_scenarios":
        from .capture_session import audit_capture_log
        return audit_capture_log(plan,rows)
    observed = _observations(plan["run_id"], rows, ready_optional="ready_sources" in plan)
    if plan.get("timing_model") == "observed_session_scenarios":
        from .observed_session import follow_observed
        return follow_observed(plan, observed)
    if plan.get("timing_model") != "fixed_session_scenarios":
        return _audit_one(plan, observed)
    per_scenario = {}
    all_steps = []
    for name in plan["time_profile"]["scenarios"]:
        report, steps = _audit_one(plan, observed, name)
        first_failure = None
        for step in steps:
            within = step["opening_overrun_s"] == step["reading_overrun_s"] == "0"
            if not within and first_failure is None:
                first_failure = step["step"]
            step.update(scenario_id=name, step_within_bounds=within, consistent_through_step=first_failure is None)
        per_scenario[name] = dict(matched_planned_work_s=report["matched_planned_work_s"],
                                  component_overruns=report["component_overruns"],
                                  first_exceeded_step=first_failure)
        all_steps.extend(steps)
    # Trace identity, observed cost and decision do not depend on the timing scenario.
    summary = {k:v for k,v in report.items() if k not in ("matched_planned_work_s", "component_overruns")}
    compatible = [s for s,r in per_scenario.items() if r["first_exceeded_step"] is None]
    if not summary["matched_steps"]:
        finding = "no_matched_steps"
    else:
        finding = "within_declared_scenarios" if compatible else "outside_all_declared_scenarios"
    failures = [r["first_exceeded_step"] for r in per_scenario.values()]
    summary.update(scenario_checks=per_scenario, timing_evidence=finding,
                   compatible_scenarios=compatible if summary["checklist"] is not None else None,
                   first_incompatible_step=None if compatible else max(failures))
    return summary, sorted(all_steps, key=lambda step:(step["step"], step["scenario_id"]))
