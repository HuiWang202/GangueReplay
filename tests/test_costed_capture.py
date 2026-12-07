import csv
import json
import unittest
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory

from ganguereplay import audit_inspection_log, compare_capture_policies, plan_outlet_checks, read_capture_costs, resume_outlet_checks
from ganguereplay.capture_session import witness_rows
from ganguereplay.cli import main
from ganguereplay.files import save_inspection_report
from test_review_logging import SCENE, RUN, args, inputs


def terms(setup=0,record=1):
    return dict(source="synthetic",run_id=RUN,sources={"local":dict(setup_s=setup,record_s=record)})


def options(**more):
    return {**inputs(),**dict(capture_costs=terms(),time_limit_s=12),**more}


def plan(**more):
    return plan_outlet_checks(*args(),**options(**more))


def compare(**more):
    return compare_capture_policies(*args(),**options(**more))


def resume(rows,**more):
    return resume_outlet_checks(*args(),history=rows,**options(**more))


def log(oid="C",out="reject",mode="components",start=0,ready=1,end=4,finish=5,begin=0):
    r=dict(run_id=RUN,object_id=oid,outlet=out,capture_mode=mode,work_start_s=str(begin),
           start_s=str(start),end_s=str(end),work_end_s=str(finish))
    if ready is not None:r["ready_s"]=str(ready)
    return r


