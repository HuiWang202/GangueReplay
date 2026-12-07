"""Regression cases for closed-batch outlet weights and exported inference."""
import csv
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

from ganguereplay import Config, Object, OutletEvent, OutletWeighing, assess_outlets
from ganguereplay.cli import main
from ganguereplay.files import load_outlet_events, load_outlet_weighing, load_reference, load_scene, save_scene

EX = Path(__file__).resolve().parents[1]/"examples"

def command(*args):
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        return main(list(map(str,args)))

def audit(scene="outlet_weighed", *, args=None):
    folder = EX/scene
    return assess_outlets(load_reference(folder),load_outlet_events(folder),Config(),
                          weighing=load_outlet_weighing(folder),**(args or {})).balance

def simple(weights, rejected, *, labels=None, budget=100000):
    labels=labels or ["gangue"]*len(weights)
    objects=[Object(str(i),c,0,0,run_id="test",mass_kg=m) for i,(c,m) in enumerate(zip(labels,weights))]
    return assess_outlets(objects,[],Config(),weighing=OutletWeighing("test","hand",reject_kg=rejected),
                          balance_budget=budget).balance

def metric(result,name):
    row=result.summary["bounds"][name]
    return row["lower"],row["upper"],row["undefined_possible"]

class Endpoints(unittest.TestCase):
    def test_conflict_and_absence_can_both_be_resolved(self):
        a=audit()
        self.assertEqual(a.summary["feasible_assignments"],1)
        self.assertEqual([(r["object_id"],r["observed_status"],r["allowed_outlets"]) for r in a.routes
                          if r["basis"]=="net_mass_and_events"],[("C3","unobserved","product"),("G4","conflict","reject")])
        self.assertEqual(metric(a,"product_target_mass_share"),("1/2","1/2",False))

    def test_equal_mass_preserves_two_identities(self):
        a=audit("outlet_equal")
        self.assertEqual(a.summary["feasible_assignments"],2)
        self.assertEqual(metric(a,"product_target_mass_share"),("3/5","7/10",False))
        self.assertEqual({r["object_id"] for r in a.routes if r["basis"]=="unresolved"},{"C3","G4"})

    def test_indivisibility_rules_out_an_interior_total(self):
        a=audit("outlet_impossible")
        self.assertEqual(a.summary["reason"],"no_whole_object_assignment")
        self.assertEqual(a.summary["feasible_assignments"],0)
        self.assertIsNone(a.summary["bounds"])
        self.assertFalse(a.witnesses or a.routes)

    def test_declared_mass_lies_outside_total(self):
        a=simple([.1],[2,2],budget=0)
        self.assertEqual(a.summary["status"],"infeasible")
        self.assertEqual(a.summary["transitions"],0)

    def test_resource_limit_is_separate_from_no_solution(self):
        a=audit(args={"balance_budget":0})
        self.assertEqual(a.summary["status"],"budget_exhausted")
        self.assertIsNone(a.summary["feasible_assignments"])
        self.assertIsNone(a.summary["bounds"])
        self.assertTrue(a.summary["event_only_bounds"])
        self.assertFalse(a.routes or a.witnesses)

    def test_exact_transition_boundary(self):
        n=audit().summary["transitions"]
        self.assertEqual(audit(args={"balance_budget":n-1}).summary["status"],"budget_exhausted")
        self.assertEqual(audit(args={"balance_budget":n}).summary["status"],"feasible")

    def test_full_routes_need_no_search(self):
        o=Object("p","coal",0,0,run_id="s",mass_kg="0.3")
        e=OutletEvent("s","e","p",1,"product")
        a=assess_outlets([o],[e],Config(),weighing=OutletWeighing("s","scale",product_kg=[".3",".3"]),balance_budget=0).balance
        self.assertEqual(a.summary["feasible_assignments"],1)
        self.assertEqual(metric(a,"reject_target_mass_share"),(None,None,True))

    def test_empty_and_conditionally_empty_bins(self):
        a=simple([.1],[0,.1])
        self.assertEqual(metric(a,"product_target_mass_share"),("1","1",True))
        self.assertEqual(metric(a,"reject_target_mass_share"),("1","1",True))
        self.assertEqual(metric(a,"non_target_reject_mass_fraction"),(None,None,True))
        self.assertEqual(a.summary["feasible_assignments"],2)

    def test_empty_batch_supports_only_zero_and_undefined_metrics(self):
        a=simple([],[0,0],budget=0)
        self.assertEqual(a.summary["feasible_assignments"],1)
        self.assertFalse(a.witnesses or a.routes)
        self.assertTrue(all(d==dict(lower=None,upper=None,undefined_possible=True) for d in a.summary["bounds"].values()))
        self.assertEqual(simple([],[1,1]).summary["feasible_assignments"],0)

    def test_incomplete_weighing_preserves_identified_event_report(self):
        obj=Object("p","coal",0,0,run_id="s")
        a=assess_outlets([obj],[OutletEvent("s","e","p",1,"reject")],Config(),weighing=OutletWeighing("s","scale",reject_kg=[1,1]))
        self.assertEqual(a.balance.summary["status"],"incomplete_masses")
        self.assertEqual(a.balance.summary["missing_weight_ids"],["p"])
        self.assertEqual(a.summary["non_target"]["count_reject_fraction"]["point"],1)

    def test_witnesses_are_whole_partitions(self):
        a=audit("outlet_equal")
        self.assertEqual(len(a.witnesses),12)
        for r in a.witnesses:
            self.assertEqual(set(r["rejected_ids"]) & {"C3","G4"},set(r["rejected_ids"])-{"C1","G2","G3"})
            self.assertEqual(len(r["rejected_ids"]),4)
            self.assertEqual((r["reject_kg"],r["product_kg"]),("8","10"))

    def test_changing_row_order_does_not_change_witnesses(self):
        folder=EX/"outlet_equal"
        a=assess_outlets(reversed(load_reference(folder)),reversed(load_outlet_events(folder)),Config(),weighing=load_outlet_weighing(folder)).balance
        self.assertEqual(a,audit("outlet_equal"))

    def test_no_double_use_of_repeated_terminal_events(self):
        folder=EX/"outlet_weighed"
        a=assess_outlets(load_reference(folder),load_outlet_events(folder)*3,Config(),weighing=load_outlet_weighing(folder)).balance
        self.assertEqual(a,audit())

    def test_count_bounds_are_independent_of_weight_extrema(self):
        a=simple([1,1,2,2],[2,2],labels=["gangue","gangue","gangue","coal"])
        self.assertEqual(metric(a,"target_reject_count_fraction"),("0","2/3",False))
        self.assertEqual(metric(a,"target_reject_mass_fraction"),("0","1/2",False))
        self.assertEqual(a.summary["feasible_assignments"],3)

    def test_product_only_ticket_is_complementary(self):
        folder=EX/"outlet_weighed";t=load_outlet_weighing(folder)
        a=assess_outlets(load_reference(folder),load_outlet_events(folder),Config(),weighing=replace(t,reject_kg=None)).balance
        self.assertEqual(a.witnesses,audit().witnesses)
        self.assertEqual(a.routes,audit().routes)

    def test_both_ticket_intervals_must_hold(self):
        o=Object("a","coal",0,0,run_id="s",mass_kg=1)
        a=assess_outlets([o],[],Config(),weighing=OutletWeighing("s","two scales",[1,1],[1,1])).balance
        self.assertEqual(a.summary["status"],"infeasible")

    def test_input_decimal_equality_and_strict_boundary(self):
        a=simple(["0.1","0.2"],[".3",".3"])
        self.assertEqual(a.summary["feasible_assignments"],1)
        self.assertEqual(simple(["1.000000000000000001"],["1","1"]).summary["status"],"infeasible")
        self.assertEqual(simple(["1.000000000000000001"],["1.000000000000000001"]*2).summary["status"],"feasible")

    def test_missing_and_invalid_spec_fields(self):
        for data in ({"reject_kg":[True,1]},{"product_kg":[-1,2]},{"reject_kg":[2,1]},
                     {"product_kg":[float("nan"),2]},{"reject_kg":1},{"reject_kg":[0,"Infinity"]},{}):
            with self.subTest(data=data),self.assertRaises(ValueError):
                OutletWeighing("s","source",**data)
        for run,source in [(" ","source"),("test"," ")]:
            with self.assertRaises(ValueError):OutletWeighing(run,source,[0,0])

    def test_wrong_run_and_invalid_budget(self):
        o=Object("a","coal",0,0,run_id="s",mass_kg=1)
        with self.assertRaisesRegex(ValueError,"another run"):
            assess_outlets([o],[],Config(),weighing=OutletWeighing("x","scale",[1,1]))
        for value in (-1,True,1.5):
            with self.assertRaises(ValueError):simple([1],[1,1],budget=value)

