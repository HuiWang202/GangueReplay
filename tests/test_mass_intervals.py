"""Measurement interval regressions at the public Python and file interfaces."""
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
from ganguereplay.files import load_reference, load_outlet_events, load_outlet_weighing, load_scene, save_scene

EX = Path(__file__).resolve().parents[1] / "examples"
SHARE = "product_target_mass_share"


def examine(name="mass_boundary", config=None, budget=100000):
    folder = EX / name
    return assess_outlets(load_reference(folder), load_outlet_events(folder), config or Config(),
                          weighing=load_outlet_weighing(folder), balance_budget=budget)


def obj(oid="a", label="gangue", low="0.9", high="1.1", **kwargs):
    return Object(oid, label, 0, 0, run_id="s", mass_low_kg=low, mass_high_kg=high, **kwargs)


def execute(*args):
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        return main(list(map(str, args)))


class IntervalInference(unittest.TestCase):
    def test_ten_gram_radius_identifies_both_missing_routes(self):
        a = examine("mass_precision").balance
        self.assertEqual(a.summary["feasible_assignments"], 1)
        self.assertEqual(a.summary["attainable_mass_ranges"][SHARE], [["100/167", "100/167"]])
        self.assertEqual({r["object_id"]: r["allowed_outlets"] for r in a.routes if r["basis"] == "net_mass_and_events"},
                         {"C3": "product", "G4": "reject"})

    def test_tolerance_boundary_includes_two_discrete_shares(self):
        s = examine().balance.summary
        self.assertEqual(s["feasible_assignments"], 2)
        self.assertEqual(s["attainable_mass_ranges"][SHARE], [["100/167", "100/167"], ["117/167", "117/167"]])
        self.assertFalse(any(Fraction(a) <= Fraction(65, 100) <= Fraction(b) for a, b in s["attainable_mass_ranges"][SHARE]))

    def test_route_can_be_unique_but_composition_continuous(self):
        s = examine("mass_composition").balance.summary
        self.assertEqual(s["feasible_assignments"], 1)
        self.assertEqual(s["attainable_mass_ranges"][SHARE], [["295/501", "305/501"]])
        self.assertLess(Fraction(295, 501), Fraction(3, 5))
        self.assertLess(Fraction(3, 5), Fraction(305, 501))

    def test_interior_masses_can_be_forced(self):
        a = examine("mass_interior").balance
        self.assertEqual(a.summary["feasible_assignments"], 1)
        for w in a.witnesses:
            self.assertEqual((w["object_masses_kg"]["G4"], w["object_masses_kg"]["C3"]), ("101/100", "103/100"))
            self.assertEqual((w["reject_kg"], w["product_kg"]), ("801/100", "1003/100"))

    def test_every_exported_assignment_and_mass_sum(self):
        pieces = {o.id:o for o in load_reference(EX / "mass_boundary")}
        for row in examine().balance.witnesses:
            masses = {k:Fraction(m) for k,m in row["object_masses_kg"].items()}
            self.assertEqual(set(masses), set(pieces))
            for oid, mass in masses.items():
                lo, hi = pieces[oid].mass_interval_kg
                self.assertLessEqual(lo, mass)
                self.assertLessEqual(mass, hi)
            reject = sum(masses[k] for k in row["rejected_ids"])
            self.assertEqual(reject, Fraction(row["reject_kg"]))
            self.assertEqual(sum(masses.values()) - reject, Fraction(row["product_kg"]))

    def test_only_product_bin_ticket(self):
        o = [obj(), obj("b", "coal", "3", "4")]
        result = assess_outlets(o, [], Config(), weighing=OutletWeighing("s","scale",product_kg=(1,1))).balance
        self.assertEqual(result.summary["attainable_mass_ranges"][SHARE], [["1","1"]])
        self.assertEqual(result.summary["feasible_assignments"], 1)

    def test_both_bins_must_fit_same_route(self):
        o = [obj()]
        t = OutletWeighing("s", "pair", (".5",".6"), (".5",".6"))
        s = assess_outlets(o, [], Config(), weighing=t).balance.summary
        self.assertEqual(s["status"], "infeasible")
        self.assertIsNone(s["attainable_mass_ranges"])

    def test_all_identified_outlets_need_zero_transitions(self):
        e = [OutletEvent("s","read","a",1,"product")]
        t = OutletWeighing("s","scale",product_kg=(1,1))
        a = assess_outlets([obj()], e, Config(), weighing=t, balance_budget=0).balance
        self.assertEqual((a.summary["feasible_assignments"],a.summary["transitions"]), (1,0))
        self.assertEqual(a.summary["attainable_mass_ranges"]["reject_target_mass_share"], [])
        self.assertTrue(a.summary["bounds"]["reject_target_mass_share"]["undefined_possible"])

    def test_empty_bin_is_distinct_from_zero_share(self):
        a = assess_outlets([obj()], [], Config(), weighing=OutletWeighing("s","scale",reject_kg=(0,2))).balance.summary
        self.assertEqual(a["feasible_assignments"], 2)
        self.assertTrue(a["bounds"][SHARE]["undefined_possible"])
        self.assertEqual(a["attainable_mass_ranges"][SHARE], [["1","1"]])

    def test_missing_piece_does_not_generate_a_partial_certificate(self):
        o = [obj(), Object("b","coal",0,0,run_id="s")]
        a = assess_outlets(o, [], Config()).balance
        self.assertEqual(a.summary["missing_weight_ids"], ["b"])
        self.assertEqual(a.summary["status"], "incomplete_masses")
        self.assertIsNone(a.summary["bounds"])
        self.assertFalse(a.routes or a.witnesses)

    def test_budget_exhaustion_does_not_leak_joint_estimates(self):
        a = examine(budget=0).balance
        self.assertEqual(a.summary["status"], "budget_exhausted")
        self.assertTrue(a.summary["event_only_bounds"])
        for key in ("feasible_assignments", "bounds", "attainable_mass_ranges"):
            self.assertIsNone(a.summary[key])
        self.assertFalse(a.routes or a.witnesses)

    def test_budget_equal_to_last_transition(self):
        n = examine().balance.summary["transitions"]
        self.assertEqual(examine(budget=n).balance.summary["status"], "feasible")
        self.assertEqual(examine(budget=n-1).balance.summary["status"], "budget_exhausted")

    def test_reversed_records_and_retransmissions_keep_assignments(self):
        f = EX / "mass_boundary"
        a = assess_outlets(reversed(load_reference(f)), reversed(load_outlet_events(f)*2),
                           Config(), weighing=load_outlet_weighing(f)).balance
        self.assertEqual(a, examine().balance)

    def test_target_class_reversal_complements_product_share(self):
        r = examine(config=replace(Config(),target_labels=("coal",))).balance.summary
        self.assertEqual(r["attainable_mass_ranges"][SHARE], [["50/167","50/167"], ["67/167","67/167"]])

    def test_no_ticket_yields_outer_bounds_but_does_not_report_a_continuous_union(self):
        a = assess_outlets([obj(),obj("b","coal")], [], Config(), balance_budget=0).balance.summary
        self.assertEqual(a["feasible_assignments"], 4)
        self.assertIsNone(a["attainable_mass_ranges"])
        self.assertEqual(a["bounds"][SHARE], dict(lower="0",upper="1",undefined_possible=True))

    def test_large_no_ticket_cohort_counts_binary_routes(self):
        o = [obj(str(i)) for i in range(2048)]
        a = assess_outlets(o, [], Config(), balance_budget=0).balance
        self.assertEqual(a.summary["feasible_assignments"], str(2**2048))
        self.assertEqual(a.summary["transitions"], 0)

    def test_event_only_class_fraction_honours_bands(self):
        o = [obj("a",low="1",high="2"), obj("b",low="2",high="3")]
        ev = [OutletEvent("s",i,i,1,r) for i,r in (("a","reject"),("b","product"))]
        m = assess_outlets(o,ev,Config()).summary["target"]["mass"]
        self.assertEqual(m["reject_fraction_exact"], dict(lower="1/4",upper="1/2"))
        self.assertIsNone(m["reject_fraction"]["point"])

    def test_point_intervals_match_original_scalar_solver(self):
        f = EX / "outlet_equal"
        cohort, ev, t = load_reference(f), load_outlet_events(f), load_outlet_weighing(f)
        scalar = assess_outlets(cohort,ev,Config(),weighing=t).balance
        new = [replace(o, mass_low_kg=o.mass_kg, mass_high_kg=o.mass_kg) for o in cohort]
        band = assess_outlets(new,ev,Config(),weighing=t).balance
        for key in ("status","feasible_assignments","bounds","event_only_bounds"):
            self.assertEqual(scalar.summary[key],band.summary[key])
        self.assertEqual(scalar.routes,band.routes)
        self.assertNotIn("attainable_mass_ranges",scalar.summary)

    def test_components_that_touch_are_merged_exactly(self):
        o = [obj("fixed",low=1,high=1), obj("coal","coal",1,2), obj("unknown",low=1,high=1)]
        e = [OutletEvent("s",i,i,1,"product") for i in ("fixed","coal")]
        t = OutletWeighing("s","broad ticket",product_kg=(1,5))
        a = assess_outlets(o,e,Config(),weighing=t).balance.summary
        self.assertEqual(a["attainable_mass_ranges"][SHARE], [["1/3","2/3"]])
        self.assertEqual(a["feasible_assignments"], 2)

    def test_infeasible_scaled_batch_with_all_routes_unobserved(self):
        items = [obj("a",low=1,high=2), obj("b","coal",3,4)]
        a = assess_outlets(items, [], Config(), weighing=OutletWeighing("s","scale",(7,8))).balance
        self.assertEqual(a.summary["feasible_assignments"], 0)
        self.assertEqual(a.summary["transitions"], 0)
        self.assertFalse(a.routes or a.witnesses)

    def test_crossed_run_is_rejected(self):
        with self.assertRaises(ValueError):
            assess_outlets([obj()],[],Config(),weighing=OutletWeighing("another","scale",reject_kg=(0,2)))