class CostedCaptureTests(unittest.TestCase):
    def test_three_policies_include_logging_work(self):
        c=compare()
        self.assertEqual([(r["rule"],r["minimum_worst_s"],r["max_captures"]) for r in c["policies"]],
                         [("never","13",0),("always","14",3),("adaptive","12",1)])
        self.assertEqual((c["saved_vs_never_s"],c["saved_vs_always_s"]),("1","2"))

    def test_equal_two_second_threshold_selects_total(self):
        q=plan(capture_costs=terms(0,2));root=q["observed_policy"]["nodes"][0]
        self.assertEqual((root["object_id"],root["timing_observation"],root["worst_remaining_s"]),("B","total","13"))

    def test_exact_fraction_just_below_threshold(self):
        q=plan(capture_costs=terms("1/3","1666666/1000000"))
        root=q["observed_policy"]["nodes"][0]
        self.assertEqual(root["timing_observation"],"components")
        self.assertEqual(F(q["minimum_worst_case_s"]),11+F(1,3)+F(1666666,1000000))

    def test_setup_and_capture_charged_separately(self):
        q=plan(capture_costs=terms("3/2","3/4"))
        self.assertEqual(q["minimum_worst_case_s"],"13")
        hot=plan(capture_costs=terms("3/2","3/4"),armed_sources=["local"])
        self.assertEqual(hot["minimum_worst_case_s"],"47/4")
        self.assertEqual(hot["observed_policy"]["nodes"][0]["setup_bound_s"],"0")

    def test_armed_recorder_is_not_an_open_clip(self):
        q=plan(armed_sources=["local"])
        n=q["observed_policy"]["nodes"][0]
        self.assertEqual((n["armed_sources"],n["open_sources"]),(["local"],[]))
        self.assertEqual(n["time_bounds"]["slow_retrieval"]["opening_s"],"3")

    def test_open_clip_obviates_optional_split(self):
        q=plan(opened_sources=["local"])
        self.assertEqual(q["observed_policy"]["nodes"][0]["max_remaining_captures"],0)

    def test_uninstrumented_sources_only_return_totals(self):
        q=plan(capture_costs=dict(run_id=RUN,source="none",sources={}),capture_rule="always")
        self.assertEqual((q["minimum_worst_case_s"],q["observed_policy"]["nodes"][0]["max_remaining_captures"]),("13",0))

    def test_always_records_even_on_warm_clip(self):
        q=plan(capture_rule="always",opened_sources=["local"],capture_costs=terms(2,1))
        for n in q["observed_policy"]["nodes"]:
            if n.get("source_id")=="local":
                self.assertEqual(n["record_bound_s"],"1")
                self.assertEqual(n["setup_bound_s"],"0" if "local" in n["armed_sources"] else "2")

    def test_marker_cap_zero_recovers_total_policy(self):
        self.assertEqual(plan(max_captures=0)["minimum_worst_case_s"],"13")

    def test_always_rule_can_fail_count_cap(self):
        q=compare(max_captures=1)
        self.assertEqual(q["policies"][1]["status"],"no_plan_within_review_caps")
        self.assertIsNone(q["saved_vs_always_s"])
        self.assertEqual(q["policies"][2]["minimum_worst_s"],"12")

    def test_bounded_search_keeps_a_witness_without_optimality(self):
        q=plan(plan_budget=32)
        self.assertIsNone(q["minimum_worst_case_s"])
        self.assertEqual(q["time_limit_verdict"],"undetermined")
        self.assertIsNotNone(q["verified_observed_policy"])

    def test_zero_budget_does_not_certify_failure(self):
        q=plan(policy_budget=0)
        self.assertIsNone(q["verified_worst_case_s"])
        self.assertEqual(q["time_limit_verdict"],"undetermined")

    def test_root_already_decided_zero_marker_allowance(self):
        q=plan(max_captures=0,max_checks=0,policy_budget=0,limit=1)
        a,_=audit_inspection_log(q,[])
        self.assertEqual((q["minimum_worst_case_s"],a["active_s"],a["status"]),("0","0","finished"))

    def test_witness_matches_whole_session_and_single_condition(self):
        q=plan();w=q["observed_policy"]["worst_case_witness"]
        rec=list(witness_rows(q,w))
        self.assertEqual([r["capture_mode"] for r in rec],["components","total","total"])
        a,_=audit_inspection_log(q,rec)
        self.assertEqual((a["clip_s"],a["setup_s"],a["record_s"],a["active_s"],a["conclusion"]),("11","0","1","12","above_limit"))
        self.assertEqual(a["compatible_scenarios"],[w["one_feasible_realization"]["scenario"]])

    def test_exported_graph_csv_and_witness(self):
        q=plan()
        with TemporaryDirectory() as tmp:
            dest=Path(tmp);save_inspection_report(dest,q)
            with (dest/"capture_witness.csv").open(newline="") as f:records=list(csv.DictReader(f))
            self.assertEqual(audit_inspection_log(q,records)[0]["active_s"],"12")
            with (dest/"policy_transitions.csv").open(newline="") as f:row=next(csv.DictReader(f))
            self.assertEqual(F(row["max_step_s"]),F(row["max_clip_s"])+1)

    def test_policy_is_issued_before_outlet_or_duration(self):
        raw=json.loads((SCENE/"capture_branch_scenarios.json").read_text())
        q=plan(timing=raw,capture_costs=read_capture_costs(SCENE/"capture_branch_costs.json"),max_captures=1)
        self.assertEqual(q["minimum_worst_case_s"],"43/2")
        root=q["observed_policy"]["nodes"][0]
        self.assertEqual((root["object_id"],root["timing_observation"]),("D","total"))
        for t,oid,mode in ((2,"A","total"),(3,"C","components"),(6,"C","components"),(7,"A","total")):
            a,_=audit_inspection_log(q,[log("D","product","total",0,None,t,t)])
            self.assertEqual((a["next_object_id"],a["next_mode"]),(oid,mode))

    def test_follow_rejects_substituted_mode(self):
        a,rows=audit_inspection_log(plan(),[log(mode="total",ready=None,finish=4)])
        self.assertEqual((a["status"],a["matched_steps"],rows),("off_checklist",0,[]))

    def test_extra_marker_on_elapsed_only_check_cannot_eliminate_condition(self):
        q=plan(capture_rule="never")
        a,_=audit_inspection_log(q,[log("B","reject","total",0,1,4,4)])
        b,_=audit_inspection_log(q,[log("B","reject","total",0,2,4,4)])
        self.assertEqual(a,b)
        self.assertEqual(len(a["compatible_scenarios"]),2)

    def test_missing_marker_keeps_outlet_and_charges_attempt(self):
        a,_=audit_inspection_log(plan(),[log(ready=None)])
        self.assertEqual((a["status"],a["captures"],a["missed_markers"],a["next_object_id"]),("missing_ready",1,1,None))
        s=resume([log(ready=None)],max_captures=1)["capture_session"]
        self.assertEqual((s["confirmed_outlets"],s["captures_left"],s["remaining_worst_s"],s["projected_finish_active_s"]),({"C":"reject"},0,"8","13"))

    def test_measured_overrun_does_not_alter_physical_conditions(self):
        q=plan();a,_=audit_inspection_log(q,[log(finish=6)])
        self.assertEqual((a["first_overhead_overrun"],a["next_object_id"],a["projected_finish_active_s"],a["time_verdict"]),(1,"A","11","conditional_meets"))
        self.assertEqual(a["compatible_scenarios"],["slow_reading"])
        self.assertEqual(resume([log(finish=6)])["capture_session"]["time_verdict"],"conditional_meets")

    def test_setup_overrun_is_distinct_from_slow_retrieval(self):
        r=log(start=2,ready=3,end=6,finish=7)
        s=resume([r],capture_costs=terms(1,1))["capture_session"]
        self.assertEqual((s["setup_s"],s["clip_s"],s["first_overhead_overrun"],s["compatible_scenarios"]),("2","4",1,["slow_reading"]))

    def test_complete_overrun_reports_measured_time(self):
        q=plan()
        rows=[log(finish=6),log("A","product","total",6,None,11,11,6)]
        a,_=audit_inspection_log(q,rows)
        self.assertEqual((a["status"],a["time_verdict"],a["active_s"]),("finished","meets","11"))

    def test_missing_physical_condition_falls_back_to_material(self):
        q=resume([log(ready=2,end=5,finish=6)])
        self.assertEqual((q["minimum_worst_case_checks"],q["capture_session"]["next_object_id"]),(1,"A"))
        self.assertIsNone(q["capture_session"]["remaining_worst_s"])

    def test_history_uses_actual_work_and_preserves_waits(self):
        s=resume([log(start=2,ready=3,end=6,finish=7,begin=2)])["capture_session"]
        self.assertEqual((s["active_s"],s["waiting_s"],s["elapsed_s"],s["remaining_allowance_s"]),("5","2","7","7"))

    def test_cap_overrun_preserves_signed_remainder(self):
        s=resume([log()],max_captures=0,max_checks=0)["capture_session"]
        self.assertEqual((s["captures_left"],s["checks_left"],s["cap_already_exceeded"]),(-1,-1,True))

    def test_time_limit_crossed_by_past_work(self):
        s=resume([log(finish=20)])["capture_session"]
        self.assertEqual((s["time_verdict"],s["remaining_allowance_s"]),("already_exceeded","-8"))

    def test_concordant_repeats_charge_each_attempt(self):
        s=resume([log(),log("C","reject","components",5,5,6,7,5)],capture_costs=terms(1,1),max_captures=2)["capture_session"]
        self.assertEqual((s["captures"],s["captures_left"],s["confirmed_outlets"],s["currently_armed_sources"]),(2,0,{"C":"reject"},["local"]))

    def test_duplicate_conflicting_facts_rejected(self):
        with self.assertRaisesRegex(ValueError,"contradicts"):resume([log(),log("C","product","total",5,None,6,6,5)])

    def test_mode_unavailable_at_archive_rejected(self):
        with self.assertRaisesRegex(ValueError,"facility"):resume([log("A")])

    def test_prior_manual_total_can_resume_on_different_policy(self):
        s=resume([log("B","reject","total",0,None,5,5)])["capture_session"]
        self.assertEqual((s["next_object_id"],s["next_mode"],s["remaining_worst_s"]),("C","total","8"))

    def test_invalid_clocks_fail_before_output(self):
        for row in (log(start=3,ready=4,end=5,finish=4),log(begin=2,start=1,ready=2),log(ready=5,end=4)):
            with self.subTest(row=row),self.assertRaises(ValueError): resume([row])

    def test_cost_schema_and_source_checked(self):
        for raw in (dict(terms(),run_id="other"),dict(terms(),sources={"not a camera":dict(setup_s=1,record_s=1)}),
                    dict(terms(),sources={"local":dict(record_s=1)}),terms(-1,0),terms(0,"NaN"),dict(terms(),extra=3)):
            with self.subTest(raw=raw),self.assertRaises(ValueError):plan(capture_costs=raw)

    def test_configuration_must_match_one_protocol(self):
        for params in (dict(armed_sources=["unknown"]),dict(armed_sources=["local","local"]),dict(max_captures=-1),
                       dict(max_captures=True),dict(capture_rule="maybe"),dict(ready_sources=[]),dict(observe_times=True)):
            with self.subTest(params=params),self.assertRaises(ValueError):plan(**params)

    def test_json_file_duplicate_cost_keys_rejected(self):
        with TemporaryDirectory() as tmp:
            f=Path(tmp)/"p.json";f.write_text('{"run_id":"a","run_id":"b"}')
            with self.assertRaises(ValueError):read_capture_costs(f)

    def test_generator_input_reused_in_comparison(self):
        truth,events,cfg=args()
        c=compare_capture_policies(iter(truth),iter(events),cfg,eligible_ids=iter("ABCD"),armed_sources=iter(["local"]),**options())
        self.assertEqual(c,compare(eligible_ids=list("ABCD"),armed_sources=["local"]))

    def test_cli_exports_replayable_witness(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"out"
            main(["plan-outlet-checks",str(SCENE),str(out),"--limit","3/5","--times",str(SCENE/"session_scenarios.json"),
                  "--capture-costs",str(SCENE/"capture_local.json")])
            self.assertTrue((out/"capture_witness.csv").exists())

    def test_invalid_cli_combo_leaves_no_partial_data(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"out"
            with self.assertRaises(SystemExit):
                main(["plan-outlet-checks",str(SCENE),str(out),"--limit",".6","--max-captures","1"])
            self.assertFalse(out.exists())
