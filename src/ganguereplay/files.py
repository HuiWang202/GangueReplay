"""Plain-text data interchange, grouped by one conveyor run."""
import csv
import json
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import asdict, fields
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import tempfile
from .model import Box, Config, Frame, Object, check_frames
from .motion import DRIVE_FIELDS, LINK_TIMING_FIELDS, MOTION_FIELDS, DriveFeed, DriveSample, MotionAudit, MotionLimits
from .replay import Decision, POLICIES, _schedule
from .replay import replay as replay  # Retain the earlier module-level import path.
from .delivery import FrameTiming, prepare_delivery
from .evidence import EVIDENCE_FIELDS, LINK_FIELDS, OBJECT_LINK_FIELDS, trace_links, validate_links
from .encoder import EncoderTrace
from . import coverage as reference_coverage
from .balance import DEFAULT_BUDGET, ROUTE_FIELDS, WITNESS_FIELDS as BALANCE_WITNESS_FIELDS, OutletWeighing
from .joint import CONFLICT_FIELDS, CREDIT_FIELDS, SEGMENT_FIELDS, POSITION_FIELDS
from .evaluation import CONTACT_FIELDS, OBJECT_FIELDS, WITNESS_FIELDS, assess
from .outlets import (OUTLET_FIELDS, OUTLET_EVENT_FIELDS, OUTLET_OBJECT_FIELDS, OutletEvent, assess_outlets)


def read_table(path, required):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return read_table_stream(stream, required, Path(path).name)


def read_table_stream(stream, required, name):
    reader = csv.DictReader(stream)
    if reader.fieldnames is None or not set(required).issubset(reader.fieldnames):
        raise ValueError(f"{name} requires columns {', '.join(required)}")
    if len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError(f"{name} contains duplicate column names")
    rows = list(reader)
    if any(None in row or any(row[k] is None for k in required) for row in rows):
        raise ValueError(f"{name} contains a malformed row")
    return reader.fieldnames, rows


def read_csv(path, required):
    return read_table(path, required)[1]


def _timed_csv(path, required, clock):
    if clock is None:
        from .clockio import open_clock
        clock = open_clock(Path(path).parent)
    return read_csv(path, required) if clock is None else clock.table(path, required)[1]


