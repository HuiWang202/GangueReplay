"""Shared scale calibration across the CLI, exact mass certificates and Python API."""
import csv
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from fractions import Fraction as F
from math import comb
from pathlib import Path

from ganguereplay import Config, Object, OutletEvent, OutletWeighing, ScaleCheck, ScaleOffset, assess_outlets
from ganguereplay.cli import main
from ganguereplay.files import load_outlet_events, load_outlet_weighing, load_reference, load_scale_offset

EX=Path(__file__).resolve().parents[1]/"examples"
PRODUCT="product_target_mass_share"


def case(name="scale_shared", budget=100000):
    f=EX/name
    return assess_outlets(load_reference(f),load_outlet_events(f),Config(),scale_offset=load_scale_offset(f),
                          weighing=load_outlet_weighing(f),balance_budget=budget)


def piece(i, mass=1, label="gangue", **extra):
    return Object(str(i),label,0,0,run_id="s",mass_kg=mass,**extra)


def scale(ids, span=("-.1",".1"), radius=0, checks=(), **extra):
    return ScaleOffset("s","A","reference",ids,span,radius,checks,**extra)


def identified(*labels):
    return [OutletEvent("s",str(i),str(i),1,label) for i,label in enumerate(labels)]


def cli(*args):
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        return main(list(map(str,args)))


