import csv
import json
import unittest
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from ganguereplay import Config, Object, OutletEvent, OutletWeighing, plan_outlet_checks
from ganguereplay.cli import main
from ganguereplay.files import load_reference, load_outlet_events, load_outlet_weighing, load_scale_offset

EX = Path(__file__).resolve().parents[1] / "examples"


def case(name, limit="3/5", **opts):
    scene = EX / name
    cfg = Config(**json.loads((scene/"config.json").read_text()))
    return plan_outlet_checks(load_reference(scene), load_outlet_events(scene) or (), cfg, limit=limit,
                              weighing=load_outlet_weighing(scene), scale_offset=load_scale_offset(scene), **opts)


class InspectionTests(unittest.TestCase):
    def test_adaptive_tree(self):
        plan = case("inspection_adaptive")
        self.assertEqual((plan["status"],plan["minimum_worst_case_checks"]),("plan_found",2))
        self.assertEqual(plan["root"]["feasible_assignments"],8)
        root=plan["tree"]
        self.assertEqual(root["object_id"],"C")
        self.assertEqual({k:t["object_id"] for k,t in root["branches"].items()},{"product":"D","reject":"A"})

    def test_previously_reviewed_piece_changes_second_check(self):
        for outlet, expected in (("product","D"),("reject","A")):
            with self.subTest(outlet=outlet):
                plan=case("inspection_adaptive",reviewed={"C":outlet})
                self.assertEqual((plan["minimum_worst_case_checks"],plan["tree"]["object_id"]),(1,expected))

    def test_follow_second_branch(self):
        plan=case("inspection_adaptive",reviewed=[("C","product"),("D","reject")])
        self.assertEqual(plan["tree"]["possible_outcomes"],["at_or_below_limit"])
        self.assertEqual(plan["tree"]["bounds"]["upper"],"3/5")

    def test_budget_boundary_completes_deterministically(self):
        n=case("inspection_adaptive")["evaluated_states"]
        self.assertEqual(case("inspection_adaptive",plan_budget=n)["status"],"plan_found")
        small=case("inspection_adaptive",plan_budget=n-1)
        self.assertEqual((small["status"],small["tree"],small["minimum_worst_case_checks"]),
                         ("plan_budget_exhausted",None,None))

    def test_zero_planning_budget(self):
        p=case("inspection_adaptive",plan_budget=0)
        self.assertEqual((p["evaluated_states"],p["root"],p["status"]),(0,None,"plan_budget_exhausted"))

    def test_zero_balance_budget(self):
        p=case("inspection_adaptive",balance_budget=0)
        self.assertEqual((p["evaluated_states"],p["root"],p["status"]),(1,None,"balance_budget_exhausted"))

    def test_restricted_camera_access(self):
        p=case("inspection_adaptive",eligible_ids=("C",))
        self.assertEqual(p["status"],"unresolvable_by_outlet_checks")
        self.assertEqual(p["detail"]["reason"],"accessible_outlets_identical")
        self.assertEqual(set(p["detail"]["eligible_signature"]),{"C"})
        self.assertIsNone(p["detail"]["sufficient_mass_check"])

    def test_empty_eligible_list(self):
        p=case("scale_split",".65",eligible_ids=[])
        self.assertEqual(p["status"],"unresolvable_by_outlet_checks")
        self.assertEqual(p["detail"]["eligible_signature"],{})

    def test_rounded_limit_is_not_used(self):
        exact=case("scale_shared","100/167")
        lower=case("scale_shared","0.598802395209580838323")
        self.assertEqual(exact["root"]["possible_outcomes"],["at_or_below_limit"])
        self.assertEqual(lower["root"]["possible_outcomes"],["above_limit"])

    def test_one_check_shared_scale(self):
        p=case("scale_split","0.65")
        self.assertEqual(p["tree"]["object_id"],"C3")
        self.assertEqual(p["tree"]["branches"]["product"]["bounds"]["lower"],"100/167")
        self.assertEqual(p["tree"]["branches"]["reject"]["bounds"]["upper"],"349/499")

    def test_use_accessible_alternative(self):
        p=case("scale_split","0.65",eligible_ids=["G4"])
        self.assertEqual((p["minimum_worst_case_checks"],p["tree"]["object_id"]),(1,"G4"))

    def test_resolve_preexisting_conflicting_tags(self):
        p=case("scale_split","0.65",reviewed=[("G4","product")])
        self.assertEqual(p["root"]["possible_outcomes"],["above_limit"])

    def test_independent_review_contradicts_single_tag(self):
        p=case("scale_split","0.65",reviewed=[("G1","reject")])
        self.assertEqual(p["status"],"infeasible")
        self.assertEqual(p["detail"]["reason"],"review_contradicts_identified_outlet")
        self.assertIsNone(p["tree"])

    def test_jointly_impossible_reviewed_outlets(self):
        p=case("scale_split","0.65",reviewed=[("G4","product"),("C3","product")])
        self.assertEqual(p["status"],"infeasible")
        self.assertIsNone(p["tree"])

    def test_original_mass_conflict(self):
        p=case("scale_check_conflict")
        self.assertEqual(p["status"],"infeasible")
        self.assertEqual(p["detail"]["input_conflict"]["gap_kg"],"1/50")

    def test_mass_uncertainty_after_full_identification(self):
        p=case("mass_composition")
        proof=p["detail"]
        self.assertEqual(proof["reason"],"mass_uncertainty_at_fixed_outlets")
        self.assertEqual((proof["bounds"]["lower"],proof["bounds"]["upper"]),("295/501","305/501"))
        left,right=proof["endpoints"]
        self.assertEqual(left["rejected_ids"],right["rejected_ids"])
        self.assertNotEqual(left["object_masses_kg"],right["object_masses_kg"])

    def test_single_piece_reweigh_threshold(self):
        p=case("mass_composition")
        self.assertEqual(p["detail"]["sufficient_mass_check"],dict(group="target",object_ids=["G1"],
            comparison="<=",cutoff_kg="1503/250",known_product_net_kg="501/50",quantity="sum_of_true_masses_kg"))

    def test_nontarget_reweigh_complement(self):
        truth=[Object(i,l,0,0,"r","1",lo,hi) for i,l,lo,hi in
               (("a","debris",".8","1.2"),("b","gangue",".8","1.2"),("c","coal",".7","1.3"))]
        events=[OutletEvent("r",o.id,o.id,1,"product") for o in truth]
        ticket=OutletWeighing("r","bin",product_kg=(3,3))
        proof=plan_outlet_checks(truth,events,Config(),weighing=ticket,limit="2/3")["detail"]
        self.assertEqual((proof["sufficient_mass_check"]["object_ids"],proof["sufficient_mass_check"]["comparison"],
                          proof["sufficient_mass_check"]["cutoff_kg"]),(["c"],">=","1"))
        wide=plan_outlet_checks(truth,events,Config(),weighing=replace(ticket,product_kg=(2,4)),limit="2/3")
        self.assertIsNone(wide["detail"]["sufficient_mass_check"])

    def test_preexisting_check_already_decides(self):
        p=case("scale_checked","0.65",eligible_ids=[])
        self.assertEqual((p["minimum_worst_case_checks"],p["tree"]["possible_outcomes"]),(0,["above_limit"]))

    def test_empty_product_distinct_from_below_limit(self):
        truth=[Object("T","gangue",0,0,"r",1)]
        p=plan_outlet_checks(truth,(),Config(),limit=1)
        self.assertEqual(set(p["root"]["possible_outcomes"]),{"at_or_below_limit","empty_product"})
        self.assertEqual(p["tree"]["branches"]["reject"]["possible_outcomes"],["empty_product"])

    def test_empty_product_as_only_answer(self):
        truth=[Object("C","coal",0,0,"r",2)]
        p=plan_outlet_checks(truth,(),Config(),weighing=OutletWeighing("r","bin",product_kg=(0,0)),limit=0)
        self.assertEqual((p["status"],p["root"]["possible_outcomes"]),("decided",["empty_product"]))

    def test_empty_product_certificate(self):
        p=plan_outlet_checks([Object("C","coal",0,0,"r",2)],(),Config(),limit=0,eligible_ids=[])
        self.assertEqual(p["detail"]["empty_product_rejected_ids"],["C"])
        self.assertEqual(p["detail"]["possible_outcomes"],["at_or_below_limit","empty_product"])

    def test_mass_without_net_ticket(self):
        truth=[Object("G","gangue",0,0,"r",1),Object("C","coal",0,0,"r",1)]
        p=plan_outlet_checks(truth,[OutletEvent("r","a","C",1,"product")],Config(),limit="1/3")
        self.assertEqual((p["minimum_worst_case_checks"],p["tree"]["object_id"]),(1,"G"))

    def test_missing_mass_is_identified(self):
        p=plan_outlet_checks([Object("a","coal",0,0,"r")],[],Config(),limit=0)
        self.assertEqual((p["status"],p["detail"]["missing_weight_ids"]),("incomplete_masses",["a"]))
        self.assertIsNone(p["minimum_worst_case_checks"])

    def test_exact_limit_validation(self):
        for invalid in ("-0.01","1.0001","NaN",False,"7/0",float("inf")):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                case("scale_split",invalid)

    def test_ids_must_belong_to_cohort_and_be_unique(self):
        for opts in ({"eligible_ids":["Z"]},{"eligible_ids":["A","A"]},{"eligible_ids":"A"},
                     {"reviewed":[("X","reject")]},{"reviewed":[("A","product"),("A","reject")]},
                     {"reviewed":[("A","unknown")]}):
            with self.subTest(opts=opts),self.assertRaises(ValueError):
                case("inspection_adaptive",**opts)

    def test_budget_types(self):
        for opts in ({"balance_budget":-1},{"plan_budget":True},{"plan_budget":1.5}):
            with self.subTest(opts=opts),self.assertRaises(ValueError):
                case("inspection_adaptive",**opts)

    def test_empty_or_mixed_cohort(self):
        with self.assertRaises(ValueError):
            plan_outlet_checks([],[],Config(),limit=1)
        objects=[Object("a","coal",0,0,"r",1),Object("b","coal",0,0,"q",1)]
        with self.assertRaises(ValueError):
            plan_outlet_checks(objects,[],Config(),limit=1)

    def test_output_invariant_to_row_order(self):
        f=EX/"inspection_adaptive";truth=load_reference(f);events=load_outlet_events(f)
        def run(t,e):
            return plan_outlet_checks(t,e,Config(),limit=Fraction(3,5),weighing=load_outlet_weighing(f))
        self.assertEqual(run(truth,events),run(reversed(truth),reversed(events)))

    def test_cli_matches_python_and_leaves_evidence_untouched(self):
        f=EX/"scale_split";snap={p.name:p.read_bytes() for p in f.iterdir()}
        with TemporaryDirectory() as temp:
            out=Path(temp)/"output"
            self.assertEqual(main(["plan-outlet-checks",str(f),str(out),"--limit","0.65",
                                   "--reviewed-reject","C3","--inspect-id","G4"]),0)
            result=json.loads((out/"plan.json").read_text())
            self.assertEqual(result,case("scale_split","0.65",reviewed={"C3":"reject"},eligible_ids=["G4"]))
        self.assertEqual(snap,{p.name:p.read_bytes() for p in f.iterdir()})

    def test_checklist_branches_match_exact_tree(self):
        with TemporaryDirectory() as temp:
            out = Path(temp)/"adaptive"
            main(["plan-outlet-checks", str(EX/"inspection_adaptive"), str(out), "--limit", "3/5"])
            with (out/"checklist.csv").open(newline="") as handle:
                rows = {int(r["step"]):r for r in csv.DictReader(handle)}
            self.assertEqual(len(rows), 7)
            root = json.loads((out/"plan.json").read_text())["tree"]
            def visit(index, node):
                row = rows[index]
                self.assertEqual(row["lower_target_fraction"], node["bounds"]["lower"])
                if node["kind"] == "conclusion":
                    self.assertEqual(row["conclusion"], node["possible_outcomes"][0])
                else:
                    self.assertEqual(row["object_id"], node["object_id"])
                    for outlet in ("product","reject"):
                        visit(int(row["if_"+outlet]), node["branches"][outlet])
            visit(1,root)

    def test_no_checklist_when_no_decision_tree_exists(self):
        with TemporaryDirectory() as temp:
            out = Path(temp)/"mass"
            main(["plan-outlet-checks",str(EX/"mass_composition"),str(out),"--limit","0.6"])
            self.assertEqual({f.name for f in out.iterdir()}, {"plan.json"})

    def test_cli_invalid_input_is_atomic(self):
        with TemporaryDirectory() as temp:
            out=Path(temp)/"bad"
            with self.assertRaises(SystemExit) as error:
                main(["plan-outlet-checks",str(EX/"inspection_adaptive"),str(out),"--limit","60%"])
            self.assertEqual(error.exception.code,2)
            self.assertFalse(out.exists())


if __name__=="__main__":
    unittest.main()
