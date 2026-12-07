"""Console entry points."""
import argparse
import json
from dataclasses import replace
from pathlib import Path
from . import __version__
from .clocks import SCENARIOS
from .clockio import export_aligned, open_clock
from .adapters import audit_power_files, from_coco, plane_report, summarize_telemetry
from .files import (analyse, load_drive, load_encoder, load_observation_links, load_outlet_events, load_reference,
                    load_scene, new_output, read_csv, read_json, save_deadline_report, save_inspection_report, save_outlet_report, save_replay, save_scene,
                    write_csv, write_json)
from .jointio import verify_joint
from .model import Config
from .outlets import assess_outlets
from .inspection_log import LOG_FIELDS, SCENARIO_STEP_FIELDS, STEP_FIELDS, audit_inspection_log
from .inspection_time import load_inspection_times
from .capture import CAPTURE_RULES, compare_capture_policies, read_capture_costs
from .capture_session import CAPTURE_FIELDS, CAPTURE_LOG_FIELDS
from .logging_design import compare_ready_sources
from .observed_session import TRACE_FIELDS, resume_outlet_checks
from .inspection import DEFAULT_PLAN_BUDGET, plan_outlet_checks
from .deadline import DEFAULT_DEADLINE_STATES, HISTORY_FIELDS as DEADLINE_LOG_FIELDS, plan_deadline_checks
from .priority import read_priorities
from .review_cohort import audit_reviews, save_review_audit
from .balance import DEFAULT_BUDGET
from .files import load_outlet_weighing, load_scale_offset
from .replay import POLICIES
from .synthetic import REGIMES, scene