class RouteAndCalibration(unittest.TestCase):
    def test_opposite_signed_corrections_do_not_swap_ids(self):
        a=case().balance
        self.assertEqual(a.summary["feasible_assignments"],1)
        self.assertEqual(a.summary["attainable_mass_ranges"][PRODUCT],[["100/167","100/167"]])
        self.assertEqual(a.summary["feasible_correction_ranges_kg"],[["0","0"]])
        self.assertEqual({r["object_id"]:r["allowed_outlets"] for r in a.routes if r["basis"]=="net_mass_and_events"},
                         {"G4":"reject","C3":"product"})

    def test_independent_intervals_can_fit_impossible_shared_batch(self):
        f=EX/"scale_conflict"
        a=case(f.name).balance
        b=assess_outlets(load_reference(f),load_outlet_events(f),Config(),weighing=load_outlet_weighing(f)).balance
        self.assertEqual(b.summary["feasible_assignments"],2)
        self.assertEqual(a.summary["feasible_correction_ranges_kg"],[])
        self.assertFalse(a.witnesses or a.routes)
        self.assertTrue(a.summary["event_only_bounds"])

    def test_single_bin_preserves_gap_in_possible_correction(self):
        s=case("scale_split").balance.summary
        self.assertEqual(s["feasible_correction_ranges_kg"],[["-1/50","-1/50"],["0","0"]])
        self.assertEqual(s["attainable_mass_ranges"][PRODUCT],[["100/167","100/167"],["349/499","349/499"]])

    def test_finite_bin_width_leaves_two_closed_correction_intervals(self):
        f=EX/"scale_split"
        ticket=replace(load_outlet_weighing(f),reject_kg=("8.000","8.002"))
        scale=load_scale_offset(f)
        def run(sc):
            return assess_outlets(load_reference(f),load_outlet_events(f),Config(),weighing=ticket,scale_offset=sc).balance
        self.assertEqual(run(scale).summary["feasible_correction_ranges_kg"],[["-1/50","-9/500"],["0","1/500"]])
        self.assertEqual(run(replace(scale,correction_kg=("-.01","-.01"))).summary["status"],"infeasible")

    def test_independent_check_rules_out_one_of_two_routes(self):
        s=case("scale_checked").balance.summary
        self.assertEqual(s["checked_correction_kg"],["-1/50","-9/500"])
        self.assertEqual(s["feasible_correction_ranges_kg"],[["-1/50","-1/50"]])
        self.assertEqual(s["feasible_assignments"],1)

    def test_every_endpoint_contains_one_correction_and_complete_masses(self):
        for name,expected in (("scale_shared","0"),("scale_checked","-1/50"),("scale_shift","1/100")):
            a=case(name).balance
            self.assertEqual(len(a.witnesses),12)
            for w in a.witnesses:
                b=F(w["correction_kg"]);m={k:F(v) for k,v in w["object_masses_kg"].items()}
                self.assertEqual(b,F(expected))
                self.assertEqual((m["G4"],m["C3"]),(1+b,F(51,50)+b))
                self.assertEqual(sum(m[x] for x in w["rejected_ids"]),F(w["reject_kg"]))
                self.assertEqual(sum(m.values()),F(w["reject_kg"])+F(w["product_kg"]))

    def test_repeatability_opens_routes_at_inclusive_ten_gram_threshold(self):
        f=EX/"scale_repeatability"
        def run(radius):
            return assess_outlets(load_reference(f),load_outlet_events(f),Config(),weighing=load_outlet_weighing(f),
                                  scale_offset=replace(load_scale_offset(f),repeatability_kg=radius)).balance
        self.assertEqual(run(".009999999999999999").summary["feasible_assignments"],0)
        a=run(".01")
        self.assertEqual(a.summary["feasible_assignments"],2)
        self.assertEqual(a.summary["feasible_correction_ranges_kg"],[["0","0"]])

    def test_known_routes_can_imply_fractional_gram_correction(self):
        o=[piece(i) for i in range(3)]
        a=assess_outlets(o,identified("reject","reject","reject"),Config(),scale_offset=scale(["0","1","2"]),
                weighing=OutletWeighing("s","scale",reject_kg=("3.001","3.001")),balance_budget=0).balance
        self.assertEqual(a.summary["feasible_correction_ranges_kg"],[["1/3000","1/3000"]])
        self.assertEqual(a.summary["transitions"],0)

    def test_interior_change_of_slope_can_attain_global_extreme(self):
        o=[piece(0,mass_low_kg="1",mass_high_kg="1.1"),piece(1,mass_low_kg=".9",mass_high_kg="1.1")]
        a=assess_outlets(o,identified("reject","product"),Config(),scale_offset=scale(["0","1"],("-.08",".08"),".05"),
                         weighing=OutletWeighing("s","scale",product_kg=(0,3))).balance
        row=next(w for w in a.witnesses if w["metric"]=="target_reject_mass_fraction" and w["endpoint"]=="lower")
        self.assertEqual((row["correction_kg"],F(row["numerator"],row["denominator"])),("1/20",F(10,21)))

    def test_event_fraction_uses_shared_bias_on_both_sides(self):
        a=assess_outlets([piece(0),piece(1)],identified("reject","product"),Config(),scale_offset=scale(["0","1"]))
        m=a.summary["target"]["mass"]
        self.assertEqual(m["reject_fraction_exact"],dict(lower="1/2",upper="1/2"))
        self.assertEqual(m["total_kg_bounds"],["9/5","11/5"])
        self.assertEqual(a.balance.summary["bounds"]["target_reject_mass_fraction"]["lower"],"1/2")

    def test_unknown_denominators_are_tracked_without_bin_ticket(self):
        a=assess_outlets([piece(0)],[],Config(),scale_offset=scale(["0"]),balance_budget=0).balance
        self.assertEqual(a.summary["feasible_assignments"],2)
        self.assertIsNone(a.summary["attainable_mass_ranges"])
        self.assertEqual(a.summary["bounds"][PRODUCT],{"lower":"1","upper":"1","undefined_possible":True})

    def test_row_order_and_retransmissions_do_not_change_certificates(self):
        f=EX/"scale_repeatability"
        a=assess_outlets(reversed(load_reference(f)),reversed(load_outlet_events(f)*2),Config(),scale_offset=load_scale_offset(f),
                         weighing=load_outlet_weighing(f)).balance
        self.assertEqual(a,case(f.name).balance)

    def test_reversed_target_labels_reverse_the_composition(self):
        f=EX/"scale_shared"
        a=assess_outlets(load_reference(f),load_outlet_events(f),replace(Config(),target_labels=("coal",)),
                         scale_offset=load_scale_offset(f),weighing=load_outlet_weighing(f)).balance
        self.assertEqual(a.summary["bounds"][PRODUCT]["lower"],"67/167")

    def test_no_partial_joint_estimate_on_budget_exhaustion(self):
        n=case().balance.summary["transitions"]
        a=case(budget=n-1).balance
        self.assertEqual(a.summary["status"],"budget_exhausted")
        self.assertIsNone(a.summary["bounds"])
        self.assertIsNone(a.summary["feasible_correction_ranges_kg"])
        self.assertFalse(a.routes or a.witnesses)
        self.assertEqual(case(budget=n).balance.summary["status"],"feasible")

    def test_inconsistent_reference_checks_precede_routing(self):
        checks=[ScaleCheck("up",1,("1.04","1.05")),ScaleCheck("down",1,(".95",".96"))]
        a=assess_outlets([piece(0)],[],Config(),scale_offset=scale(["0"],checks=checks))
        self.assertEqual(a.balance.summary["reason"],"no_common_input_correction")
        self.assertEqual(a.summary["target"]["mass"]["status"],"inconsistent_offset")
        self.assertIsNone(a.balance.summary["checked_correction_kg"])

    def test_check_conflict_names_two_incompatible_bounds_and_the_gap(self):
        checks=[ScaleCheck("high",1,("1.010","1.015")),ScaleCheck("low",1,(".985",".990"))]
        s=assess_outlets([piece(0)],[],Config(),scale_offset=scale(["0"],checks=checks)).balance.summary
        conflict=s["input_conflict"]
        self.assertEqual((conflict["lower_from"]["id"],conflict["upper_from"]["id"],conflict["gap_kg"]),("high","low","1/50"))
        self.assertEqual(len(s["correction_constraints"]),3)

    def test_absolute_item_bound_can_conflict_with_valid_check(self):
        o=piece(0,mass_low_kg=1,mass_high_kg=1)
        a=assess_outlets([o],[],Config(),scale_offset=scale(["0"],checks=[ScaleCheck("ref",1,("1.05","1.05"))])).balance
        self.assertEqual(a.summary["checked_correction_kg"],["1/20","1/20"])
        self.assertIsNone(a.summary["input_correction_kg"])

    def test_missing_raw_indication_keeps_count_evidence(self):
        a=assess_outlets([piece(0,None,mass_low_kg=".9",mass_high_kg="1.1")],identified("product"),Config(),scale_offset=scale(["0"]))
        self.assertEqual(a.balance.summary["missing_weight_ids"],["0"])
        self.assertEqual(a.balance.summary["status"],"incomplete_masses")
        self.assertEqual(a.summary["target"]["count_reject_fraction"]["point"],0)

    def test_untagged_missing_weight_does_not_erase_identified_classes(self):
        a=assess_outlets([piece(0),piece(1,None,"coal")],identified("product","reject"),Config(),scale_offset=scale(["0"]))
        self.assertEqual(a.balance.summary["missing_weight_ids"],["1"])
        self.assertEqual(a.summary["target"]["mass"]["reject_fraction"]["point"],0)
        self.assertEqual(a.summary["non_target"]["count_reject_fraction"]["point"],1)

    def test_separately_recorded_indication_can_lie_outside_absolute_bounds(self):
        o=piece(0,None,mass_low_kg="1.049",mass_high_kg="1.051")
        sc=scale(["0"],indications_kg={"0":"1"})
        a=assess_outlets([o],[],Config(),scale_offset=sc).balance
        self.assertEqual(a.summary["feasible_correction_ranges_kg"],[["49/1000","51/1000"]])
        self.assertEqual(replace(sc).indications_kg,sc.indications_kg)

    def test_repeatability_applies_to_reference_reading_as_well(self):
        sc=scale(["0"],radius=".01",checks=[ScaleCheck("c",1,("1.02","1.02"))])
        s=assess_outlets([piece(0)],[],Config(),scale_offset=sc).balance.summary
        self.assertEqual(s["checked_correction_kg"],["1/100","3/100"])

    def test_singleton_state_merging_retains_distinct_identity_count(self):
        objects=[piece(i) for i in range(30)]
        s=scale([str(i) for i in range(30)],(0,0))
        a=assess_outlets(objects,[],Config(),scale_offset=s,weighing=OutletWeighing("s","bin",(15,15))).balance
        self.assertEqual(a.summary["feasible_assignments"],comb(30,15))
        self.assertTrue(all(r["allowed_outlets"]=="product,reject" for r in a.routes))