class Commands(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.scene=self.root/"scene"
        shutil.copytree(EX/"outlet_weighed",self.scene)

    def outputs(self,root):
        return {p.relative_to(root):p.read_bytes() for p in root.rglob("*") if p.is_file()}

    def test_replay_and_standalone_write_same_evidence(self):
        command("replay",self.scene,self.root/"r")
        command("outlets",self.scene,self.root/"o")
        self.assertEqual(self.outputs(self.root/"o/mass_balance"),self.outputs(self.root/"r/outlets/mass_balance"))

    def test_scale_only_with_no_frames_or_identity_log(self):
        for name in ("frames.csv","outlets.csv","config.json","detections.csv"):(self.scene/name).unlink()
        command("outlets",self.scene,self.root/"o")
        d=json.loads((self.root/"o/mass_balance/summary.json").read_text())
        self.assertEqual(d["status"],"feasible")
        self.assertGreater(d["feasible_assignments"],1)

    def test_missing_file_and_empty_event_table_are_equivalent(self):
        p=self.scene/"outlets.csv"
        p.write_text(p.read_text().splitlines()[0]+"\n")
        command("replay",self.scene,self.root/"a")
        p.unlink();command("replay",self.scene,self.root/"b")
        self.assertEqual(self.outputs(self.root/"a"),self.outputs(self.root/"b"))

    def test_ticket_cannot_change_any_previous_policy_output(self):
        command("replay",self.scene,self.root/"a")
        (self.scene/"outlet_weighing.json").unlink()
        command("replay",self.scene,self.root/"b")
        a={k:v for k,v in self.outputs(self.root/"a").items() if "mass_balance" not in k.parts}
        self.assertEqual(a,self.outputs(self.root/"b"))
        self.assertEqual(a,self.outputs(EX/"outlet_trace_expected"))

    def test_parse_error_aborts_staged_replay(self):
        ticket=self.scene/"outlet_weighing.json"
        for s in ('{"reject_kg":[0,1]}','{"run_id":"a","source":"b","reject_kg":[0,1],"reject_kg":[0,2]}',
                  '{"run_id":"SYNTHETIC-OUTLET-01","source":"s","reject_kg":null}',"[]"):
            ticket.write_text(s)
            with self.assertRaises(SystemExit):command("replay",self.scene,self.root/"x")
            self.assertFalse((self.root/"x").exists())

    def test_numeric_json_and_csv_preserve_decimal_information(self):
        ticket=self.scene/"outlet_weighing.json"
        (self.scene/"outlets.csv").unlink()
        (self.scene/"truth.csv").write_text("object_id,label,zero_s,y_m,run_id,mass_kg\nx,coal,0,0,s,1.000000000000000001\n")
        ticket.write_text('{"run_id":"s","source":"scale","reject_kg":[1.000000000000000001,1.000000000000000001]}')
        command("outlets",self.scene,self.root/"o")
        self.assertEqual(json.loads((self.root/"o/mass_balance/summary.json").read_text())["status"],"feasible")
        f,cohort,cfg=load_scene(self.scene)
        save_scene(self.root/"copy",f,cohort,cfg)
        self.assertEqual(load_reference(self.root/"copy")[0].exact_mass_kg,Fraction("1.000000000000000001"))

    def test_stationary_clock_export_retains_ticket_and_decisions(self):
        fields={"frames.csv":["capture_s","ready_s"],"truth.csv":["zero_s"],"outlets.csv":["t_s"]}
        mapping=dict(run_id="SYNTHETIC-OUTLET-01",reference_clock="host",devices={},
                     channels={n:{col:"host" for col in cols} for n,cols in fields.items()})
        (self.scene/"clock_map.json").write_text(json.dumps(mapping))
        (self.scene/"clock_pulses.csv").write_text("run_id,device,pulse_id,role,local_s,reference_s,uncertainty_s\n")
        command("align-clocks",self.scene,self.root/"aligned")
        self.assertEqual((self.root/"aligned/outlet_weighing.json").read_bytes(),(self.scene/"outlet_weighing.json").read_bytes())
        command("outlets",self.scene,self.root/"raw")
        command("outlets",self.root/"aligned",self.root/"roundtrip")
        self.assertEqual(self.outputs(self.root/"raw/mass_balance"),self.outputs(self.root/"roundtrip/mass_balance"))

    def test_budget_and_infeasibility_are_inspectable_results(self):
        command("outlets",self.scene,self.root/"budget","--balance-budget",1)
        command("outlets",EX/"outlet_impossible",self.root/"bad")
        for output,status in [("budget","budget_exhausted"),("bad","infeasible")]:
            p=self.root/output
            self.assertEqual(json.loads((p/"mass_balance/summary.json").read_text())["status"],status)
            self.assertTrue((p/"objects.csv").is_file())
            self.assertEqual(len((p/"mass_balance/extrema.csv").read_text().splitlines()),1)

    def test_existing_destination_is_preserved(self):
        dest=self.root/"existing";dest.mkdir()
        (dest/"note").write_text("keep")
        with self.assertRaises(SystemExit):command("replay",self.scene,dest)
        self.assertEqual(self.outputs(dest),{Path("note"):b"keep"})
