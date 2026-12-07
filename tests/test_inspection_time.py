import csv
import json
import unittest
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from ganguereplay import Config, InspectionTimes, Object, audit_inspection_log, plan_outlet_checks
from ganguereplay.cli import main
from ganguereplay.files import (load_outlet_events, load_outlet_weighing, load_reference,
                               load_scale_offset, read_json, save_inspection_report)

EX = Path(__file__).resolve().parents[1] / "examples"
SCENE = EX / "inspection_adaptive"


def timed(**kwargs):
    kwargs.setdefault("timing", InspectionTimes.from_file(SCENE/"inspection_times.json"))
    return plan_outlet_checks(load_reference(SCENE),load_outlet_events(SCENE),Config(target_labels=["gangue"]),
                              limit="3/5",weighing=load_outlet_weighing(SCENE),**kwargs)


def log(name):
    with (SCENE/name).open(newline="") as stream:
        return list(csv.DictReader(stream))


class TimedTests(unittest.TestCase):
    def test_tradeoff(self):
        p=timed()
        self.assertEqual([(a["worst_case_checks"],a["worst_case_s"],a["first_object_id"]) for a in p["time_frontier"]],
                         [(2,"19","C"),(3,"9","B")])
        self.assertEqual((p["minimum_worst_case_checks"],p["selected_worst_case_checks"]),(2,3))

    def test_check_cap(self):
        p=timed(max_checks=2,time_limit_s=9)
        self.assertEqual((p["minimum_worst_case_s"],p["time_limit_verdict"],p["time_margin_s"]),("19","exceeds","-10"))

    def test_zero_or_small_cap(self):
        for k in (0,1):
            with self.subTest(cap=k):
                p=timed(max_checks=k,time_limit_s=200)
                self.assertEqual((p["status"],p["time_frontier"],p["tree"]),("no_plan_within_check_cap",[],None))

    def test_count_only_cap(self):
        p=timed(timing=None,max_checks=1)
        self.assertEqual(p["status"],"no_plan_within_check_cap")
        self.assertEqual(timed(timing=None,max_checks=2)["minimum_worst_case_checks"],2)

    def test_tie_prefers_fewer_checks(self):
        data=read_json(SCENE/"inspection_times.json");data["open_s"]["archive"]=2
        p=timed(timing=data)
        self.assertEqual((p["tree"]["object_id"],p["selected_worst_case_checks"],p["minimum_worst_case_s"]),("C",2,"9"))
        self.assertEqual(len(p["time_frontier"]),1)

    def test_open_source_combinations(self):
        for opened,value,oid in (((),"9","B"),(("archive",),"7","C"),(("local",),"6","B"),
                                (("archive","local"),"4","C")):
            with self.subTest(opened=opened):
                p=timed(opened_sources=opened)
                self.assertEqual((p["minimum_worst_case_s"],p["tree"]["object_id"]),(value,oid))

    def test_previous_review_does_not_imply_source_is_open(self):
        a=timed(reviewed={"B":"product"})
        b=timed(reviewed={"B":"product"},opened_sources=["local"])
        self.assertEqual((a["tree"]["object_id"],a["minimum_worst_case_s"]),("D","5"))
        self.assertEqual(b["minimum_worst_case_s"],"2")

    def test_branch_dependent_times(self):
        data=read_json(SCENE/"inspection_outcome_times.json")
        p=timed(timing=data)
        self.assertEqual((p["tree"]["object_id"],p["minimum_worst_case_s"]),("D","4"))
        data["checks"]["D"]["product_s"]=4
        p=timed(timing=data)
        self.assertEqual((p["tree"]["object_id"],p["minimum_worst_case_s"]),("C","5"))

    def test_time_limit_exact_boundary(self):
        for allowance,expected in (("9","meets"),("8.999999999999999999999","exceeds"),("9.000000000000000001","meets")):
            with self.subTest(allowance=allowance):
                self.assertEqual(timed(time_limit_s=allowance)["time_limit_verdict"],expected)

    def test_zero_time_has_finite_depth(self):
        data=read_json(SCENE/"inspection_times.json")
        for sid in data["open_s"]:data["open_s"][sid]=0
        for entry in data["checks"].values():entry.update(product_s=0,reject_s=0)
        p=timed(timing=data,time_limit_s=0)
        self.assertEqual((p["minimum_worst_case_s"],p["selected_worst_case_checks"],p["time_limit_verdict"]),("0",2,"meets"))

    def test_fractional_profile(self):
        data=read_json(SCENE/"inspection_times.json")
        data["open_s"]["local"]="1/11"
        for entry in data["checks"].values():entry.update(product_s="1/7",reject_s="1/7")
        self.assertEqual(Fraction(timed(timing=data)["minimum_worst_case_s"]),Fraction(1,11)+Fraction(3,7))

    def test_missing_times_are_named(self):
        data=read_json(SCENE/"inspection_times.json");del data["checks"]["A"]
        p=timed(timing=data)
        self.assertEqual((p["status"],p["detail"]["missing_object_ids"]),("incomplete_inspection_times",["A"]))
        p=timed(timing=data,eligible_ids=["B","C","D"])
        self.assertEqual(p["minimum_worst_case_s"],"9")

    def test_profiles_are_copied(self):
        data=read_json(SCENE/"inspection_times.json")
        profile=InspectionTimes.from_mapping(data)
        data["checks"]["B"]["reject_s"]=999
        self.assertEqual(timed(timing=profile)["minimum_worst_case_s"],"9")

    def test_malformed_and_cross_run_profile(self):
        for mutation in (lambda d:d.update(run_id="other"),lambda d:d.update(units="minutes"),
                         lambda d:d["checks"].update(X=d["checks"]["A"]),
                         lambda d:d["checks"]["A"].update(source_id="unpriced"),
                         lambda d:d["checks"]["A"].update(product_s=True),
                         lambda d:d["checks"]["A"].update(reject_s="NaN"),
                         lambda d:d["open_s"].update(archive="-0.01")):
            data=read_json(SCENE/"inspection_times.json");mutation(data)
            with self.assertRaises(ValueError):timed(timing=data)

    def test_invalid_constraints(self):
        for opts in (dict(time_limit_s=-1),dict(opened_sources="local"),dict(opened_sources=["no"]),
                     dict(opened_sources=["local","local"]),dict(max_checks=1.0),dict(max_checks=False),
                     dict(time_limit_s=3,timing=None),dict(opened_sources=["local"],timing=None)):
            with self.subTest(opts=opts),self.assertRaises(ValueError):timed(**opts)

    def test_duplicate_json_cost_is_rejected(self):
        with TemporaryDirectory() as folder:
            f=Path(folder)/"bad.json"
            f.write_text('{"run_id":"a","run_id":"b"}')
            with self.assertRaisesRegex(ValueError,"duplicate"):InspectionTimes.from_file(f)

    def test_literal_file_decimal_is_exact(self):
        with TemporaryDirectory() as folder:
            f=Path(folder)/"time.json"
            f.write_text('{"run_id":"r","source":"s","open_s":{"x":0.123456789012345678901},"checks":{}}')
            self.assertEqual(InspectionTimes.from_file(f).open_s["x"],Fraction("0.123456789012345678901"))

    def test_budget_retains_proved_shallow_frontier(self):
        p=timed(plan_budget=32,time_limit_s=19)
        self.assertEqual((p["status"],p["frontier_complete_through_checks"],p["verified_worst_case_s"]),
                         ("plan_budget_exhausted",2,"19"))
        self.assertIsNone(p["minimum_worst_case_s"])
        self.assertIsNone(p["tree"])
        self.assertEqual(p["time_limit_verdict"],"met_by_verified_plan")
        self.assertEqual(p["verified_tree"]["object_id"],"C")

    def test_partial_slow_plan_cannot_rule_out_deadline(self):
        p=timed(plan_budget=32,time_limit_s=9)
        self.assertEqual((p["verified_worst_case_s"],p["time_limit_verdict"]),("19","undetermined"))
        self.assertEqual(timed(time_limit_s=9)["time_limit_verdict"],"meets")

    def test_budget_can_stop_before_first_witness(self):
        for budget in (0,1,9):
            with self.subTest(budget=budget):
                p=timed(plan_budget=budget,time_limit_s=50)
                self.assertIsNone(p["verified_tree"]);self.assertIsNone(p["tree"])
                self.assertEqual(p["time_limit_verdict"],"undetermined")

    def test_exact_completed_layer_with_cap(self):
        p=timed(plan_budget=32,max_checks=2)
        self.assertEqual((p["status"],p["minimum_worst_case_s"],p["verified_tree"]),("plan_found","19",None))

    def test_balance_budget_is_distinct(self):
        p=timed(balance_budget=0,time_limit_s=40)
        self.assertEqual((p["status"],p["time_limit_verdict"]),("balance_budget_exhausted","undetermined"))

    def test_already_decided_requires_no_timings(self):
        data=read_json(SCENE/"inspection_times.json");data["checks"]={}
        p=timed(timing=data,reviewed={"C":"product","D":"reject"},max_checks=0,time_limit_s=0)
        self.assertEqual((p["status"],p["minimum_worst_case_s"],p["time_limit_verdict"]),("decided","0","meets"))

    def test_mass_ambiguity_keeps_reweigh_certificate(self):
        f=EX/"mass_composition";truth=load_reference(f)
        p=plan_outlet_checks(truth,load_outlet_events(f),Config(),limit="3/5",weighing=load_outlet_weighing(f),
                             timing=dict(run_id=truth[0].run_id,source="none",open_s={},checks={}))
        self.assertEqual(p["detail"]["sufficient_mass_check"]["cutoff_kg"],"1503/250")
        self.assertIsNone(p["minimum_worst_case_s"])

    def test_empty_product_remains_separate(self):
        truth=[Object("A","gangue",0,0,"r",1)]
        p=plan_outlet_checks(truth,(),Config(),limit=1,timing=dict(run_id="r",source="case",open_s={"s":2},
                             checks={"A":dict(source_id="s",product_s=1,reject_s=3)}))
        self.assertEqual(p["minimum_worst_case_s"],"5")
        self.assertEqual(p["tree"]["branches"]["reject"]["possible_outcomes"],["empty_product"])

    def test_checklist_names_distinguish_proof_from_incumbent(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            save_inspection_report(root,timed(plan_budget=32))
            self.assertTrue((root/"verified_checklist.csv").exists())
            self.assertFalse((root/"checklist.csv").exists())

    def test_count_only_outputs_match_previous(self):
        result=timed(timing=None)
        self.assertEqual(result,read_json(EX/"inspection_adaptive_plan/plan.json"))


class TimingTraceTests(unittest.TestCase):
    def test_pause_preserved(self):
        p=timed(time_limit_s=9);s,rows=audit_inspection_log(p,log("review_with_pause.csv"))
        self.assertEqual((s["matched_work_s"],s["matched_wait_s"],s["matched_elapsed_s"]),("9","2","11"))
        self.assertEqual((s["status"],s["work_within_limit"],s["elapsed_within_limit"]),("finished",True,False))
        self.assertEqual(s["component_overruns"],0);self.assertEqual(rows[1]["gap_s"],"2")

    def test_component_overruns_can_hide_under_global_bound(self):
        p=timed(time_limit_s=9);s,rows=audit_inspection_log(p,log("review_overrun.csv"))
        self.assertEqual((s["component_overruns"],s["matched_planned_work_s"],s["matched_elapsed_s"]),(2,"7","9"))
        self.assertEqual((rows[0]["opening_overrun_s"],rows[1]["reading_overrun_s"]),("1","1"))
        self.assertTrue(s["elapsed_within_limit"])

    def test_missing_tail_is_a_prefix(self):
        s,rows=audit_inspection_log(timed(time_limit_s=9),log("review_with_pause.csv")[:1])
        self.assertEqual((s["status"],s["next_object_id"],s["matched_steps"]),("prefix","C",1))
        self.assertIsNone(s["elapsed_within_limit"]);self.assertIsNone(s["conclusion"])

    def test_empty_log_at_open_decision(self):
        s,rows=audit_inspection_log(timed(),[])
        self.assertEqual((s["status"],s["next_object_id"],rows),("prefix","B",[]))

    def test_empty_log_at_decided_leaf(self):
        p=timed(reviewed={"C":"product","D":"reject"},time_limit_s=0)
        s,_=audit_inspection_log(p,[])
        self.assertEqual((s["status"],s["conclusion"],s["elapsed_within_limit"]),("finished","at_or_below_limit",True))

    def test_wrong_object_does_not_get_timed_as_requested_step(self):
        data=log("review_with_pause.csv");data[1]["object_id"]="D"
        s,rows=audit_inspection_log(timed(),data)
        self.assertEqual((s["status"],s["matched_steps"],s["matched_work_s"]),("off_checklist",1,"5"))
        self.assertEqual(s["divergence"]["expected_object_id"],"C")
        self.assertIsNone(s["conclusion"])

    def test_event_after_finished_checklist(self):
        data=log("review_overrun.csv")
        data.append(dict(data[-1],object_id="C",start_s=9,ready_s=9,end_s=10))
        s,_=audit_inspection_log(timed(),data)
        self.assertEqual((s["status"],s["divergence"]["reason"]),("off_checklist","after_conclusion"))

    def test_malformed_timestamps_or_wrong_run(self):
        for change in (dict(run_id="else"),dict(ready_s=-1),dict(start_s=4),dict(end_s=1),dict(outlet="unknown")):
            data=log("review_with_pause.csv");data[0].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):audit_inspection_log(timed(),data)
        data=log("review_with_pause.csv");data[1]["start_s"]=4
        with self.assertRaises(ValueError):audit_inspection_log(timed(),data)

    def test_initial_idle_and_fractional_times(self):
        data=log("review_overrun.csv")
        for r in data:
            for key in ("start_s","ready_s","end_s"):r[key]=str(Fraction(r[key])+Fraction(1,13))
        s,_=audit_inspection_log(timed(time_limit_s=9),data)
        self.assertEqual((s["matched_wait_s"],s["matched_elapsed_s"]),("1/13","118/13"))
        self.assertFalse(s["elapsed_within_limit"])

    def test_partial_proven_policy_can_be_audited(self):
        p=timed(plan_budget=53,time_limit_s=9)
        s,_=audit_inspection_log(p,log("review_with_pause.csv"))
        self.assertEqual((s["checklist"],s["status"],s["matched_work_s"]),("verified","finished","9"))
        self.assertIsNone(p["minimum_worst_case_s"])

    def test_no_checklist_is_explicit(self):
        s,rows=audit_inspection_log(timed(max_checks=0),log("review_overrun.csv"))
        self.assertEqual((s["status"],s["matched_steps"],rows),("no_checklist",0,[]))

    def test_trace_requires_time_profile(self):
        with self.assertRaises(ValueError):audit_inspection_log(timed(timing=None),[])

    def test_original_inputs_not_modified_and_log_cannot_select_plan(self):
        f=SCENE;before={p.name:p.read_bytes() for p in f.iterdir()}
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"seen"
            main(["plan-outlet-checks",str(f),str(out),"--limit","3/5","--time-limit-s","9",
                  "--times",str(f/"inspection_times.json"),"--review-log",str(f/"review_overrun.csv")])
            self.assertEqual((out/"plan.json").read_bytes(),(EX/"inspection_time_plan/plan.json").read_bytes())
            self.assertEqual(read_json(out/"timing_audit.json")["component_overruns"],2)
        self.assertEqual(before,{p.name:p.read_bytes() for p in f.iterdir()})

    def test_invalid_trace_does_not_publish_partial_report(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp);logfile=folder/"bad.csv"
            logfile.write_text("run_id,object_id,outlet,start_s,ready_s,end_s\nr,x,product,0,-1,5\n")
            with self.assertRaises(SystemExit):
                main(["plan-outlet-checks",str(SCENE),str(folder/"output"),"--limit",".6",
                      "--times",str(SCENE/"inspection_times.json"),"--review-log",str(logfile)])
            self.assertFalse((folder/"output").exists())


if __name__=="__main__":
    unittest.main()
