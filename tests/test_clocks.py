"""Regression checks for the pulse map and normal command-line ingestion paths."""
import contextlib
import csv
from fractions import Fraction as F
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from ganguereplay import ClockMap, SyncPulse
from ganguereplay.cli import main
from ganguereplay.clockio import open_clock
from ganguereplay.files import load_encoder, load_scene, read_csv, write_csv
from ganguereplay.model import Config

EX = Path(__file__).resolve().parents[1] / "examples"


def pulse(local, ref, width=0, role="anchor", ident=None):
    return SyncPulse(str(local) if ident is None else ident, local, ref, width, role)


def model(pulses, ppm=0, gap=5):
    return ClockMap(pulses, max_rate_error_ppm=ppm, max_anchor_gap_s=gap)


class ClockMath(unittest.TestCase):
    def test_exact_offset_and_nonunit_affine_rate(self):
        m=model([pulse(1,0),pulse(3,"2.0002")],ppm=100)
        b=m.at(2)
        self.assertEqual((b.earliest,b.midpoint,b.latest),(F("1.0001"),)*3)

    def test_interior_can_be_uncertain_with_exact_endpoints(self):
        m=model([pulse(0,0),pulse(1,1)],ppm=1000)
        b=m.at(".5")
        self.assertEqual((b.earliest,b.latest),(F(".4995"),F(".5005")))

    def test_later_anchor_tightens_earlier_uncertain_reading(self):
        m=model([pulse(0,0,1),pulse(1,1,1),pulse(2,"2.2")])
        self.assertEqual(m.at(0).earliest,F(".2"))
        self.assertEqual(m.at(1).latest,F("1.2"))

    def test_timestamp_decimal_precision_at_large_epoch(self):
        m=model([pulse("10000000000.000000000","0"),pulse("10000000000.000000004",".000000004")])
        self.assertEqual(m.at("10000000000.000000001").midpoint,F(1,10**9))

    def test_reject_extrapolation_and_interior_of_large_gap(self):
        m=model([pulse(0,0),pulse(1,1),pulse(4,4)],gap=1)
        for x in (-1,"1.1",5):
            with self.subTest(x=x),self.assertRaises(ValueError):m.at(x)
        self.assertEqual(m.at(".5").midpoint,F(".5"))
        self.assertEqual(m.at(4).earliest,4)

    def test_check_is_held_out_and_anchors_are_unchanged(self):
        anchors=[pulse(0,0,".1"),pulse(1,1,".1")]
        m=model([anchors[0],pulse(".5",".55",0,"check"),anchors[1]])
        self.assertEqual(m.at(".50"),model(anchors).at(".50"))
        self.assertEqual(m.at(".50").latest,F(".6"))

    def test_individual_and_jointly_impossible_checks_rejected(self):
        for points,fragment in [([pulse(".5",".8",0,"check")],"outside"),
                   ([pulse(".25",".30",0,"check"),pulse(".75",".70",0,"check")],"jointly inconsistent")]:
            with self.subTest(fragment=fragment),self.assertRaisesRegex(ValueError,fragment):
                model([pulse(0,0,".1"),*points,pulse(1,1,".1")])

    def test_unbracketed_or_gap_check_rejected(self):
        for ps in ([pulse(-1,-1,0,"check"),pulse(0,0),pulse(1,1)],
                   [pulse(0,0),pulse(1,1,0,"check"),pulse(3,3)]):
            with self.assertRaises(ValueError):model(ps,gap=1)

    def test_reset_duplicate_id_and_infeasible_anchor_rejected(self):
        for ps in ([pulse(1,1),pulse(0,0)],[pulse(0,0),pulse(0,0,ident="other")],
                   [pulse(0,0,ident="z"),pulse(1,1,ident="z")],[pulse(0,0),pulse(1,2)],[pulse(0,0)]):
            with self.assertRaises(ValueError):model(ps)

    def test_numerical_contract(self):
        for ppm,gap in [(-1,1),(1000000,1),(True,1),(0,0),(0,"nan")]:
            with self.assertRaises(ValueError):model([pulse(0,0),pulse(1,1)],ppm,gap)
        for args in [(" ",0,0,0,"anchor"),("A",0,0,-1,"anchor"),("A",0,"inf",0,"check"),
                     ("A",0,0,0,"test")]:
            with self.assertRaises(ValueError):SyncPulse(*args)
        with self.assertRaises(ValueError):model([pulse(0,0),pulse(1,1)]).at(".3").select("random")

    def test_scenario_trajectories_respect_rate_between_all_queries(self):
        ps=[pulse(0,0,".01"),pulse(1,"1.01",".015"),pulse(2,2,".008")]
        m=model(ps,ppm=20000)
        grid=[F(i,20) for i in range(41)]
        for name in ("earliest","midpoint","latest"):
            ys=[m.at(t).select(name) for t in grid]
            for a,b in zip(ys,ys[1:]):self.assertTrue(m.slow/20<=b-a<=m.fast/20)


