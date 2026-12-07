import csv
import json
import unittest
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory

from ganguereplay import Config, audit_inspection_log, load_inspection_times, plan_outlet_checks, resume_outlet_checks
from ganguereplay.cli import main
from ganguereplay.files import load_reference, load_outlet_events, load_outlet_weighing, save_inspection_report

EX=Path(__file__).resolve().parents[1]/"examples"
SCENE=EX/"inspection_adaptive"
RUN="SYNTHETIC-INSPECTION-01"


def args():
    return load_reference(SCENE),load_outlet_events(SCENE),Config()


def settings():
    return json.loads((SCENE/"session_scenarios.json").read_text())


def plan(**changes):
    options=dict(weighing=load_outlet_weighing(SCENE),limit="3/5",timing=settings(),
                 observe_times=True,time_limit_s=11)
    options.update(changes)
    return plan_outlet_checks(*args(),**options)


def resume(rows,**changes):
    options=dict(weighing=load_outlet_weighing(SCENE),limit="3/5",timing=settings(),time_limit_s=11)
    options.update(changes)
    return resume_outlet_checks(*args(),history=rows,**options)


def log(oid,outlet,start,u,v):
    start,u,v=map(F,(start,u,v))
    return dict(run_id=RUN,object_id=oid,outlet=outlet,start_s=str(start),
                ready_s=str(start+u),end_s=str(start+u+v))


def load_rows(path):
    with path.open(newline="") as f:return list(csv.DictReader(f))