class MeasurementInput(unittest.TestCase):
    def test_bad_or_missing_endpoints(self):
        for lo,hi in ((None,"1"),("1",None),(0,1),(-1,1),(2,1),("NaN",1),(1,"Infinity")):
            with self.subTest(lo=lo,hi=hi), self.assertRaises(ValueError):
                obj(low=lo,high=hi)

    def test_nominal_must_be_inside_interval(self):
        with self.assertRaises(ValueError):
            obj(mass_kg="1.1000000000000000000001")

    def test_source_requires_interval_and_nonblank_text(self):
        for lo,hi,source in ((None,None,"scale"),("1","2"," "),("1","2",True)):
            with self.subTest(source=source), self.assertRaises(ValueError):
                obj(low=lo,high=hi,mass_source=source)

    def test_decimal_text_survives_copy_and_scene_roundtrip(self):
        exact = "1.000000000000000000001"
        original = obj(low=exact,high=exact,mass_kg=exact,mass_source="bench")
        copied = replace(original,zero_s=2)
        self.assertEqual(copied.exact_mass_kg, Fraction(exact))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"copy"
            frames, _, cfg = load_scene(EX / "mass_boundary")
            save_scene(root,frames,[copied],cfg)
            restored, = load_reference(root)
            self.assertEqual(restored.exact_mass_kg,Fraction(exact))
            self.assertEqual(restored.mass_interval_kg,(Fraction(exact),Fraction(exact)))
            self.assertEqual(restored.mass_source,"bench")

    def test_bound_only_truth_survives_save(self):
        with tempfile.TemporaryDirectory() as d:
            frames, _, cfg = load_scene(EX / "mass_boundary")
            save_scene(Path(d)/"copy",frames,[obj()],cfg)
            row, = load_reference(Path(d)/"copy")
            self.assertIsNone(row.mass_kg)
            self.assertEqual(row.mass_interval_kg,(Fraction(9,10),Fraction(11,10)))

    def test_unpaired_header_and_truncated_row_are_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for header,row in (("mass_low_kg","1"),("mass_low_kg,mass_high_kg","1")):
                (root/"truth.csv").write_text("object_id,label,zero_s,y_m,run_id,"+header+"\na,coal,0,0,s,"+row+"\n")
                with self.assertRaises(ValueError):
                    load_reference(root)

    def test_cli_supports_interval_only_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); scene=root/"scene";shutil.copytree(EX/"mass_boundary",scene)
            (scene/"outlet_weighing.json").unlink();(scene/"outlets.csv").unlink()
            for operation in ("replay","outlets"):
                out=root/operation
                self.assertEqual(execute(operation,scene,out),0)
                evidence=(out/"outlets" if operation=="replay" else out)
                s=json.loads((evidence/"mass_balance/summary.json").read_text())
                self.assertEqual(s["feasible_assignments"],2**7)
                self.assertIsNone(s["attainable_mass_ranges"])

    def test_invalid_cli_input_leaves_no_partial_output(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); scene=root/"scene"; shutil.copytree(EX/"mass_boundary",scene)
            p=scene/"truth.csv";p.write_text(p.read_text().replace("0.980,1.020","1.200,1.020"))
            with self.assertRaises(SystemExit) as failure:
                execute("outlets",scene,root/"result")
            self.assertEqual(failure.exception.code, 2)
            self.assertFalse((root/"result").exists())

    def test_aligned_export_preserves_bands_sources_and_outlet_audit(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); scene=root/"scene"; shutil.copytree(EX/"mass_interior",scene)
            channels={"frames.csv":["capture_s","ready_s"],"truth.csv":["zero_s"],"outlets.csv":["t_s"]}
            m=dict(run_id="SYNTHETIC-OUTLET-01",reference_clock="host",devices={},
                   channels={name:{col:"host" for col in cols} for name,cols in channels.items()})
            (scene/"clock_map.json").write_text(json.dumps(m))
            (scene/"clock_pulses.csv").write_text("run_id,device,pulse_id,role,local_s,reference_s,uncertainty_s\n")
            self.assertEqual(execute("align-clocks",scene,root/"aligned"),0)
            self.assertEqual(load_reference(scene),load_reference(root/"aligned"))
            self.assertEqual(execute("outlets",root/"aligned",root/"result"),0)
            actual=root/"result/mass_balance"
            expected=EX/"mass_interior_expected/outlets/mass_balance"
            for f in expected.iterdir():
                self.assertEqual((actual/f.name).read_bytes(),f.read_bytes())

    def test_csv_certificates_include_every_piece(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"case"
            self.assertEqual(execute("outlets",EX/"mass_interior",out),0)
            with (out/"mass_balance/extrema.csv").open() as f:
                rows=list(csv.DictReader(f))
            for row in rows:
                self.assertEqual(len(json.loads(row["object_masses_kg"])),7)
            self.assertEqual(len(rows),12)


if __name__ == "__main__":
    unittest.main()