class ClockInputs(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def call(self,*args):
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            return main([str(a) for a in args])

    def copied(self,name):
        dest=self.root/name
        shutil.copytree(EX/name,dest)
        return dest

    def test_plain_python_scene_and_replay_share_the_mapped_ready_time(self):
        frames,_,_=load_scene(EX/"clock_offset")
        self.assertEqual([f.ready for f in frames],[.30,.32])
        out=self.root/"r"
        self.call("replay",EX/"clock_offset",out)
        expected=EX/"conflict_expected"
        for f in expected.rglob("*"):
            if f.is_file():self.assertEqual(f.read_bytes(),(out/f.relative_to(expected)).read_bytes())
        stamps=read_csv(out/"clock_audit/timestamps.csv",["raw_s","selected_s"])
        self.assertEqual([(r["raw_s"],r["selected_s"]) for r in stamps if r["column"]=="ready_s"],
                         [(".38","0.3"),(".40","0.32")])

    def test_phase_uncertainty_changes_one_deadline_reservation(self):
        for mode,expected in [("earliest",2),("midpoint",2),("latest",1)]:
            out=self.root/mode
            self.call("replay",EX/"clock_deadline",out,"--clock-scenario",mode)
            report=json.loads((out/"summary.json").read_text())
            self.assertEqual(next(r["recovered_targets"] for r in report if r["policy"]=="deadline"),expected)
            timing=read_csv(out/"clock_audit/timestamps.csv",["record_id","column"])
            second=next(r for r in timing if r["record_id"]=="1" and r["column"]=="ready_s")
            self.assertEqual(list(map(float,[second[k] for k in ("earliest_s","midpoint_s","latest_s")])),
                             [.35,.36,.37])

    def test_export_round_trip_keeps_non_time_fields_and_does_not_apply_twice(self):
        src=self.copied("clock_offset")
        with (src/"frames.csv").open(newline="") as f: rows=list(csv.DictReader(f))
        for r in rows:r["comment"]="shift A, bin 2"
        write_csv(src/"frames.csv",tuple(rows[0]),rows)
        normalized=self.root/"aligned"
        self.call("align-clocks",src,normalized)
        self.assertFalse((normalized/"clock_map.json").exists())
        self.assertEqual((normalized/"detections.csv").read_bytes(),(src/"detections.csv").read_bytes())
        self.assertEqual(read_csv(normalized/"frames.csv",["comment"])[1]["comment"],"shift A, bin 2")
        self.assertEqual(load_scene(normalized),load_scene(src))
        self.assertTrue((normalized/"clock_audit/clock_pulses.csv").is_file())
        with self.assertRaises(SystemExit):self.call("align-clocks",normalized,self.root/"twice")

    def test_power_logs_share_clock_and_match_control(self):
        src=EX/"clock_power";out=self.root/"power"
        self.call("power-audit",src/"meter.csv",src/"cycles.csv",out)
        for f in ("summary.json","windows.csv","coverage_gaps.csv"):
            self.assertEqual((out/f).read_bytes(),(EX/"power_cycles_expected"/f).read_bytes())
        self.assertEqual(json.loads((out/"clock_audit/summary.json").read_text())["mapped_timestamps"],16)

    def test_meter_and_controller_from_different_folders_fail(self):
        out=self.root/"bad"
        with self.assertRaises(SystemExit):
            self.call("power-audit",EX/"power_cycles/meter.csv",EX/"clock_power/cycles.csv",out)
        self.assertFalse(out.exists())

    def test_power_input_with_wrong_run_is_rejected(self):
        src=self.copied("clock_power");f=src/"meter.csv"
        f.write_text(f.read_text().replace("M1,","XX,",1))
        with self.assertRaises(SystemExit):self.call("power-audit",f,src/"cycles.csv",self.root/"bad")
        self.assertFalse((self.root/"bad").exists())

    def test_incomplete_clock_file_pair_fails_cleanly(self):
        for missing in ("clock_map.json","clock_pulses.csv"):
            src=self.root/missing.split(".")[0]
            shutil.copytree(EX/"clock_offset",src);(src/missing).unlink()
            with self.assertRaises(SystemExit):self.call("replay",src,self.root/"bad")
            self.assertFalse((self.root/"bad").exists())

    def test_explicit_scenario_on_undeclared_legacy_input_is_reported(self):
        with self.assertRaises(SystemExit):
            self.call("replay",EX/"conflict",self.root/"bad","--clock-scenario","latest")
        self.assertFalse((self.root/"bad").exists())

    def test_unknown_device_or_clock_column_fails(self):
        src=self.copied("clock_offset");f=src/"clock_map.json";base=json.loads(f.read_text())
        for key,value in (("ready_s","other"),("missing","line")):
            c=json.loads(json.dumps(base));c["channels"]["frames.csv"][key]=value;f.write_text(json.dumps(c))
            with self.assertRaises(ValueError):open_clock(src)

    def test_power_and_replay_use_only_the_requested_time_tables(self):
        src=self.copied("clock_offset")
        cfg=json.loads((src/"clock_map.json").read_text())
        cfg["channels"]["meter.csv"]={"t_s":"line"}
        (src/"clock_map.json").write_text(json.dumps(cfg))
        (src/"meter.csv").write_text("run_id,t_s,active_power_w\npick-01,0,1\n")
        out=self.root/"joint";self.call("replay",src,out)
        seen={r["file"] for r in read_csv(out/"clock_audit/timestamps.csv",["file"])}
        self.assertEqual(seen,{"frames.csv","truth.csv"})

    def test_encoder_and_terminal_readers_use_their_declared_clocks(self):
        src=self.copied("clock_offset")
        c=json.loads((src/"clock_map.json").read_text())
        c["channels"].update({"encoder.csv":{"t_s":"detector"},"outlets.csv":{"t_s":"detector"}})
        c["channels"]["truth.csv"]["zero_s"]="detector"
        (src/"clock_map.json").write_text(json.dumps(c))
        (src/"encoder.csv").write_text("t_s,distance_m\n.08,0\n.28,0.4\n")
        (src/"outlets.csv").write_text("run_id,event_id,object_id,t_s,outlet\npick-01,e,A,.58,reject\n")
        (src/"truth.csv").write_text("run_id,object_id,label,zero_s,y_m\npick-01,A,gangue,.18,0\n")
        encoder=load_encoder(src,Config())
        self.assertEqual(encoder.times,(0.0,.2))
        out=self.root/"terminal";self.call("outlets",src,out)
        self.assertEqual(float(read_csv(out/"events.csv",["t_s"])[0]["t_s"]),.5)
        self.assertEqual(load_scene(src)[1][0].zero_s,.1)

    def test_export_refuses_noncausal_frame_scenario(self):
        src=self.copied("clock_offset")
        (src/"frames.csv").write_text("frame,capture_s,ready_s\n0,.35,.38\n")
        with self.assertRaises(SystemExit):self.call("align-clocks",src,self.root/"bad")
        self.assertFalse((self.root/"bad").exists())

    def test_uncovered_input_reports_row_and_preserves_previous_output(self):
        src=self.copied("clock_offset");(src/"frames.csv").write_text("frame,capture_s,ready_s\n0,0,40\n")
        with self.assertRaisesRegex(ValueError,"data row 1, ready_s, detector"):load_scene(src)
        out=self.root/"old";out.mkdir();(out/"keep").write_text("stable")
        with self.assertRaises(SystemExit):self.call("replay",src,out)
        self.assertEqual((out/"keep").read_text(),"stable")

    def test_repeated_table_access_writes_one_evidence_row_per_timestamp(self):
        src=EX/"clock_deadline";clock=open_clock(src)
        for _ in range(2):load_scene(src,clock=clock)
        self.assertEqual(len(clock.timestamps),6)
        self.assertEqual(len({(r["file"],r["data_row"],r["column"]) for r in clock.timestamps}),6)
