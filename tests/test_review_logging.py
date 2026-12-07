import csv
import json
import unittest
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory

from ganguereplay import Config, audit_inspection_log, compare_ready_sources, plan_outlet_checks, resume_outlet_checks
from ganguereplay.cli import main
from ganguereplay.files import load_outlet_weighing, save_inspection_report
from test_observed_policy import SCENE, RUN, args, settings


def inputs(**more):
    base=dict(timing=settings(),limit="3/5",weighing=load_outlet_weighing(SCENE),time_limit_s=11)
    return {**base, **more}


def plan(mask,**changes):
    return plan_outlet_checks(*args(),ready_sources=mask,**inputs(**changes))


def compare(**changes):
    return compare_ready_sources(*args(),**inputs(**changes))


def record(oid="C",out="reject",u=None,t="4",start="0"):
    row=dict(run_id=RUN,object_id=oid,outlet=out,start_s=start,end_s=str(F(start)+F(t)))
    if u is not None:row["ready_s"]=str(F(start)+F(u))
    return row


def resume(mask,rows,**more):
    return resume_outlet_checks(*args(),ready_sources=mask,history=rows,**inputs(**more))


class ReviewLoggingTests(unittest.TestCase):
    def test_total_uses_b_and_needs_thirteen(self):
        q=plan([])
        self.assertEqual((q["minimum_worst_case_s"],q["information_comparison"]["observed_times_first_id"]),("13","B"))

    def test_only_local_matches_complete_sources(self):
        self.assertEqual([plan(c)["minimum_worst_case_s"] for c in (["local"],["archive"],["local","archive"])],["11","13","11"])

    def test_superfluous_ready_column_cannot_disclose_the_condition(self):
        q=plan([])
        a=audit_inspection_log(q,[record("B",u=1,t=4)])
        b=audit_inspection_log(q,[record("B",u=2,t=4)])
        self.assertEqual(a[0],b[0])
        self.assertEqual(len(a[0]["compatible_scenarios"]),2)
        self.assertIsNone(a[1][0]["reading_s"])
        self.assertNotEqual(a[1][0]["ready_s"],b[1][0]["ready_s"])

    def test_total_bound_includes_exact_sum(self):
        q=plan([])
        r,_=audit_inspection_log(q,[record("B",t="5")])
        self.assertEqual(r["compatible_scenarios"],["slow_reading","slow_retrieval"])
        r,_=audit_inspection_log(q,[record("B",t="5000001/1000000")])
        self.assertEqual(r["status"],"outside_all_declared_scenarios")

    def test_fractional_times_and_initial_idle(self):
        r,steps=audit_inspection_log(plan([]),[record("B",t="3/2",start="11/3")])
        self.assertEqual((r["matched_work_s"],r["matched_wait_s"],steps[0]["active_s"]),("3/2","11/3","3/2"))

    def test_source_already_open_limits_total_to_reading(self):
        q=plan([],opened_sources=["local"])
        node=q["observed_policy"]["nodes"][0]
        self.assertEqual(node["source_id"],"local")
        r,_=audit_inspection_log(q,[record(node["object_id"],t="3")])
        self.assertEqual(r["compatible_scenarios"],["slow_reading"])

    def test_mixed_complete_log(self):
        rows=[record(u=1,t=4),record("A","product",t=5,start=5)]
        r,steps=audit_inspection_log(plan(["local"]),rows)
        self.assertEqual([s["timing_observation"] for s in steps],["components","total"])
        self.assertEqual((r["conclusion"],r["matched_work_s"],r["matched_elapsed_s"]),("at_or_below_limit","9","10"))

    def test_required_ready_missing_on_policy(self):
        with self.assertRaisesRegex(ValueError,"resume-log"):
            audit_inspection_log(plan(["local"]),[record()])

    def test_omitted_ready_at_configured_source_can_resume(self):
        q=resume(["local"],[record()]);r=q["session"]
        self.assertEqual((r["next_object_id"],r["projected_finish_active_s"]),("B","12"))
        self.assertEqual(r["history_steps"][0]["timing_observation"],"total")
        self.assertEqual(q["ready_sources"],["local"])

    def test_default_contract_still_requires_ready(self):
        q=plan(None,observe_times=True)
        with self.assertRaisesRegex(ValueError,"ready_s"):
            audit_inspection_log(q,[record("C")])

    def test_blackout_falls_back_to_outlet_count(self):
        q=resume([],[record(t="6")]);s=q["session"]
        self.assertEqual((q["minimum_worst_case_checks"],s["next_object_id"],s["confirmed_outlets"]),(1,"A",{"C":"reject"}))
        self.assertIsNone(s["projected_finish_active_s"])

    def test_total_only_accepts_two_distinct_physical_explanations(self):
        r=resume([],[record(t=5,u=2)])["session"]
        self.assertEqual(len(r["compatible_scenarios"]),2)
        r=resume(["local"],[record(t=5,u=2)])["session"]
        self.assertEqual(r["compatible_scenarios"],[])

    def test_raw_ready_is_validated_even_if_hidden(self):
        with self.assertRaisesRegex(ValueError,"timestamps"):
            resume([],[record(t=4,u=6)])

    def test_duplicate_or_unknown_source_is_rejected(self):
        for m in (["local","local"],["missing"],"local",[True]):
            with self.subTest(mask=m),self.assertRaises(ValueError):plan(m)

    def test_scalar_profile_is_rejected(self):
        raw=json.loads((SCENE/"inspection_times.json").read_text())
        with self.assertRaises(ValueError):plan([],timing=raw)
        with self.assertRaises(ValueError):compare(timing=raw)

    def test_witness_observations_and_one_feasible_realization(self):
        q=plan([]);w=q["observed_policy"]["worst_case_witness"]
        self.assertEqual(w["one_feasible_realization"]["scenario"],"slow_reading")
        for shown,physical in zip(w["steps"],w["one_feasible_realization"]["steps"]):
            self.assertNotIn("opening_s",shown)
            self.assertEqual(F(physical["opening_s"])+F(physical["reading_s"]),F(shown["active_s"]))

    def test_missing_phase_exported_as_empty_cell(self):
        q=plan([])
        with TemporaryDirectory() as tmp:
            dest=Path(tmp);save_inspection_report(dest,q)
            with (dest/"policy_transitions.csv").open(newline="") as f:rows=list(csv.DictReader(f))
            self.assertTrue(all(not r["max_opening_s"] and not r["max_reading_s"] and r["max_step_s"] for r in rows))
            self.assertIn("timing_observation",(dest/"policy_nodes.csv").read_text().splitlines()[0])

    def test_legacy_json_remains_identical(self):
        truth,events,_=args()
        cfg=Config(**json.loads((SCENE/"config.json").read_text()))
        q=plan_outlet_checks(truth,events,cfg,observe_times=True,**inputs())
        golden=json.loads((SCENE.parent/"observed_time_plan/plan.json").read_text())
        self.assertEqual(q,golden)

    def test_design_identifies_unique_location(self):
        q=compare()
        self.assertEqual((q["minimum_ready_sources"],q["best_verified_layouts"],q["minimum_layouts_complete"]),(1,[["local"]],True))

    def test_design_total_already_suffices(self):
        q=compare(time_limit_s=13)
        self.assertEqual((q["minimum_ready_sources"],q["best_verified_layouts"]),(0,[[]]))

    def test_design_two_alternative_locations(self):
        raw=json.loads((SCENE/"logging_either_source.json").read_text())
        self.assertEqual(compare(timing=raw,time_limit_s=26)["best_verified_layouts"],[["archive"],["local"]])

    def test_design_incomplete_layout_search_gives_no_negative_claim(self):
        q=compare(layout_budget=2)
        self.assertEqual((q["status"],q["layouts_evaluated"],q["minimum_ready_sources"]),("undetermined",2,None))

    def test_minimum_count_does_not_certify_all_ties(self):
        raw=json.loads((SCENE/"logging_either_source.json").read_text())
        q=compare(timing=raw,time_limit_s=26,layout_budget=2)
        self.assertEqual((q["minimum_ready_sources"],q["minimum_layouts_complete"],q["best_verified_layouts"]),(1,False,[["archive"]]))

    def test_inner_search_cannot_exclude_deadline_from_attainable_bound(self):
        q=compare(plan_budget=32)
        self.assertEqual(q["status"],"undetermined")
        self.assertTrue(all(r["verified_worst_s"]=="19" and r["time_result"]=="undetermined" for r in q["layouts"]))

    def test_achievable_policy_suffices_to_certify_zero_installations(self):
        q=compare(plan_budget=32,time_limit_s=19)
        self.assertEqual((q["minimum_ready_sources"],q["layouts"][0]["verified_worst_s"]),(0,"19"))

    def test_certified_no_layout_meets(self):
        self.assertEqual(compare(time_limit_s=10)["status"],"no_layout_meets")

    def test_count_cap_is_carried_to_all_designs(self):
        q=compare(max_checks=2)
        self.assertEqual({r["minimum_worst_s"] for r in q["layouts"]},{"19"})

    def test_iterable_evidence_reused_for_each_layout(self):
        truth,events,cfg=args()
        kw=inputs(opened_sources=iter(["local"]),eligible_ids=iter("ABCD"),reviewed=iter([("B","reject")]))
        q=compare_ready_sources(iter(truth),iter(events),cfg,**kw)
        clean=compare(opened_sources=["local"],eligible_ids=list("ABCD"),reviewed={"B":"reject"})
        self.assertEqual(q,clean)

    def test_zero_layout_budget_is_rejected(self):
        for n in (0,-1,True,1.5):
            with self.subTest(budget=n),self.assertRaises(ValueError): compare(layout_budget=n)

    def test_no_deadline_is_rejected_in_design_only(self):
        with self.assertRaisesRegex(ValueError,"time limit"):compare(time_limit_s=None)
        self.assertEqual(plan([],time_limit_s=None)["minimum_worst_case_s"],"13")

    def test_cli_accepts_total_only_header(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/"out"
            main(["plan-outlet-checks",str(SCENE),str(dest),"--limit",".6","--times",str(SCENE/"session_scenarios.json"),"--total-times","--review-log",str(SCENE/"total_only_history.csv")])
            r=json.loads((dest/"timing_audit.json").read_text())
            self.assertEqual((r["matched_work_s"],r["matched_elapsed_s"]),("13","15"))

    def test_invalid_follow_leaves_no_partial_directory(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/"out"
            with self.assertRaises(SystemExit):
                main(["plan-outlet-checks",str(SCENE),str(dest),"--limit",".6","--times",str(SCENE/"session_scenarios.json"),"--ready-source","local","--review-log",str(SCENE/"missing_ready_c.csv")])
            self.assertFalse(dest.exists())
