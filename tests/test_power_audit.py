"""Regression checks for sampled-span and full controller-cycle electrical evidence."""
import contextlib
import csv
import io
import json
import random
import tempfile
import unittest
from math import isclose
from pathlib import Path

from ganguereplay import CycleWindow, PowerSample, audit_power
from ganguereplay.adapters import summarize_telemetry
from ganguereplay.cli import main


EX = Path(__file__).resolve().parents[1] / "examples" / "power_cycles"


def samples(data):
    return [PowerSample("M1", *item) for item in data]


def cycle(a, b, cid="A"):
    return CycleWindow("M1", cid, a, b)


def rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


class PowerTests(unittest.TestCase):
    def assert_energy(self, report, pos, neg):
        for k, ref in (("import_j", pos), ("return_j", neg), ("net_j", pos-neg)):
            self.assertAlmostEqual(report[k], ref)

    def test_zero_crossing_between_samples(self):
        # An asymmetric reversal spends 3/4 of an interval at positive watts.
        for data in (((0, 3), (1, -1)), ((0, -1), (1, 3))):
            audit = audit_power(samples(data), [cycle(0, 1)], max_gap_s=1)
            self.assert_energy(audit.summary["declared_cycles"], 1.125, .125)

    def test_signed_returns_survive_zero_net(self):
        audit = audit_power(samples([(0,100),(.2,0),(.4,-100)]), [cycle(0,.4)])
        self.assert_energy(audit.windows[0], 10, 10)

    def test_cycle_between_samples_with_no_interior_sample(self):
        audit = audit_power(samples([(0,0),(.2,20)]), [cycle(.05,.15)])
        self.assert_energy(audit.summary["declared_cycles"], 1, 0)
        self.assert_energy(audit.summary["outside_cycles"], 1, 0)
        self.assert_energy(audit.summary["full_span"], 2, 0)

    def test_touching_cycles_and_empty_outside(self):
        result = audit_power(samples([(0,-20),(.2,0),(.4,20)]),
                             [cycle(.2,.4,"B"),cycle(0,.2)])
        self.assertEqual([r["cycle_id"] for r in result.windows], ["A","B"])
        self.assert_energy(result.summary["declared_cycles"], 2, 2)
        outside = result.summary["outside_cycles"]
        self.assertEqual((outside["status"],outside["coverage_fraction"]),("empty",None))
        self.assert_energy(outside, 0, 0)

    def test_overlapping_or_duplicate_cycle_records_rejected(self):
        for bad in ([cycle(0,.3),cycle(.2,.4,"B")],[cycle(0,.1),cycle(.1,.2)]):
            with self.assertRaises(ValueError):
                audit_power(samples([(0,0),(.1,1)]),bad)

    def test_required_ids_times_and_finite_power(self):
        for constructor, args in ((PowerSample,("",0,1)), (PowerSample,("R",0,"inf")),
                                  (PowerSample,("R",True,25)), (CycleWindow,("R"," ",0,1)),
                                  (CycleWindow,("R","A",0,0)), (CycleWindow,("R","A",2,1))):
            with self.subTest(args=args), self.assertRaises(ValueError):
                constructor(*args)
        with self.assertRaises(ValueError):
            audit_power([],[])

    def test_run_ids_must_match_even_with_no_shared_times(self):
        with self.assertRaises(ValueError):
            audit_power(samples([(0,10)]),[CycleWindow("other","A",10,11)])
        with self.assertRaises(ValueError):
            audit_power([PowerSample("a",0,8),PowerSample("b",.1,8)],[])

    def test_recorded_sample_order_and_limit_checked(self):
        for data in ([(.1,1),(.1,2)],[(.2,1),(.1,2)]):
            with self.assertRaises(ValueError):
                audit_power(samples(data),[])
        for limit in (0,-1,"nan"):
            with self.assertRaises(ValueError):
                audit_power(samples([(0,1)]),[],max_gap_s=limit)

    def test_short_clipped_piece_of_long_gap_remains_unknown(self):
        result = audit_power(samples([(0,100),(1,100)]), [cycle(.10,.11)])
        self.assertEqual(result.summary["declared_cycles"]["covered_s"],0)
        self.assertIsNone(result.summary["declared_cycles"]["net_j"])
        gap, = [r for r in result.gaps if r["kind"] == "cycle"]
        self.assertEqual((gap["start_s"],gap["end_s"],gap["left_sample_s"],gap["right_sample_s"]),
                         (.10,.11,0,1))

    def test_missing_watts_invalidate_both_neighbouring_segments(self):
        result = audit_power(samples([(0,100),(.1,None),(.2,100),(.3,100)]), [cycle(0,.3)])
        self.assertEqual([g["reason"] for g in result.gaps],["missing_power","missing_power"])
        row=result.windows[0]
        self.assertAlmostEqual(row["covered_s"],.1)
        self.assertTrue(all(row[k] is None for k in ("import_j","return_j","net_j")))

    def test_empty_or_single_point_meter_cannot_fill_cycle(self):
        for data, reasons in (([],["no_samples"]), ([(1,50)],["before_meter","after_meter"])):
            r=audit_power(samples(data),[cycle(0,2)])
            self.assertEqual([g["reason"] for g in r.gaps],reasons)
            self.assertEqual(r.summary["full_span"]["coverage_fraction"],0)
            self.assertIsNone(r.summary["full_span"]["net_j"])

    def test_cycle_outside_meter_retains_clock_boundaries(self):
        r=audit_power(samples([(.1,10),(.2,10)]),[cycle(0,.3)])
        self.assertEqual([(g["start_s"],g["end_s"]) for g in r.gaps],[(0,.1),(.2,.3)])
        self.assertAlmostEqual(r.windows[0]["coverage_fraction"],1/3)

    def test_gap_boundaries_do_not_contaminate_neighbouring_cycles(self):
        data=samples([(0,100),(.1,100),(.5,100),(.6,100)])
        r=audit_power(data,[cycle(0,.1),cycle(.5,.6,"B")])
        self.assert_energy(r.summary["declared_cycles"],20,0)
        self.assertIsNone(r.summary["outside_cycles"]["import_j"])
        self.assertIsNone(r.summary["full_span"]["import_j"])

    def test_gap_exactly_at_limit_and_constant_zero_power(self):
        r=audit_power(samples([(.1,0),(.3,0)]),[cycle(.1,.3)],max_gap_s=.2)
        self.assertEqual(r.windows[0]["status"],"complete")
        self.assert_energy(r.windows[0],0,0)

    def test_no_declared_cycle_and_one_time_observation(self):
        r=audit_power(samples([(0,20),(.1,20)]),[])
        self.assertEqual(r.summary["declared_cycles"]["status"],"empty")
        self.assert_energy(r.summary["outside_cycles"],2,0)
        one=audit_power(samples([(2,15)]),[])
        self.assertEqual(one.summary["full_span"]["status"],"empty")
        self.assertEqual(one.windows,[])

    def test_time_translation_and_power_sign_reversal(self):
        data=[(0,100),(.15,-40),(.25,-100),(.40,30)]
        a=audit_power(samples(data),[cycle(.05,.30)])
        b=audit_power(samples([(t-10,-p) for t,p in data]),[cycle(-9.95,-9.70)])
        for key in ("full_span","outside_cycles","declared_cycles"):
            self.assert_energy(b.summary[key],a.summary[key]["return_j"],a.summary[key]["import_j"])

    def test_random_boundaries_conserve_both_energy_directions(self):
        rng=random.Random(2143)
        for _ in range(100):
            data=samples([(i*.1,rng.uniform(-300,400)) for i in range(20)])
            times=sorted(rng.sample(range(1,190),10))
            cycles=[cycle(a/100,b/100,str(i)) for i,(a,b) in enumerate(zip(times[::2],times[1::2]))]
            s=audit_power(iter(data),iter(cycles)).summary
            for key in ("import_j","return_j","net_j","duration_s","covered_s"):
                self.assertTrue(isclose(s["full_span"][key],s["declared_cycles"][key]+s["outside_cycles"][key],
                                        abs_tol=1e-10,rel_tol=1e-12))

    def test_legacy_result_records_sample_scope_and_direction(self):
        with tempfile.TemporaryDirectory() as temp:
            a,b=summarize_telemetry(EX/"tagged.csv",Path(temp)/"old.csv")
            self.assertEqual(a["energy_scope"],"sample_span")
            self.assertAlmostEqual(a["import_j"],10)
            self.assertAlmostEqual(a["return_j"],10)
            self.assertAlmostEqual(a["net_energy_j"],0)
            self.assertAlmostEqual(b["net_energy_j"],10)

    def test_cli_withholds_only_affected_window_and_preserves_completed_output(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp)/"report"
            args=["power-audit",str(EX/"meter_gap.csv"),str(EX/"cycles.csv"),str(out)]
            self.assertEqual(main(args),0)
            ledger={r["cycle_id"]:r for r in rows(out/"windows.csv") if r["kind"]=="cycle"}
            self.assertEqual(ledger["A"]["import_j"],"")
            self.assertAlmostEqual(float(ledger["A"]["coverage_fraction"]),.25)
            self.assertAlmostEqual(float(ledger["B"]["net_j"]),20)
            summary=(out/"summary.json").read_bytes()
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(args)
            self.assertEqual((out/"summary.json").read_bytes(),summary)

    def test_invalid_cli_does_not_publish_partial_report(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stderr(io.StringIO()):
            p=Path(temp)
            wrong=p/"cycles.csv"
            wrong.write_text("run_id,cycle_id,start_s,end_s\nwrong,A,.2,.6\n")
            with self.assertRaises(SystemExit):
                main(["power-audit",str(EX/"meter.csv"),str(wrong),str(p/"report")])
            self.assertFalse((p/"report").exists())