class ObservedPolicyTests(unittest.TestCase):
    def test_optimum_between_unobserved_and_advance_information(self):
        p=plan();c=p["information_comparison"]
        self.assertEqual((c["advance_information_lower_bound_s"],p["minimum_worst_case_s"],c["outlet_only_worst_s"]),("10","11","13"))
        self.assertEqual((c["observed_times_first_id"],c["outlet_only_first_id"]),("C","B"))
        self.assertEqual(p["time_frontier"],[dict(worst_case_checks=2,worst_case_s="19",first_object_id="C"),
                                             dict(worst_case_checks=3,worst_case_s="11",first_object_id="C")])

    def test_witness_replays_at_regime_consistent_maximum(self):
        p=plan();w=p["observed_policy"]["worst_case_witness"];clock=F(0);rows=[]
        for item in w["steps"]:
            row=log(item["object_id"],item["outlet"],clock,item["opening_s"],item["reading_s"])
            rows.append(row);clock=F(row["end_s"])
        r,_=audit_inspection_log(p,rows)
        self.assertEqual((r["status"],r["conclusion"],r["matched_work_s"]),("finished",w["conclusion"],"11"))
        self.assertEqual(r["compatible_scenarios"],w["compatible_scenarios"])

    def test_declared_two_check_cap(self):
        p=plan(max_checks=2)
        self.assertEqual((p["selected_worst_case_checks"],p["minimum_worst_case_s"],p["time_limit_verdict"]),(2,"19","exceeds"))
        self.assertEqual(plan(max_checks=1)["status"],"no_plan_within_check_cap")

    def test_zero_work_budget_versus_already_decided(self):
        p=plan(policy_budget=0)
        self.assertEqual((p["status"],p["time_limit_verdict"],p["frontier_complete_through_checks"]),("policy_budget_exhausted","undetermined",0))
        q=plan(policy_budget=0,limit=1)
        self.assertEqual((q["status"],q["minimum_worst_case_s"]),("decided","0"))

    def test_partial_policy_search_retains_only_certified_depths(self):
        exact=plan(max_checks=2);work=sum(exact["policy_work"].values())
        p=plan(policy_budget=work)
        self.assertEqual((p["status"],p["minimum_worst_case_s"],p["verified_worst_case_s"]),("policy_budget_exhausted",None,"19"))
        self.assertEqual((p["information_comparison"]["through_checks"],p["time_limit_verdict"]),(2,"undetermined"))
        self.assertEqual(plan(policy_budget=work,time_limit_s=19)["time_limit_verdict"],"met_by_verified_plan")
        proof,_=audit_inspection_log(p,[])
        self.assertEqual((proof["checklist"],proof["next_object_id"]),("verified","C"))

    def test_material_state_budget_independent_of_policy_budget(self):
        p=plan(plan_budget=32)
        self.assertEqual((p["status"],p["verified_worst_case_s"],p["material_complete_through_checks"]),("plan_budget_exhausted","19",2))
        self.assertIsNone(plan(plan_budget=0)["observed_policy"])

    def test_two_four_second_checks_take_different_routes(self):
        p=plan()
        for u,v,name,oid,remaining,finish in ((1,3,"slow_reading","A","5","9"),(2,2,"slow_retrieval","B","4","8")):
            r,steps=audit_inspection_log(p,[log("C","reject",0,u,v)])
            self.assertEqual((r["matched_work_s"],r["next_object_id"],r["remaining_worst_s"],r["projected_finish_active_s"]),("4",oid,remaining,finish))
            self.assertEqual(steps[0]["compatible_after"],[name])

    def test_first_observation_matches_closed_bounds_exactly(self):
        p=plan();eps=F(1,10**19)
        for u,v,names,next_id in [(1,2,["slow_reading","slow_retrieval"],"B"),(1+eps,2,["slow_retrieval"],"B"),
                                  (1,2+eps,["slow_reading"],"A"),(1+eps,2+eps,[],None)]:
            r,_=audit_inspection_log(p,[log("C","reject",0,u,v)])
            self.assertEqual((r["compatible_scenarios"],r["next_object_id"]),(names,next_id))

    def test_fast_observation_does_not_identify_a_condition(self):
        r,_=audit_inspection_log(plan(),[log("C","reject",0,0,0)])
        self.assertEqual(len(r["compatible_scenarios"]),2)
        self.assertEqual(r["projected_finish_active_s"],"8")

    def test_waits_are_excluded_from_active_deadline(self):
        p=plan();r,_=audit_inspection_log(p,load_rows(SCENE/"observed_worst_wait.csv"))
        self.assertEqual((r["matched_work_s"],r["matched_wait_s"],r["matched_elapsed_s"]),("11","2","13"))
        self.assertTrue(r["work_within_limit"]);self.assertFalse(r["elapsed_within_limit"])

    def test_outside_every_model_preserves_material_observation(self):
        r,_=audit_inspection_log(plan(),[log("C","reject",0,2,3),log("A","product",5,1,1)])
        self.assertEqual((r["status"],r["matched_steps"],r["unprocessed_rows"]),("outside_all_declared_scenarios",1,1))
        self.assertEqual(set(r["possible_outcomes"]),{"at_or_below_limit","above_limit"})
        self.assertIsNone(r["remaining_worst_s"]);self.assertIsNone(r["next_object_id"])

    def test_outside_model_at_conclusion_returns_material_decision(self):
        p=plan()
        rows=[log("C","product",0,1,2),log("D","reject",3,1,7)]
        r,_=audit_inspection_log(p,rows)
        self.assertEqual((r["status"],r["conclusion"]),("outside_all_declared_scenarios","at_or_below_limit"))
        self.assertIsNone(r["projected_finish_active_s"])

    def test_off_checklist_history_is_not_charged_in_follow_mode(self):
        r,_=audit_inspection_log(plan(),[log("B","reject",0,1,4)])
        self.assertEqual((r["status"],r["matched_steps"],r["unprocessed_rows"],r["next_object_id"]),("off_checklist",0,1,"C"))
        self.assertIsNone(r["projected_finish_active_s"])

    def test_mismatched_or_overlapping_logs_raise(self):
        for rows in ([dict(log("C","reject",0,1,2),run_id="elsewhere")],
                     [log("C","reject",0,1,2),log("B","product",2,0,1)]):
            with self.assertRaises(ValueError):audit_inspection_log(plan(),rows)

    def test_serialized_scenario_map_order_has_no_meaning(self):
        p=plan();root=p["observed_policy"]["nodes"][0]
        root["time_bounds"]=dict(reversed(list(root["time_bounds"].items())))
        r,_=audit_inspection_log(p,[log("C","reject",0,1,2)])
        self.assertEqual(r["compatible_scenarios"],["slow_reading","slow_retrieval"])

    def test_zero_single_scenario_and_fractional_times(self):
        raw=settings();m=raw["scenarios"]["slow_reading"];raw["scenarios"]={"only":m}
        for s in m["open_s"]:m["open_s"][s]=0
        for rec in m["checks"].values():rec.update(product_s="1/7",reject_s="1/7")
        p=plan(timing=raw,time_limit_s="2/7")
        self.assertEqual((p["minimum_worst_case_s"],p["information_comparison"]["time_saved_s"]),("2/7","0"))
        for rec in m["checks"].values():rec.update(product_s=0,reject_s=0)
        p=plan(timing=raw,time_limit_s=0)
        self.assertEqual((p["minimum_worst_case_s"],p["selected_worst_case_checks"]),("0",2))

    def test_legacy_modes_and_unpriced_candidate(self):
        with self.assertRaisesRegex(ValueError,"named"):plan(timing=load_inspection_times(SCENE/"inspection_times.json"))
        with self.assertRaisesRegex(ValueError,"requires"):plan(timing=None)
        with self.assertRaisesRegex(ValueError,"policy_budget"):plan(observe_times=False,policy_budget=2)
        with self.assertRaisesRegex(ValueError,"nonnegative"):plan(policy_budget=True)
        raw=settings()
        for p in raw["scenarios"].values():del p["checks"]["A"]
        self.assertEqual(plan(timing=raw)["detail"]["missing_object_ids"],["A"])

    def test_restrictions_and_known_sources_condition_future_choices(self):
        p=plan(eligible_ids=["B","C","D"],reviewed={"B":"product"},opened_sources=["local"])
        self.assertEqual((p["observed_policy"]["nodes"][0]["object_id"],p["minimum_worst_case_s"]),("D","4"))
        self.assertEqual(plan(eligible_ids=[],policy_budget=0)["status"],"unresolvable_by_outlet_checks")

    def test_resume_prior_out_of_order_but_valid_choice(self):
        p=resume([log("B","reject",0,1,4)],max_checks=3);s=p["session"]
        self.assertEqual((s["spent_active_s"],s["remaining_work_bound_s"],s["projected_finish_active_s"]),("5","8","13"))
        self.assertEqual((s["next_object_id"],s["session_time_verdict"],s["checks_left"]),("C","exceeds",2))
        self.assertEqual((s["compatible_scenarios"],s["open_sources"]),(["slow_reading"],["local"]))

    def test_resume_of_valid_prefix_agrees_with_follow(self):
        rows=[log("C","reject",1,1,3)];f,_=audit_inspection_log(plan(max_checks=3),rows);r=resume(rows,max_checks=3)["session"]
        self.assertEqual((r["remaining_work_bound_s"],r["next_object_id"],r["projected_finish_active_s"]),
                         (f["remaining_worst_s"],f["next_object_id"],f["projected_finish_active_s"]))
        self.assertEqual((r["spent_wait_s"],r["remaining_allowance_s"]),("1","7"))

    def test_resume_after_all_models_fail_uses_count_only(self):
        p=resume([log("C","reject",0,2,3)]);s=p["session"]
        self.assertEqual((p["minimum_worst_case_checks"],s["next_object_id"],s["first_incompatible_step"]),(1,"A",1))
        self.assertIsNone(s["projected_finish_active_s"]);self.assertEqual(s["session_time_verdict"],"undetermined")
        self.assertEqual(s["open_sources"],["local"])

    def test_resume_complete_independent_history_after_timing_failure(self):
        p=resume(load_rows(SCENE/"review_mixed.csv"));s=p["session"]
        self.assertEqual((s["conclusion"],s["projected_finish_active_s"],s["remaining_work_bound_s"]),("above_limit","9","0"))
        self.assertEqual((s["timing_status"],s["bound_kind"]),("outside_all_declared_scenarios","finished"))

    def test_resume_consumes_repeated_confirmations_individually(self):
        p=resume([log("C","reject",0,1,2),log("C","reject",3,0,2)],max_checks=1)
        s=p["session"];self.assertEqual((s["spent_checks"],s["checks_left"],s["confirmed_outlets"]),(2,-1,{"C":"reject"}))
        self.assertTrue(s["check_cap_already_exceeded"]);self.assertEqual(p["status"],"no_plan_within_check_cap")

    def test_negative_remaining_time_is_not_reset_to_a_new_deadline(self):
        s=resume(load_rows(SCENE/"review_mixed.csv"),time_limit_s=8)["session"]
        self.assertEqual((s["remaining_allowance_s"],s["session_time_verdict"],s["conclusion"]),("-1","already_exceeded","above_limit"))

    def test_resume_an_empty_history_preserves_optimum(self):
        r=resume([]);self.assertEqual((r["minimum_worst_case_s"],r["session"]["spent_active_s"]),("11","0"))
        self.assertEqual(r["session"]["confirmed_outlets"],{})

    def test_history_and_preconfirmed_facts_must_agree(self):
        for history,kw in [([log("C","reject",0,0,1),log("C","product",1,0,0)],{}),
                           ([log("C","reject",0,0,1)],{"reviewed":{"C":"product"}}),
                           ([log("G0","product",0,0,1)],{}),([log("unknown","product",0,0,1)],{})]:
            with self.subTest(history=history),self.assertRaises(ValueError):resume(history,**kw)

    def test_resume_source_validation_and_set_semantics(self):
        with self.assertRaises(ValueError):resume([],opened_sources=["local","local"])
        with self.assertRaises(ValueError):resume([],timing=None)
        with self.assertRaises(ValueError):resume([],max_checks=True)
        r=resume([log("C","reject",0,0,2)],opened_sources=["local"],eligible_ids=["A","B","D"])
        self.assertEqual(r["session"]["initial_open_sources"],["local"])

    def test_material_conflicts_survive_timing_fallback(self):
        raw=settings()
        for model in raw["scenarios"].values():
            model["checks"]["G0"]={"source_id":"local","product_s":1,"reject_s":1}
        r=resume([log("G0","reject",0,99,99)],timing=raw)
        self.assertEqual(r["status"],"infeasible");self.assertIsNone(r["session"]["conclusion"])

    def test_cli_and_checked_file_names(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"follow"
            cmd=["plan-outlet-checks",str(SCENE),str(out),"--limit",".6","--times",str(SCENE/"session_scenarios.json"),
                 "--observe-times","--review-log",str(SCENE/"observed_read_slow.csv")]
            self.assertEqual(main(cmd),0)
            nodes=load_rows(out/"policy_nodes.csv");edges=load_rows(out/"policy_transitions.csv")
            self.assertEqual(nodes[0]["object_id"],"C")
            self.assertEqual(len(edges),sum(len(n.get("transitions",[])) for n in plan()["observed_policy"]["nodes"]))
            self.assertEqual(json.loads(load_rows(out/"timing_steps.csv")[0]["compatible_after"]),["slow_reading"])
        with TemporaryDirectory() as tmp:
            d=Path(tmp);save_inspection_report(d,plan(plan_budget=32))
            self.assertEqual(set(x.name for x in d.iterdir()),{"plan.json","verified_policy_nodes.csv","verified_policy_bounds.csv","verified_policy_transitions.csv"})

    def test_invalid_resume_creates_no_partial_output(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/"invalid"
            with self.assertRaises(SystemExit):
                main(["plan-outlet-checks",str(SCENE),str(dest),"--limit",".6","--resume-log",str(SCENE/"review_mixed.csv")])
            self.assertFalse(dest.exists())

    def test_verified_only_projection_keeps_inconclusive_deadline(self):
        # With no prior observations the depth-two policy retained under a 32-state
        # balance budget costs 19 s; a shorter policy outside the search is possible.
        r=resume([],plan_budget=32,time_limit_s=11)["session"]
        self.assertEqual((r["bound_kind"],r["projected_finish_active_s"],r["session_time_verdict"]),("verified","19","undetermined"))
