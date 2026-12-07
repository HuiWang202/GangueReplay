import csv
import json
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ganguereplay import (Config, InspectionScenarios, InspectionTimes, audit_inspection_log,
                          load_inspection_times, plan_outlet_checks)
from ganguereplay.cli import main
from ganguereplay.files import load_outlet_events, load_outlet_weighing, load_reference, save_inspection_report

EX=Path(__file__).resolve().parents[1]/"examples"
SCENE=EX/"inspection_adaptive"


def data(file="session_scenarios"):
    return json.loads((SCENE/(file+".json")).read_text())


def plan(timing=None, **kw):
    return plan_outlet_checks(load_reference(SCENE),load_outlet_events(SCENE),Config(),
                              weighing=load_outlet_weighing(SCENE),limit=kw.pop("limit","3/5"),
                              timing=data() if timing is None else timing,**kw)


def read_rows(path):
    with path.open(newline="") as f:return list(csv.DictReader(f))


class ScenarioTests(unittest.TestCase):
    def test_two_points_and_deadline(self):
        r=plan(time_limit_s=13)
        self.assertEqual([(p["worst_case_checks"],p["worst_case_s"]) for p in r["time_frontier"]],[(2,"19"),(3,"13")])
        self.assertEqual((r["time_limit_verdict"],r["time_margin_s"]),("meets","0"))
        self.assertEqual(plan(time_limit_s="12.999999999999999999")["time_limit_verdict"],"exceeds")

    def test_price_of_knowing_the_regime(self):
        c=plan()["scenario_comparison"]
        self.assertEqual((c["advance_information_lower_bound_s"],c["uncertainty_cost_s"]),("10","3"))
        self.assertEqual({k:v["first_object_id"] for k,v in c["known_scenario_optima"].items()},
                         dict(slow_reading="C",slow_retrieval="B"))

    def test_componentwise_envelope_is_strictly_conservative(self):
        c=plan()["scenario_comparison"]
        self.assertEqual((c["common_policy_worst_s"],c["componentwise_upper_bound_s"],c["envelope_excess_s"]),("13","15","2"))

    def test_compromise_can_start_with_a_third_id(self):
        p=plan(data("branch_scenarios"));known=p["scenario_comparison"]["known_scenario_optima"]
        self.assertEqual((known["station_1"]["first_object_id"],known["station_2"]["first_object_id"],p["tree"]["object_id"]),("B","D","C"))
        self.assertEqual([p["scenario_witnesses"][s]["active_s"] for s in known],["10","10"])

    def test_each_witness_attains_its_bound(self):
        p=plan(data("branch_scenarios"))
        for s,w in p["scenario_witnesses"].items():
            node=p["tree"]
            for row in w["path"]:
                self.assertEqual(node["object_id"],row["object_id"])
                node=node["branches"][row["outlet"]]
            self.assertEqual(node["possible_outcomes"],[w["conclusion"]])
            self.assertEqual(node["scenario_times"][s]["elapsed_before_s"],w["active_s"])
            self.assertEqual(w["active_s"],p["tree"]["scenario_times"][s]["worst_finish_s"])

    def test_budget_exhaustion_retains_depth_specific_comparison(self):
        r=plan(plan_budget=32,time_limit_s=13)
        self.assertEqual((r["status"],r["scenario_comparison"]["through_checks"]),("plan_budget_exhausted",2))
        self.assertEqual((r["verified_worst_case_s"],r["minimum_worst_case_s"],r["time_limit_verdict"]),("19",None,"undetermined"))
        self.assertEqual(plan(plan_budget=32,time_limit_s=19)["time_limit_verdict"],"met_by_verified_plan")

    def test_budget_before_root_has_no_witness(self):
        r=plan(plan_budget=0)
        self.assertIsNone(r["root"]);self.assertIsNone(r["scenario_comparison"]);self.assertIsNone(r["scenario_witnesses"])

    def test_physical_cap_and_infeasible_cap(self):
        r=plan(max_checks=2,time_limit_s=13)
        self.assertEqual((r["minimum_worst_case_s"],r["time_limit_verdict"]),("19","exceeds"))
        self.assertEqual(plan(max_checks=1)["status"],"no_plan_within_check_cap")

    def test_already_decided_needs_zero_time(self):
        p=plan(limit=1,max_checks=0)
        self.assertEqual((p["minimum_worst_case_s"],p["selected_worst_case_checks"]),("0",0))
        self.assertTrue(all(v["path"]==[] and v["active_s"]=="0" for v in p["scenario_witnesses"].values()))
        self.assertEqual(p["scenario_comparison"]["envelope_excess_s"],"0")

    def test_informative_candidate_with_no_duration(self):
        d=data()
        for p in d["scenarios"].values():p["checks"].pop("A")
        self.assertEqual(plan(d)["detail"]["missing_object_ids"],["A"])
        self.assertEqual(plan(d,eligible_ids=["B","C","D"])["minimum_worst_case_s"],"13")

    def test_singleton_and_identical_duration_profiles(self):
        d=data();x=d["scenarios"]["slow_retrieval"]
        single=plan(dict(run_id=d["run_id"],source=d["source"],**x))
        for names in (["one"],["one","two","three"]):
            d["scenarios"]={name:x for name in names};p=plan(d)
            self.assertEqual(p["time_frontier"],single["time_frontier"])
            self.assertEqual(p["scenario_comparison"]["envelope_excess_s"],"0")
            self.assertEqual(p["scenario_comparison"]["uncertainty_cost_s"],"0")

    def test_order_invariance_and_roundtrip(self):
        d=data();d["scenarios"]=dict(reversed(list(d["scenarios"].items())))
        self.assertEqual(plan(d),plan(InspectionScenarios.from_file(SCENE/"session_scenarios.json")))
        obj=InspectionScenarios.from_mapping(d)
        self.assertEqual(InspectionScenarios.from_mapping(obj.describe()).describe(),obj.describe())

    def test_source_already_open_and_prior_fact_separate(self):
        a=plan(reviewed={"B":"product"});b=plan(reviewed={"B":"product"},opened_sources=["local"])
        self.assertEqual((a["minimum_worst_case_s"],b["minimum_worst_case_s"]),("5","4"))
        self.assertEqual(b["tree"]["object_id"],"D")

    def test_exact_fractions_preserved(self):
        d=data()
        for p in d["scenarios"].values():
            for sid in p["open_s"]:p["open_s"][sid]=0
            for row in p["checks"].values():row.update(product_s="1/7",reject_s="1/7")
        self.assertEqual(plan(d,time_limit_s="2/7")["minimum_worst_case_s"],"2/7")

    def test_schema_requires_named_nonempty_complete_scenarios(self):
        for value in ([],{},{"":{}},{"broken":1},{"extra":{"open_s":{},"checks":{},"extra":0}}):
            with self.subTest(value=value),self.assertRaises(ValueError):
                InspectionScenarios.from_mapping(dict(run_id="test",source="example",scenarios=value))

    def test_source_and_id_alignment(self):
        for change in ("new_source","remove_id","move_id"):
            d=data();p=d["scenarios"]["slow_reading"]
            if change=="new_source":p["open_s"]["unused"]=1
            if change=="remove_id":del p["checks"]["B"]
            if change=="move_id":p["checks"]["B"]["source_id"]="archive"
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,"different"):
                InspectionScenarios.from_mapping(d)

    def test_invalid_time_or_run_rejected(self):
        d=data();d["scenarios"]["slow_reading"]["checks"]["A"]["product_s"]=-1
        with self.assertRaisesRegex(ValueError,"nonnegative"):plan(d)
        d=data();d["run_id"]="elsewhere"
        with self.assertRaisesRegex(ValueError,"different run"):plan(d)

    def test_duplicate_keys_rejected_and_json_decimal_exact(self):
        original=(SCENE/"session_scenarios.json").read_text()
        with TemporaryDirectory() as temp:
            dest=Path(temp)/"times.json"
            dest.write_text(original.replace('"archive": 12','"archive": 12, "archive": 1',1))
            with self.assertRaisesRegex(ValueError,"duplicate"):load_inspection_times(dest)
            dest.write_text(original.replace('"archive": 12','"archive": 0.123456789012345678901',1))
            self.assertEqual(load_inspection_times(dest).profiles["slow_retrieval"].open_s["archive"],
                             Fraction("0.123456789012345678901"))
        self.assertIsInstance(load_inspection_times(SCENE/"inspection_times.json"),InspectionTimes)

    def test_realised_short_path_can_violate_all_models(self):
        r,steps=audit_inspection_log(plan(time_limit_s=13),read_rows(SCENE/"review_mixed.csv"))
        self.assertEqual((r["status"],r["matched_work_s"],r["work_within_limit"]),("finished","9",True))
        self.assertEqual((r["compatible_scenarios"],r["first_incompatible_step"]),([],2))
        self.assertEqual(r["timing_evidence"],"outside_all_declared_scenarios")
        self.assertTrue(all(any(a["step_within_bounds"] for a in steps if a["step"]==n) for n in (1,2)))
        self.assertEqual(len([s for s in steps if s["consistent_through_step"]]),1)

    def test_consistent_single_profile_and_outlet_decision(self):
        r,steps=audit_inspection_log(plan(time_limit_s=13),read_rows(SCENE/"review_consistent.csv"))
        self.assertEqual((r["conclusion"],r["matched_work_s"],r["compatible_scenarios"]),("at_or_below_limit","13",["slow_reading"]))
        self.assertIsNone(r["first_incompatible_step"]);self.assertEqual(len(steps),6)

    def test_zero_observations_and_no_checklist(self):
        r,steps=audit_inspection_log(plan(),[])
        self.assertEqual((r["status"],r["timing_evidence"],r["next_object_id"]),("prefix","no_matched_steps","B"))
        r,_=audit_inspection_log(plan(plan_budget=0),[])
        self.assertEqual((r["status"],r["compatible_scenarios"]),("no_checklist",None))

    def test_trace_prefix_mismatch_and_overlapping_timestamps(self):
        rows=read_rows(SCENE/"review_mixed.csv");p=plan()
        prefix,_=audit_inspection_log(p,rows[:1]);self.assertEqual(prefix["compatible_scenarios"],["slow_retrieval"])
        r,_=audit_inspection_log(p,[rows[0],dict(rows[1],object_id="X")])
        self.assertEqual((r["status"],r["compatible_scenarios"],r["next_object_id"]),("off_checklist",["slow_retrieval"],"D"))
        with self.assertRaisesRegex(ValueError,"overlapping"):audit_inspection_log(p,[rows[0],dict(rows[1],start_s="0")])

    def test_robust_csv_and_cli_emit_normalized_step_rows(self):
        with TemporaryDirectory() as temp:
            dest=Path(temp)/"report"
            self.assertEqual(main(["plan-outlet-checks",str(SCENE),str(dest),"--limit",".6","--times",
                                   str(SCENE/"session_scenarios.json"),"--review-log",str(SCENE/"review_mixed.csv")]),0)
            rows=read_rows(dest/"scenario_times.csv");main_rows=read_rows(dest/"checklist.csv")
            self.assertEqual(len(rows),2*len(main_rows))
            self.assertEqual(main_rows[0]["worst_finish_s"],"13")
            self.assertEqual(len(read_rows(dest/"timing_steps.csv")),4)

    def test_verified_outputs_named_and_early_status_leaves_no_csv(self):
        with TemporaryDirectory() as temp:
            p=Path(temp);save_inspection_report(p,plan(plan_budget=32))
            self.assertEqual({x.name for x in p.iterdir()},{"plan.json","verified_scenario_times.csv","verified_checklist.csv"})
        with TemporaryDirectory() as temp:
            p=Path(temp);save_inspection_report(p,plan(max_checks=0))
            self.assertEqual({x.name for x in p.iterdir()},{"plan.json"})