class RecordsAndFiles(unittest.TestCase):
    def test_disallow_nonpositive_feasible_mass(self):
        with self.assertRaises(ValueError):
            assess_outlets([piece(0)],[],Config(),scale_offset=scale(["0"],(-1,0)))

    def test_correction_and_residual_must_be_finite_and_ordered(self):
        for b,r in (((0,-1),0),((0,1),-1),(("NaN",1),0),((0,1),"Infinity"),((1,),0)):
            with self.subTest(b=b,r=r),self.assertRaises(ValueError):
                scale(["a"],b,r)

    def test_ids_and_check_sources_are_validated(self):
        for ids in ([],["a","a"],[" "],"abc"):
            with self.subTest(ids=ids),self.assertRaises(ValueError):
                scale(ids)
        with self.assertRaises(ValueError):
            scale(["a"],checks=[ScaleCheck("ref",1,(1,1))]*2)
        with self.assertRaises(ValueError):
            scale(["a"],indications_kg={"other":1})

    def test_wrong_run_and_unknown_object_are_invalid(self):
        for sc in (replace(scale(["0"]),run_id="another"),scale(["unregistered"])):
            with self.assertRaises(ValueError):
                assess_outlets([piece(0)],[],Config(),scale_offset=sc)
        with self.assertRaises(ValueError):
            assess_outlets([piece(0)],[],Config(),scale_offset=scale(["0"]),weighing=OutletWeighing("wrong","bin",(0,1)))

    def test_decimal_indication_survives_file_load(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);v=json.loads((EX/"scale_shared/scale_offset.json").read_text())
            v["indications_kg"]={"G4":"1.0000000000000000001"}
            (p/"scale_offset.json").write_text(json.dumps(v))
            self.assertEqual(dict(load_scale_offset(p).indications_kg)["G4"],F("1.0000000000000000001"))

    def test_partial_and_repeated_fields_are_errors(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);v=json.loads((EX/"scale_shared/scale_offset.json").read_text())
            for txt in (json.dumps(dict(v,checks=[{"check_id":"s"}])),json.dumps(v)[:-1]+',"scale_id":"B"}',
                        json.dumps(dict(v,indications_kg=[])),json.dumps(dict(v,correction="bias"))):
                (p/"scale_offset.json").write_text(txt)
                with self.assertRaises(ValueError):
                    load_scale_offset(p)

    def test_cli_accepts_only_scale_file_as_terminal_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);scene=p/"scene";shutil.copytree(EX/"scale_shared",scene)
            (scene/"outlet_weighing.json").unlink();(scene/"outlets.csv").unlink()
            # Use only the object IDs and indicated point masses.
            with (scene/"truth.csv").open() as f:rows=list(csv.DictReader(f))
            with (scene/"truth.csv").open("w",newline="") as f:
                fields=("object_id","label","zero_s","y_m","run_id","mass_kg")
                w=csv.DictWriter(f,fields,extrasaction="ignore");w.writeheader();w.writerows(rows)
            for op in ("outlets","replay"):
                self.assertEqual(cli(op,scene,p/op),0)
                out=p/op if op=="outlets" else p/op/"outlets"
                s=json.loads((out/"mass_balance/summary.json").read_text())
                self.assertEqual(s["feasible_assignments"],128)
                self.assertEqual(s["feasible_correction_ranges_kg"],[["-1/50","1/50"]])

    def test_bad_scale_input_leaves_no_partial_replay(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);scene=p/"scene";shutil.copytree(EX/"scale_shared",scene)
            (scene/"scale_offset.json").write_text('{"source":"bad"}')
            for op in ("outlets","replay"):
                with self.assertRaises(SystemExit):
                    cli(op,scene,p/op)
                self.assertFalse((p/op).exists())

    def test_clock_alignment_preserves_raw_readings_checks_and_endpoints(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);scene=p/"scene";shutil.copytree(EX/"scale_checked",scene)
            fields={"frames.csv":["capture_s","ready_s"],"truth.csv":["zero_s"],"outlets.csv":["t_s"]}
            spec=dict(run_id="SYNTHETIC-OUTLET-01",reference_clock="host",devices={},
                      channels={f:{k:"host" for k in ks} for f,ks in fields.items()})
            (scene/"clock_map.json").write_text(json.dumps(spec))
            (scene/"clock_pulses.csv").write_text("run_id,device,pulse_id,role,local_s,reference_s,uncertainty_s\n")
            self.assertEqual(cli("align-clocks",scene,p/"aligned"),0)
            self.assertEqual((p/"aligned/scale_offset.json").read_bytes(),(scene/"scale_offset.json").read_bytes())
            self.assertEqual(cli("outlets",p/"aligned",p/"out"),0)
            for f in (EX/"scale_checked_expected/outlets/mass_balance").iterdir():
                self.assertEqual(f.read_bytes(),(p/"out/mass_balance"/f.name).read_bytes())

    def test_export_records_indicated_masses_and_check_compatible_masses(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"out"
            cli("outlets",EX/"scale_checked",p)
            with (p/"objects.csv").open() as f: rows={r["object_id"]:r for r in csv.DictReader(f)}
            self.assertEqual(rows["G4"]["scale_id"],"scale-A")
            self.assertEqual(rows["G4"]["indicated_mass_kg"],"1")
            self.assertEqual(rows["G1"]["scale_id"],"")
            with (p/"mass_balance/extrema.csv").open() as f:
                self.assertTrue(all(r["correction_kg"]=="-1/50" and len(json.loads(r["object_masses_kg"]))==7 for r in csv.DictReader(f)))


if __name__=="__main__":
    unittest.main()