def build_parser():
    p = argparse.ArgumentParser(description="Replay conveyor picks offline from detector outputs")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="generate and replay a synthetic scene")
    demo.add_argument("output", type=Path)
    demo.add_argument("--seed", type=int, default=17)
    demo.add_argument("--objects", type=int, default=80)
    demo.add_argument("--regime", choices=REGIMES, default="burst")
    run = sub.add_parser("replay", help="compare all three policies on a supplied scene directory")
    run.add_argument("scene", type=Path)
    run.add_argument("output", type=Path)
    run.add_argument("--frame-delivery", choices=("strict", "buffer", "drop_stale"),
                     help="override the scene's detector result delivery rule")
    run.add_argument("--motion", choices=("auto", "nominal", "feedback"), default="auto",
                     help="use received drive packets when present, or explicitly select a planning model")
    run.add_argument("--audit-coverage", action="store_true",
                     help="also export per-reservation reference bounds on a fully scored encoder run")
    run.add_argument("--joint-nodes", type=int, help="joint matching search node budget; also audit complete inputs")
    check = sub.add_parser("verify-joint", help="check one common trajectory and its credited objects")
    check.add_argument("scene", type=Path)
    check.add_argument("replay_folder", type=Path)
    check.add_argument("--policy", choices=POLICIES, default="deadline")
    check.add_argument("--recompute", action="store_true", help="repeat the search and compare its summary and conflicts")
    run.add_argument("--input-space", choices=("auto", "belt", "pixels"), default="auto",
                     help="read metric CSV, project pixel boxes, or prefer the CSV when both exist")
    plane = sub.add_parser("calibrate-plane", help="fit or audit a planar pixel-to-belt map with held-out landmarks")
    plane.add_argument("points", type=Path)
    plane.add_argument("settings", type=Path, help="JSON with labels and, for an audit, pixel_to_belt")
    plane.add_argument("output", type=Path, help="new directory for per-point evidence and accepted calibration")
    plane.add_argument("--max-error-m", type=float, required=True, help="maximum Euclidean point error, in metres")
    mode = plane.add_mutually_exclusive_group()
    mode.add_argument("--audit-existing", action="store_true", help="check the supplied matrix without fitting")
    mode.add_argument("--allow-one-outlier", action="store_true", help="try omitting one fit landmark")
    outlets = sub.add_parser("outlets", help="audit terminal outlets for one recorded passage cohort")
    outlets.add_argument("scene", type=Path)
    outlets.add_argument("output", type=Path)
    plan = sub.add_parser("plan-outlet-checks", help="plan independent outlet checks for a product target-mass limit")
    plan.add_argument("scene", type=Path)
    plan.add_argument("output", type=Path)
    plan.add_argument("--limit", required=True, help="inclusive upper mass fraction, e.g. 0.65 or 13/20")
    plan.add_argument("--inspect-id", action="append", help="ID available for a new independent check; repeat as needed")
    plan.add_argument("--reviewed-product", action="append", default=[], metavar="ID", help="ID independently confirmed in product")
    plan.add_argument("--reviewed-reject", action="append", default=[], metavar="ID", help="ID independently confirmed in reject")
    plan.add_argument("--times", type=Path, help="JSON with one duration profile or named whole-session timing scenarios")
    plan.add_argument("--opened-source", action="append", default=[], metavar="ID", help="source already open for this session")
    logging = plan.add_mutually_exclusive_group()
    logging.add_argument("--observe-times", action="store_true", help="condition future checks on measured opening and reading times")
    logging.add_argument("--total-times", action="store_true", help="use total active duration at every source")
    logging.add_argument("--ready-source", action="append", metavar="ID",
                         help="source with separate opening and reading times; repeat for more sources, all others log totals")
    logging.add_argument("--compare-ready-sources", action="store_true",
                         help="compare where a clip-ready timestamp is needed to meet --time-limit-s")
    logging.add_argument("--capture-costs", type=Path, help="JSON with setup and per-event work bounds for optional timestamp requests")
    plan.add_argument("--capture-rule", choices=CAPTURE_RULES, default="adaptive", help="choose when to request timestamps on equipped sources")
    plan.add_argument("--armed-source", action="append", default=[], metavar="ID", help="timestamp recorder already set up, independent of an open clip")
    plan.add_argument("--max-captures",type=int,help="maximum requested ready timestamps along a path")
    plan.add_argument("--compare-capture",action="store_true",help="compare never, always and adaptive timestamp capture")
    plan.add_argument("--layout-budget", type=int, help="maximum source layouts to evaluate in a comparison (default 64)")
    plan.add_argument("--policy-budget", type=int, help="maximum observation-policy subproblems and timing-corner trials")
    logs = plan.add_mutually_exclusive_group()
    logs.add_argument("--review-log", type=Path, help="follow or audit a policy with a separate stopwatch CSV")
    logs.add_argument("--resume-log", type=Path, help="replan from any independent history; limits then cover the entire session")
    plan.add_argument("--time-limit-s", help="inclusive time allowance in additional seconds, compared to the plan")
    plan.add_argument("--max-checks", type=int, help="maximum number of additional checks allowed on any branch")
    plan.add_argument("--plan-budget", type=int, default=DEFAULT_PLAN_BUDGET, help="maximum number of distinct conditional balances")
    audit = sub.add_parser("audit-reviews", help="compare issued checklists with recorded work and independent closing measurements, including shared scale sessions and recorded tare resets")
    audit.add_argument("manifest", type=Path)
    audit.add_argument("output", type=Path)
    audit.add_argument("--all-batches", action="store_true", help="format 1: include unresolved closing records and rank follow-ups; formats 2 and 3 include every batch")
    deadline = sub.add_parser("plan-deadline", help="maximize batch routings decided before a hard wall-clock cutoff")
    deadline.add_argument("scene", type=Path)
    deadline.add_argument("output", type=Path)
    deadline.add_argument("--limit", required=True, help="inclusive product gangue mass fraction limit")
    deadline.add_argument("--times", required=True, type=Path, help="one timing profile or named persistent scenarios")
    deadline.add_argument("--deadline-s", required=True, help="inclusive wall-clock cutoff from session start")
    deadline.add_argument("--wait-s", default="0", help="maximum idle seconds before each new check, including the first")
    deadline.add_argument("--as-of-s", help="elapsed time now, at or after the last logged check")
    deadline.add_argument("--history", type=Path, help="restart from start/end or paid review CSV on the session clock")
    deadline.add_argument("--inspect-id", action="append", help="object eligible for a new outlet check, repeatable")
    deadline.add_argument("--reviewed-product", action="append", default=[], metavar="ID")
    deadline.add_argument("--reviewed-reject", action="append", default=[], metavar="ID")
    deadline.add_argument("--opened-source", action="append", default=[], metavar="ID")
    deadline.add_argument("--max-checks", type=int, help="session-wide check count, including recorded history")
    deadline.add_argument("--plan-budget", type=int, default=DEFAULT_PLAN_BUDGET, help="maximum conditional material balances")
    deadline.add_argument("--policy-budget", type=int, default=DEFAULT_DEADLINE_STATES, help="maximum new policy states")
    deadline.add_argument("--priorities", type=Path, help="JSON with per-outcome weights and optional minimum certified counts")
    deadline.add_argument("--search-until-s", help="also look for the first time joint minimums can be met, without moving the deadline")
    deadline.add_argument("--frontier-budget", type=int, help="maximum pairs of partial checklists to combine for priority planning")
    for command in (outlets, run, plan, deadline):
        command.add_argument("--balance-budget", type=int, default=DEFAULT_BUDGET,
                             help="maximum split transitions for an optional outlet weighing")
    study = sub.add_parser("study", help="write paired results for two synthetic arrival regimes")
    study.add_argument("output", type=Path)
    study.add_argument("--seeds", type=int, default=20, help="seeds 0 through N-1")
    study.add_argument("--objects", type=int, default=80)
    study.add_argument("--compare-association", action="store_true",
                       help="pair greedy and optimal assignments on each identical stream")
    coco = sub.add_parser("from-coco", help="convert pixel boxes into calibrated detection rows")
    coco.add_argument("results", type=Path)
    coco.add_argument("calibration", type=Path)
    coco.add_argument("output", type=Path)
    tel = sub.add_parser("telemetry", help="summarize tagged samples over their sampled span")
    tel.add_argument("samples", type=Path)
    tel.add_argument("output", type=Path)
    tel.add_argument("--max-gap-s", type=float, default=0.25,
                     help="largest time gap allowed for energy integration (seconds)")
    power = sub.add_parser("power-audit", help="integrate a signed power channel over recorded controller cycles")
    power.add_argument("samples", type=Path, help="continuous meter CSV")
    power.add_argument("cycles", type=Path, help="controller cycle boundaries CSV")
    power.add_argument("output", type=Path, help="new output directory")
    power.add_argument("--max-gap-s", type=float, default=0.25,
                       help="maximum original meter sampling interval eligible for interpolation, in seconds")
    align = sub.add_parser("align-clocks", help="export standard run inputs on the reference clock and their timing evidence")
    align.add_argument("scene", type=Path)
    align.add_argument("output", type=Path)
    for item in (align, run, outlets, plan, deadline, power, check):
        item.add_argument("--clock-scenario", choices=SCENARIOS,
                          help="coherent time map for declared clocks (default midpoint)")
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    rejected = False
    try:
        if getattr(args, "balance_budget", 0) < 0:
            raise ValueError("balance budget must be a nonnegative integer")
        if args.command == "verify-joint":
            result = verify_joint(args.scene, args.replay_folder, args.policy, clock_scenario=args.clock_scenario,
                                  recompute=args.recompute)
            print(json.dumps(result, sort_keys=True))
            return 0
        if args.command == "from-coco":
            from_coco(args.results, args.calibration, args.output)
        elif args.command == "telemetry":
            summarize_telemetry(args.samples, args.output, max_gap_s=args.max_gap_s)
        else:
            with new_output(args.output) as out:
                if args.command == "audit-reviews":
                    save_review_audit(out, audit_reviews(args.manifest, all_batches=args.all_batches))
                elif args.command == "calibrate-plane":
                    verdict = plane_report(args.points, args.settings, out, max_error_m=args.max_error_m,
                                           audit_existing=args.audit_existing, allow_one_outlier=args.allow_one_outlier)
                    rejected = not verdict["accepted"]
                elif args.command == "power-audit":
                    audit_power_files(args.samples, args.cycles, out, max_gap_s=args.max_gap_s,
                                      clock_scenario=args.clock_scenario)
                elif args.command == "align-clocks":
                    export_aligned(args.scene, out, args.clock_scenario)
                elif args.command == "demo":
                    inputs = scene(args.seed, args.objects, args.regime)
                    save_scene(out / "input", *inputs)
                    report = out / "results"
                    report.mkdir()
                    save_replay(report, *inputs)
                    write_json(out / "origin.json", {"kind": "synthetic", "seed": args.seed,
                               "objects": args.objects, "regime": args.regime, "version": __version__})
                elif args.command == "replay":
                    clock = open_clock(args.scene, args.clock_scenario)
                    frames, truth, cfg = load_scene(args.scene, frame_delivery=args.frame_delivery, clock=clock, input_space=args.input_space)
                    save_replay(out, frames, truth, cfg, encoder=load_encoder(args.scene, cfg, clock=clock),
                                drive=load_drive(args.scene, args.motion, clock=clock), coverage_audit=args.audit_coverage,
                                joint_nodes=args.joint_nodes,
                                observation_links=load_observation_links(args.scene),
                                outlet_events=load_outlet_events(args.scene, clock=clock),
                                weighing=load_outlet_weighing(args.scene, clock=clock), balance_budget=args.balance_budget,
                                scale_offset=load_scale_offset(args.scene, clock=clock))
                    if clock is not None:
                        clock.write_evidence(out / "clock_audit")
                elif args.command in ("outlets", "plan-outlet-checks", "plan-deadline"):
                    clock = open_clock(args.scene, args.clock_scenario)
                    events = load_outlet_events(args.scene, clock=clock)
                    weighing = load_outlet_weighing(args.scene, clock=clock)
                    scale = load_scale_offset(args.scene, clock=clock)
                    truth = load_reference(args.scene, clock=clock)
                    config_file = args.scene / "config.json"
                    cfg = Config(**read_json(config_file)) if config_file.exists() else Config()
                    if args.command != "outlets":
                        reviewed = [(oid, outlet) for outlet, ids in (("product", args.reviewed_product),
                                    ("reject", args.reviewed_reject)) for oid in ids]
                    if args.command == "plan-deadline":
                        report = plan_deadline_checks(truth, events or (), cfg, limit=args.limit,
                            timing=load_inspection_times(args.times), deadline_s=args.deadline_s, wait_s=args.wait_s,
                            history=read_csv(args.history, DEADLINE_LOG_FIELDS) if args.history else (),
                            as_of_s=args.as_of_s, eligible_ids=args.inspect_id, reviewed=reviewed,
                            opened_sources=args.opened_source, max_checks=args.max_checks, weighing=weighing,
                            scale_offset=scale, plan_budget=args.plan_budget, balance_budget=args.balance_budget,
                            policy_budget=args.policy_budget,
                            priorities=read_priorities(args.priorities) if args.priorities else None,
                            search_until_s=args.search_until_s, frontier_budget=args.frontier_budget)
                        save_deadline_report(out, report)
                    elif args.command == "plan-outlet-checks":
                        settings = dict(limit=args.limit, weighing=weighing, scale_offset=scale,
                                        eligible_ids=args.inspect_id, reviewed=reviewed, balance_budget=args.balance_budget,
                                        plan_budget=args.plan_budget, timing=load_inspection_times(args.times) if args.times else None,
                                        opened_sources=args.opened_source, time_limit_s=args.time_limit_s,
                                        max_checks=args.max_checks, policy_budget=args.policy_budget)
                        if args.capture_costs is not None:
                            if not args.times:
                                raise ValueError("--capture-costs requires --times with named scenarios")
                            settings.update(capture_costs=read_capture_costs(args.capture_costs),armed_sources=args.armed_source,
                                            max_captures=args.max_captures)
                        elif args.compare_capture or args.capture_rule!="adaptive" or args.armed_source or args.max_captures is not None:
                            raise ValueError("capture options require --capture-costs")
                        if args.layout_budget is not None and not args.compare_ready_sources:
                            raise ValueError("--layout-budget requires --compare-ready-sources")
                        if args.compare_capture:
                            if args.review_log or args.resume_log or args.capture_rule!="adaptive":
                                raise ValueError("--compare-capture evaluates all rules before any history")
                            report = compare_capture_policies(truth,events or (),cfg,**settings)
                            write_json(out/"capture_comparison.json",report)
                            write_csv(out/"capture_comparison.csv",tuple(report["policies"][0]),report["policies"])
                        elif args.compare_ready_sources:
                            if args.review_log or args.resume_log:
                                raise ValueError("compare source layouts before supplying a review or resumption log")
                            if not args.times or args.time_limit_s is None:
                                raise ValueError("--compare-ready-sources requires --times and --time-limit-s")
                            comparison = compare_ready_sources(truth,events or (),cfg,**settings,
                                layout_budget=64 if args.layout_budget is None else args.layout_budget)
                            write_json(out/"logging_design.json",comparison)
                            table = [dict(row,ready_sources=json.dumps(row["ready_sources"],ensure_ascii=False))
                                     for row in comparison["layouts"]]
                            write_csv(out/"logging_layouts.csv",tuple(table[0]),table)
                        else:
                            ready_sources = [] if args.total_times else args.ready_source
                            settings["ready_sources"] = ready_sources
                            fields_in = LOG_FIELDS if ready_sources is None else tuple(k for k in LOG_FIELDS if k!="ready_s")
                            if args.capture_costs is not None:
                                settings["capture_rule"] = args.capture_rule
                                fields_in = CAPTURE_LOG_FIELDS
                            if args.resume_log is not None:
                                if not args.times:
                                    raise ValueError("--resume-log requires --times with named scenarios")
                                result = resume_outlet_checks(truth,events or (),cfg,history=read_csv(args.resume_log,fields_in),
                                                              **settings)
                            else:
                                result = plan_outlet_checks(truth,events or (),cfg,observe_times=args.observe_times,**settings)
                            save_inspection_report(out, result)
                            if args.review_log is not None:
                                summary, steps = audit_inspection_log(result, read_csv(args.review_log, fields_in))
                                write_json(out / "timing_audit.json", summary)
                                fields = SCENARIO_STEP_FIELDS if "scenario_checks" in summary else STEP_FIELDS
                                if result.get("timing_model") == "observed_session_scenarios":
                                    fields = TRACE_FIELDS + (("timing_observation","active_s") if ready_sources is not None else ())
                                    steps = [dict(row, compatible_before=json.dumps(row["compatible_before"],ensure_ascii=False),
                                                  compatible_after=json.dumps(row["compatible_after"],ensure_ascii=False)) for row in steps]
                                if result.get("timing_model")=="costed_capture_scenarios":
                                    fields = CAPTURE_FIELDS
                                    steps = [dict(row,compatible_after=json.dumps(row["compatible_after"],ensure_ascii=False)) for row in steps]
                                write_csv(out / "timing_steps.csv", fields, steps)
                    else:
                        if scale is None and events is None and weighing is None and not any(o.mass_low_kg is not None for o in truth or ()):
                            raise ValueError("outlets requires terminal events, bin weights, individual mass intervals or a declared scale")
                        assessment = assess_outlets(truth,
                                                   () if events is None else events, cfg,
                                                   weighing=weighing, balance_budget=args.balance_budget, scale_offset=scale)
                        save_outlet_report(out, assessment)
                    if clock is not None:
                        clock.write_evidence(out / "clock_audit")
                else:
                    if args.seeds < 1:
                        raise ValueError("--seeds must be positive")
                    rows = []
                    for regime in REGIMES:
                        for seed in range(args.seeds):
                            frames, truth, cfg = scene(seed, args.objects, regime)
                            methods = ("greedy", "optimal") if args.compare_association else (cfg.association_method,)
                            for method in methods:
                                settings = replace(cfg, association_method=method)
                                for policy in POLICIES:
                                    summary, _, _, _ = analyse(frames, truth, settings, policy)
                                    rows.append({"regime": regime, "seed": seed, **summary})
                    write_csv(out / "paired.csv", list(rows[0]), rows)
                    write_json(out / "origin.json", {"kind": "synthetic", "seeds": args.seeds,
                               "objects_per_scene": args.objects, "compare_association": args.compare_association,
                               "version": __version__})
    except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
        parser.exit(2, f"ganguereplay: {exc}\n")
    print(args.output)
    if rejected:
        parser.exit(3, "ganguereplay: calibration rejected; see summary.json and landmarks.csv\n")
    return 0