def write_csv(path, columns, rows, mode="w"):
    with Path(path).open(mode, encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    content = json.dumps(value, indent=2, sort_keys=True, allow_nan=False)
    Path(path).write_text(content + "\n", encoding="utf-8", newline="\n")


@contextmanager
def new_output(path):
    path = Path(path)
    if path.exists():
        raise ValueError(f"output already exists: {path}. Choose a new path")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        stage = Path(temp) / "run"
        stage.mkdir()
        yield stage
        stage.rename(path)


FRAME = ("frame", "capture_s", "ready_s")
DET = ("frame", "det_id", "label", "score", "x_m", "y_m", "width_m", "height_m")
TRUTH = ("object_id", "label", "zero_s", "y_m")


def load_scene(folder, *, frame_delivery=None, clock=None, input_space="auto"):
    folder = Path(folder)
    settings = read_json(folder / "config.json")
    if frame_delivery is not None:
        settings["frame_delivery"] = frame_delivery
    cfg = Config(**settings)
    by_frame = defaultdict(list)
    if input_space not in ("auto", "belt", "pixels"):
        raise ValueError("input_space must be auto, belt or pixels")
    use_pixels = input_space == "pixels" or (input_space == "auto" and not (folder/"detections.csv").is_file())
    if use_pixels:
        from .adapters import pixel_boxes
        for idx, box in pixel_boxes(folder/"pixel_results.json", folder/"calibration.json"):
            by_frame[idx].append(box)
    else:
        for r in read_csv(folder / "detections.csv", DET):
            by_frame[int(r["frame"])].append(Box(*(r[k] for k in DET[1:])))
    frames = []
    for r in _timed_csv(folder / "frames.csv", FRAME, clock):
        idx = int(r["frame"])
        frames.append(Frame(idx, r["capture_s"], r["ready_s"], by_frame.pop(idx, [])))
    if by_frame:
        raise ValueError("detections reference an unknown frame")
    check_frames(frames, ordered_ready=(cfg.frame_delivery == "strict"))
    return frames, load_reference(folder, clock=clock), cfg


def load_reference(folder, *, clock=None):
    path = Path(folder) / "truth.csv"
    if not path.exists():
        return None
    if clock is None:
        from .clockio import open_clock
        clock = open_clock(Path(folder))
    columns, rows = read_table(path, TRUTH) if clock is None else clock.table(path, TRUTH)
    if ("mass_low_kg" in columns) != ("mass_high_kg" in columns):
        raise ValueError("truth.csv requires both mass_low_kg and mass_high_kg columns")
    if "mass_low_kg" in columns and any(row.get(k) is None for row in rows for k in ("mass_low_kg","mass_high_kg")):
        raise ValueError("truth.csv contains a truncated mass interval row")
    return [Object(*(r[k] for k in TRUTH), run_id=r.get("run_id") or None,
                   mass_kg=r.get("mass_kg") or None, mass_low_kg=r.get("mass_low_kg") or None,
                   mass_high_kg=r.get("mass_high_kg") or None, mass_source=r.get("mass_source") or None)
            for r in rows]


def load_outlet_events(folder, *, clock=None):
    path = Path(folder) / "outlets.csv"
    if not path.exists():
        return None
    return [OutletEvent(*(r[k] for k in OUTLET_FIELDS)) for r in _timed_csv(path, OUTLET_FIELDS, clock)]


def _measurement_json(path):
    def unique(pairs):
        fields = {}
        for key,value in pairs:
            if key in fields:
                raise ValueError(f"duplicate {path.name} field {key}")
            fields[key] = value
        return fields
    return json.loads(path.read_text(encoding="utf-8-sig"),parse_float=Decimal,object_pairs_hook=unique)


def load_scale_offset(folder, *, clock=None):
    from .scale import ScaleCheck, ScaleOffset
    path = Path(folder) / "scale_offset.json"
    if not path.exists():
        return None
    spec = _measurement_json(path)
    required = {"run_id","source","scale_id","object_ids","correction_kg"}
    if not isinstance(spec, dict) or not required <= spec.keys() or spec.keys()-required-{"repeatability_kg","checks","indications_kg"}:
        raise ValueError("invalid scale_offset.json fields")
    if "indications_kg" in spec and not isinstance(spec["indications_kg"],dict):
        raise ValueError("indications_kg must be a JSON object")
    checks = spec.get("checks", [])
    if not isinstance(checks,list) or any(not isinstance(row,dict) or set(row)!={"check_id","reference_kg","indicated_kg"} for row in checks):
        raise ValueError("invalid scale reference check")
    spec["checks"] = tuple(ScaleCheck(**row) for row in checks)
    scale = ScaleOffset(**spec)
    if clock is not None and scale.run_id != clock.run_id:
        raise ValueError("scale_offset belongs to another clock run")
    return scale


def load_outlet_weighing(folder, *, clock=None):
    path = Path(folder) / "outlet_weighing.json"
    if not path.exists():
        return None
    spec = _measurement_json(path)
    if (not isinstance(spec, dict) or not {"run_id", "source"} <= spec.keys()
            or spec.keys() - {"run_id", "source", "reject_kg", "product_kg"}
            or any(value is None for value in spec.values())):
        raise ValueError("outlet_weighing.json requires run_id, source and one or both net kg intervals")
    ticket = OutletWeighing(**spec)
    if clock is not None and ticket.run_id != clock.run_id:
        raise ValueError("outlet weighing belongs to another clock run")
    return ticket


def load_observation_links(folder):
    path = Path(folder) / "observation_links.csv"
    if not path.exists():
        return None
    return [(int(r["frame"]), r["det_id"], r["object_id"]) for r in read_csv(path, LINK_FIELDS)]


def load_drive(folder, mode="auto", *, clock=None):
    if mode not in ("auto", "nominal", "feedback"):
        raise ValueError("motion must be auto, nominal or feedback")
    base = Path(folder)
    source, settings = base / "drive_encoder.csv", base / "motion.json"
    if mode == "nominal":
        return None
    if not source.exists():
        if mode == "feedback" or settings.exists():
            raise ValueError("feedback motion requires drive_encoder.csv")
        return None
    limits = MotionLimits(**read_json(settings)) if settings.exists() else MotionLimits()
    rows = _timed_csv(source, DRIVE_FIELDS, clock)
    return DriveFeed((DriveSample(*(row[k] for k in DRIVE_FIELDS)) for row in rows), limits)


def load_encoder(folder, cfg, *, clock=None):
    path = Path(folder) / "encoder.csv"
    declaration = Path(folder) / "reference_limit.json"
    limits = {}
    if declaration.exists():
        if not path.exists():
            raise ValueError("reference_limit.json requires an independent encoder.csv")
        spec = read_json(declaration)
        if (not isinstance(spec, dict) or spec.get("max_speed_m_s") is None
                or set(spec) - {"max_speed_m_s", "source"}):
            raise ValueError("reference_limit.json requires max_speed_m_s and optionally source")
        limits = {"max_speed_m_s": spec["max_speed_m_s"], "limit_source": spec.get("source")}
    if not path.exists():
        return None
    cols = ("t_s", "distance_m")
    rows = _timed_csv(path, cols, clock)
    return EncoderTrace(((r["t_s"], r["distance_m"]) for r in rows), cfg.encoder_max_gap_s, **limits)


def save_scene(folder, frames, truth, cfg):
    frames = tuple(frames)
    folder.mkdir()
    write_json(folder / "config.json", asdict(cfg))
    write_csv(folder / "frames.csv", FRAME, (dict(zip(FRAME, (f.id, f.capture, f.ready))) for f in frames))
    write_csv(folder / "detections.csv", DET,
              (dict(zip(DET, (f.id, b.id, b.label, b.score, b.x, b.y, b.width, b.height)))
               for f in frames for b in f.boxes))
    if truth is not None:
        truth = tuple(truth)
        extras = tuple(k for k in ("run_id", "mass_kg", "mass_low_kg", "mass_high_kg", "mass_source")
                       if any(getattr(o, k) is not None for o in truth))
        columns = TRUTH + extras
        def reference_rows():
            for obj in truth:
                row = dict(object_id=obj.id, label=obj.label, zero_s=obj.zero_s, y_m=obj.y)
                row.update({key: getattr(obj, key) for key in extras})
                if obj.mass_kg is not None and obj.exact_mass_kg != Fraction(str(obj.mass_kg)):
                    row["mass_kg"] = obj._mass_text
                yield row
        write_csv(folder / "truth.csv", columns, reference_rows())


def _save_observed_policy(folder, plan):
    policy = plan["observed_policy"] or plan["verified_observed_policy"]
    if policy is None:
        return
    prefix = "" if plan["observed_policy"] else "verified_"
    nodes, transitions, bounds = [], [], []
    costed = plan.get("timing_model")=="costed_capture_scenarios"
    for state in policy["nodes"]:
        i = state["node"]
        nodes.append(dict(node=i, action=state["kind"], object_id=state.get("object_id"),
                          source_id=state.get("source_id"),
                          compatible_scenarios=json.dumps(state["compatible_scenarios"],ensure_ascii=False),
                          worst_remaining_s=state["worst_remaining_s"], max_remaining_checks=state["max_remaining_checks"],
                          conclusion=state["possible_outcomes"][0] if state["kind"]=="conclusion" else None))
        if costed:
            nodes[-1].update(armed_sources=json.dumps(state["armed_sources"],ensure_ascii=False),
                             captures_left=state["captures_left"],max_remaining_captures=state["max_remaining_captures"],
                             setup_bound_s=state.get("setup_bound_s"),record_bound_s=state.get("record_bound_s"))
        if "ready_sources" in plan or costed:
            nodes[-1]["timing_observation"] = state.get("timing_observation")
        for name, values in state.get("time_bounds",{}).items():
            bounds.append(dict(node=i,scenario_id=name,**values))
        for edge in state.get("transitions",[]):
            row = dict(node=i, **edge)
            row["compatible_scenarios"] = json.dumps(edge["compatible_scenarios"],ensure_ascii=False)
            transitions.append(row)
    write_csv(folder/(prefix+"policy_nodes.csv"),tuple(nodes[0]),nodes)
    write_csv(folder/(prefix+"policy_transitions.csv"),("node","outlet","compatible_scenarios","max_opening_s",
              "max_reading_s","max_step_s","next_node","worst_within_class_s")+(("max_clip_s",) if costed else ()),transitions)
    write_csv(folder/(prefix+"policy_bounds.csv"),("node","scenario_id","opening_s","product_read_s","reject_read_s"),bounds)

    if costed:
        from .capture_session import CAPTURE_WITNESS_FIELDS, witness_rows
        write_csv(folder/(prefix+"capture_witness.csv"),CAPTURE_WITNESS_FIELDS,witness_rows(plan,policy["worst_case_witness"]))



def save_deadline_report(folder, plan):
    """Human-readable policy actions and disjoint terminal evidence alongside the full JSON."""
    folder = Path(folder)
    write_json(folder / "deadline_plan.json", plan)
    actions, leaves = _deadline_tables(plan["nodes"])
    write_csv(folder/"deadline_actions.csv", ("node","prior_outlets","inspect_id","observed_outlet","next_node",
              "finish_by_s","next_action","next_id"), actions)
    write_csv(folder/"deadline_leaves.csv", ("node","checked_outlets","action","assignments","outcomes",
              "fraction_min","fraction_max","empty_possible","latest_elapsed_s","reason","extra_s_to_start_one_check",
              "earliest_check_ids","sufficient_mass_check"), leaves)

    if "priority_review" in plan:
        info = plan["priority_review"]
        write_csv(folder/"priority_sensitivity.csv", ("policy_id","above_weight_min","min_inclusive",
                  "above_weight_max","max_inclusive","scope"),
                  (dict(row,scope=info["sensitivity_scope"]) for row in info["above_weight_ranges"]))
        frontier, all_actions, all_leaves = [], [], []
        for policy in info["policies"]:
            entry = {k:v for k,v in policy.items() if k not in ("nodes","counts")}
            frontier.append({**entry,**policy["counts"]})
            actions, leaves = _deadline_tables(policy["nodes"])
            all_actions.extend(dict(policy_id=policy["policy_id"],**row) for row in actions)
            all_leaves.extend(dict(policy_id=policy["policy_id"],**row) for row in leaves)
        write_csv(folder/"priority_frontier.csv", ("policy_id","above_limit","at_or_below_limit","empty_product",
                  "certified_assignments","score","latest_finish_s","first_object_id","worst_checks","at_requested_frontier",
                  "fits_requested_deadline","evaluated_cutoff_s","meets_minimum","selected_at_deadline","earliest_witness"),frontier)
        write_csv(folder/"priority_actions.csv", ("policy_id","node","prior_outlets","inspect_id","observed_outlet",
                  "next_node","finish_by_s","next_action","next_id"),all_actions)
        write_csv(folder/"priority_leaves.csv", ("policy_id","node","checked_outlets","action","assignments","outcomes",
                  "fraction_min","fraction_max","empty_possible","latest_elapsed_s","reason","extra_s_to_start_one_check",
                  "earliest_check_ids","sufficient_mass_check"),all_leaves)


def _deadline_tables(states):
    nodes = {n["node"]: n for n in states}
    actions, leaves = [], []
    for n in nodes.values():
        signature = json.dumps(n["checked"], ensure_ascii=False, sort_keys=True)
        if n["kind"] == "inspect":
            for outcome, child_id in n["branches"].items():
                child = nodes[child_id]
                actions.append(dict(node=n["node"], prior_outlets=signature, inspect_id=n["object_id"],
                    observed_outlet=outcome, next_node=child_id,
                    finish_by_s=json.dumps(child["finish_by_s"], ensure_ascii=False, sort_keys=True),
                    next_action=child["kind"], next_id=child["object_id"]))
        else:
            bounds = n["bounds"]
            leaves.append(dict(node=n["node"], checked_outlets=signature, action=n["kind"],
                assignments=n["feasible_assignments"], outcomes=json.dumps(n["possible_outcomes"]),
                fraction_min=bounds["lower"], fraction_max=bounds["upper"], empty_possible=bounds["undefined_possible"],
                latest_elapsed_s=n["worst_terminal_elapsed_s"], reason=n["reason"],
                extra_s_to_start_one_check=n["extra_s_to_start_one_check"], earliest_check_ids=json.dumps(n["earliest_check_ids"]),
                sufficient_mass_check=json.dumps(n["mass_check"],ensure_ascii=False) if n["mass_check"] else None))
    return actions, leaves


def save_inspection_report(folder, plan):
    write_json(folder / "plan.json", plan)
    if "capture_session" in plan:
        from .capture_session import CAPTURE_FIELDS
        session = plan["capture_session"]
        write_json(folder/"capture_session.json",{k:v for k,v in session.items() if k!="history_steps"})
        rows = [dict(row,compatible_after=json.dumps(row["compatible_after"],ensure_ascii=False)) for row in session["history_steps"]]
        write_csv(folder/"capture_history.csv",CAPTURE_FIELDS,rows)
    if "session" in plan:
        from .observed_session import HISTORY_FIELDS
        session = plan["session"]
        write_json(folder/"session.json",{k:v for k,v in session.items() if k!="history_steps"})
        rows = [dict(step, compatible_before=json.dumps(step["compatible_before"],ensure_ascii=False),
                     compatible_after=json.dumps(step["compatible_after"],ensure_ascii=False)) for step in session["history_steps"]]
        extra = ("timing_observation","active_s") if "ready_sources" in session else ()
        write_csv(folder/"history_steps.csv",HISTORY_FIELDS+extra,rows)
    if plan.get("timing_model") in ("observed_session_scenarios","costed_capture_scenarios"):
        _save_observed_policy(folder,plan)
        return
    tree = plan["tree"] or plan.get("verified_tree")
    if tree is None:
        return
    checklist_name = "checklist.csv" if plan["tree"] is not None else "verified_checklist.csv"
    nodes = [tree]
    rows = []
    scenario_rows = []
    for step, node in enumerate(nodes, start=1):
        bounds = node["bounds"]
        row = dict(step=step, action=node["kind"], object_id=node.get("object_id"),
                   if_product=None, if_reject=None, conclusion=None,
                   feasible_assignments=node["feasible_assignments"], lower_target_fraction=bounds["lower"],
                   upper_target_fraction=bounds["upper"], empty_product_possible=bounds["undefined_possible"])
        if "scenario_times" in node:
            row.update(source_id=node.get("source_id"), worst_finish_s=node["worst_finish_s"])
            for name, times in node["scenario_times"].items():
                scenario_rows.append(dict(step=step, scenario_id=name, object_id=node.get("object_id"),
                                          source_id=node.get("source_id"), **times))
        if "elapsed_before_s" in node:
            row.update({field:node.get(field) for field in ("source_id", "opening_s", "product_read_s",
                       "reject_read_s", "elapsed_before_s", "worst_remaining_s")})
        if node["kind"] == "inspect":
            for outlet in ("product", "reject"):
                nodes.append(node["branches"][outlet])
                row["if_" + outlet] = len(nodes)
        else:
            row["conclusion"], = node["possible_outcomes"]
        rows.append(row)
    write_csv(folder / checklist_name, tuple(rows[0]), rows)
    if scenario_rows:
        timing_name = "scenario_times.csv" if plan["tree"] is not None else "verified_scenario_times.csv"
        fields = ("step", "scenario_id", "object_id", "source_id", "elapsed_before_s", "opening_s",
                  "product_read_s", "reject_read_s", "worst_remaining_s", "worst_finish_s", "critical_outlet")
        write_csv(folder / timing_name, fields, scenario_rows)


def save_outlet_report(folder, assessment, geometry=None):
    geometry = geometry or {}
    extra = tuple(f"geometry_{policy}" for policy in geometry)
    rows = []
    for obj in assessment.objects:
        row = dict(obj, event_ids=json.dumps(obj["event_ids"], ensure_ascii=False))
        for policy, statuses in geometry.items():
            row[f"geometry_{policy}"] = statuses[row["object_id"]]
        rows.append(row)
    interval_fields = ("mass_low_kg", "mass_high_kg", "mass_source") if any("mass_low_kg" in r for r in rows) else ()
    scale_fields = ("scale_id","indicated_mass_kg","effective_low_kg","effective_high_kg") if any("scale_id" in r for r in rows) else ()
    write_csv(folder / "objects.csv", OUTLET_OBJECT_FIELDS + interval_fields + scale_fields + extra, rows)
    write_csv(folder / "events.csv", OUTLET_EVENT_FIELDS, assessment.events)
    write_json(folder / "summary.json", assessment.summary)
    if assessment.balance is not None:
        audit = assessment.balance
        sub = folder / "mass_balance"
        sub.mkdir()
        write_json(sub / "summary.json", audit.summary)
        write_csv(sub / "routes.csv", ROUTE_FIELDS, audit.routes)
        scale_mode = audit.summary.get("mass_model") == "shared_additive_correction"
        interval_mode = scale_mode or audit.summary.get("mass_model") == "independent_closed_intervals"
        witness_fields = BALANCE_WITNESS_FIELDS + (("object_masses_kg",) if interval_mode else ())
        if scale_mode:
            witness_fields += ("correction_kg",)
        witnesses = []
        for row in audit.witnesses:
            record = dict(row, rejected_ids=json.dumps(row["rejected_ids"], ensure_ascii=False))
            if interval_mode:
                record["object_masses_kg"] = json.dumps(row["object_masses_kg"], ensure_ascii=False, sort_keys=True)
            witnesses.append(record)
        write_csv(sub / "extrema.csv", witness_fields, witnesses)


def _save_joint(folder, result):
    folder.mkdir()
    write_json(folder/"summary.json", result.summary)
    fields = POSITION_FIELDS + (("position_denominator",) if "coordinate_encoding" in result.summary else ())
    write_csv(folder/"positions.csv", fields, result.positions)
    write_csv(folder/"credits.csv", CREDIT_FIELDS, result.credits)
    write_csv(folder/"conflicts.csv", CONFLICT_FIELDS, result.conflicts)
    if result.segments is not None:
        write_csv(folder/"segments.csv", SEGMENT_FIELDS, result.segments)


def _save_coverage(folder, audit):
    folder.mkdir()
    contact_rows = (dict(c, possible_ids=json.dumps(c["possible_ids"], ensure_ascii=False),
                         always_in_gate_ids=json.dumps(c["always_in_gate_ids"], ensure_ascii=False))
                    for c in audit.contacts)
    write_csv(folder / "contacts.csv", reference_coverage.CONTACT_FIELDS, contact_rows)
    write_csv(folder / "objects.csv", reference_coverage.OBJECT_FIELDS, audit.objects)
    write_csv(folder / "candidates.csv", reference_coverage.PAIR_FIELDS, audit.candidates)
    write_csv(folder / "upper_matching.csv", reference_coverage.MATCH_FIELDS, audit.matching)
    write_json(folder / "summary.json", audit.summary)


def _run_policy(frames, delivery, truth, cfg, policy, encoder, observation_tracks=None, *, drive=None, motion_audit=None, coverage_audit=False, joint_nodes=None):
    if encoder is not None and encoder.speed_limit is not None and truth is None:
        raise ValueError("a speed-bounded reference audit requires truth.csv")
    if (coverage_audit or joint_nodes is not None) and (truth is None or encoder is None):
        raise ValueError("reference coverage requires truth.csv and an independent encoder.csv")
    decisions, audit, kept = _schedule(delivery.frames, cfg, policy, observation_tracks,
                                       drive=drive, motion_audit=motion_audit)
    summary = {"policy": policy, "association_method": cfg.association_method,
               "frames": len(frames), "raw_boxes": sum(len(f.boxes) for f in frames),
               "kept_boxes": kept, "tracks": len(audit), "reservations": len(decisions),
               "lateral_roundtrip_m": sum(d.lateral_roundtrip_m for d in decisions),
               "scored": False, "evaluation_status": "no_reference", "reference_motion": None,
               "frame_delivery": cfg.frame_delivery, "processed_frames": len(delivery.frames),
               "stale_frames": len(frames) - len(delivery.frames),
               "buffered_frames": sum(t.status == "buffered" for t in delivery.timings),
               "max_added_wait_s": max((t.added_wait_s or 0.0 for t in delivery.timings), default=0.0)}
    if drive is not None:
        summary.update(planning_motion="received_encoder", motion_packets=len(drive.arrivals),
                       motion_limits=asdict(drive.limits))
    result = None
    if truth is not None:
        result = assess(decisions, truth, cfg, encoder=encoder, require_encoder=drive is not None,
                        coverage_audit=coverage_audit, joint_nodes=joint_nodes)
        summary.update(result.stats)
    return summary, decisions, audit, result


def analyse(frames, truth, cfg, policy, *, encoder=None, drive=None, motion_audit=None, coverage_audit=False, joint_nodes=None):
    """Keep the four-result Python interface from v0.1."""
    frames = tuple(frames)
    delivery = prepare_delivery(frames, cfg.frame_delivery)
    summary, decisions, audit, result = _run_policy(frames, delivery, truth, cfg, policy, encoder,
                                                  drive=drive, motion_audit=motion_audit, coverage_audit=coverage_audit, joint_nodes=joint_nodes)
    return summary, decisions, audit, result.contacts if result is not None else []


def save_replay(folder, frames, truth, cfg, *, encoder=None, observation_links=None, outlet_events=None, drive=None, coverage_audit=False, joint_nodes=None, weighing=None, balance_budget=DEFAULT_BUDGET, scale_offset=None):
    frames = tuple(frames)
    truth = tuple(truth) if truth is not None else None
    delivery = prepare_delivery(frames, cfg.frame_delivery)
    linked = validate_links(observation_links, frames, truth) if observation_links is not None else None
    outlets = None
    if outlet_events is not None or weighing is not None or scale_offset is not None or any(o.mass_low_kg is not None for o in truth or ()):
        outlets = assess_outlets(truth, () if outlet_events is None else outlet_events, cfg,
                                 weighing=weighing, balance_budget=balance_budget, scale_offset=scale_offset)
    geometry = {}
    write_csv(folder / "frame_timing.csv", [f.name for f in fields(FrameTiming)], map(asdict, delivery.timings))
    reports = []
    for policy in POLICIES:
        out = folder / policy
        out.mkdir()
        observed_tracks = {} if linked is not None else None
        motion = MotionAudit() if drive is not None else None
        summary, decisions, audit, result = _run_policy(frames, delivery, truth, cfg, policy, encoder,
                                                       observed_tracks, drive=drive, motion_audit=motion,
                                                       coverage_audit=coverage_audit, joint_nodes=joint_nodes)
        if motion is not None:
            write_csv(out / "motion_events.csv", MOTION_FIELDS, motion.changes)
            write_csv(out / "motion_tracking.csv", LINK_TIMING_FIELDS, motion.tracking)
        write_csv(out / "decisions.csv", [f.name for f in fields(Decision)], (asdict(d) for d in decisions))
        write_csv(out / "tracks.csv", ["track_id", "last_label", "hits", "last_capture_s", "confirmed_ready_s",
                                      "first_feasible_ready_s", "status"], audit)
        if result is not None:
            if result.coverage is not None:
                _save_coverage(out / "reference_coverage", result.coverage)
            if result.joint is not None:
                _save_joint(out / "joint_geometry", result.joint)
            if outlets is not None:
                geometry[policy] = {row["object_id"]: row["status"] for row in result.objects}
            write_csv(out / "upper_bound_witness.csv", WITNESS_FIELDS, result.upper_bound_witness)
            rows = (dict(row, candidate_ids=json.dumps(row["candidate_ids"], ensure_ascii=False))
                    for row in result.contacts)
            write_csv(out / "contacts.csv", CONTACT_FIELDS, rows)
            if linked is None:
                write_csv(out / "objects.csv", OBJECT_FIELDS, result.objects)
            else:
                evidence, objects = trace_links(linked, delivery.timings, observed_tracks, cfg, decisions, audit, result)
                for row in evidence:
                    row["contact_candidate_ids"] = json.dumps(row["contact_candidate_ids"], ensure_ascii=False)
                for row in objects:
                    row["linked_track_ids"] = json.dumps(row["linked_track_ids"])
                write_csv(out / "observation_evidence.csv", EVIDENCE_FIELDS, evidence)
                write_csv(out / "objects.csv", OBJECT_FIELDS + OBJECT_LINK_FIELDS, objects)
        reports.append(summary)
    if outlets is not None:
        directory = folder / "outlets"
        directory.mkdir()
        save_outlet_report(directory, outlets, geometry)
    write_json(folder / "summary.json", reports)
    return reports
