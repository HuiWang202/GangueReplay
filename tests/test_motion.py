"""Regressions for packet visibility, stationary belts, bounded forecasts and independent scoring."""
import contextlib
import csv
import io
from dataclasses import replace
from pathlib import Path
import shutil
import tempfile
import unittest

from ganguereplay import Box, Config, DriveFeed, DriveSample, EncoderTrace, Frame, MotionAudit, MotionLimits
from ganguereplay.cli import main
from ganguereplay.files import analyse, load_drive, load_encoder, load_scene, read_csv, read_json, write_csv, write_json
from ganguereplay.model import Object
from ganguereplay.replay import replay

EX = Path(__file__).resolve().parents[1]/"examples"


def evaluate(name, mode="auto", reference=True):
    scene = EX/("drive_"+name)
    frames, truth, cfg = load_scene(scene)
    audit=MotionAudit()
    out=analyse(frames,truth,cfg,"deadline",encoder=load_encoder(scene,cfg) if reference else None,
                drive=load_drive(scene,mode),motion_audit=audit)
    return (*out,audit)


def feed(rows, limits=None):
    return DriveFeed([DriveSample(*r) for r in rows],limits)


class ReleasedMotion(unittest.TestCase):
    def test_negative_preroll_and_equal_receipt(self):
        c=feed([(-.1,-.05,1),(0,0,1.2),(.1,.1,1.4)]).cursor()
        c.advance(0)
        self.assertAlmostEqual(c.speed_pair()[0],2.0)
        self.assertEqual(c.next_arrival,.1)

    def test_future_receipt_unavailable_on_the_left_limit(self):
        c=feed([(0,0,0),(.05,.08,.1),(.10,.10,.2)]).cursor()
        c.advance(.079999999999)
        self.assertIsNone(c.previous)
        self.assertEqual(c.forecast(0,0)[1],"insufficient_samples")
        c.advance(.08)
        self.assertAlmostEqual(c.speed_pair()[0],2)
        self.assertIsNone(c.at_capture(.0801))

    def test_late_older_packet_updates_history_without_rewinding(self):
        c=feed([(0,0,0),(.1,.25,.1),(.2,.2,.3),(.3,.3,.4)],MotionLimits(.3,.25,.4)).cursor()
        c.advance(.21)
        first=c.at_capture(.1)
        self.assertAlmostEqual(first.value,.15)
        c.advance(.25)
        self.assertEqual(c.latest.sample_s,.2)
        self.assertAlmostEqual(c.at_capture(.1).value,.1)
        f,problem=c.forecast(.1,.8)
        self.assertIsNone(problem)
        self.assertAlmostEqual(f.speed,2)
        self.assertEqual(f.capture.last_available_s,.25)

    def test_same_time_batch_consumed_in_sample_order(self):
        c=feed([(.1,.3,1),(.0,.3,0),(.2,.3,3)],MotionLimits(.2,.2,.3)).cursor()
        c.advance(.30)
        self.assertEqual(c.latest.sample_s,.2)
        self.assertAlmostEqual(c.speed_pair()[0],20)

    def test_cap_on_sample_age_uses_acquisition_time(self):
        c=feed([(0,0,1),(.1,.29,1.1)],MotionLimits(.2,.15,.25)).cursor()
        c.advance(.29)
        self.assertEqual(c.forecast(0,1)[1],"stale_reading")

    def test_no_back_extrapolation_or_gap_bridge(self):
        c=feed([(0,0,0),(.3,.3,.3),(.4,.4,.5)],MotionLimits(.12,.1,.2)).cursor()
        c.advance(.3)
        self.assertIsNone(c.at_capture(-.02))
        self.assertIsNone(c.at_capture(.15))
        self.assertEqual(c.forecast(.0,.0)[1],"sample_gap")
        c.advance(.4)
        self.assertEqual(c.forecast(.15,.0)[1],"unsupported_capture")

    def test_past_extrapolation_has_its_own_limit(self):
        c=feed([(0,0,1),(.1,.1,1.25)],MotionLimits(.15,.04,.3)).cursor()
        c.advance(.2)
        self.assertTrue(c.at_capture(.14).method=="projected")
        self.assertIsNone(c.at_capture(.141))

    def test_evidence_clock_for_interpolated_and_projected_values(self):
        c=feed([(0,.12,2),(.1,.1,2.25)],MotionLimits(.2,.2,.3)).cursor()
        c.advance(.13)
        self.assertAlmostEqual(c.at_capture(.05).value,2.125)
        self.assertEqual(c.at_capture(.05).last_available_s,.12)
        self.assertEqual(c.at_capture(.13).last_available_s,.12)

    def test_nonfinite_duplicate_reverse_and_receipt_order_errors(self):
        for rows in ([(0,-.1,0)],[(0,0,1),(0,.1,1)],[(0,0,1),(.1,.1,.9)],
                     [(0,0,float("inf"))],[(True,0,0)]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):
                feed(rows)
        for a in ((0,.1,.2),(.1,-.1,.2),(.1,.1,-.2)):
            with self.subTest(a=a),self.assertRaises(ValueError):
                MotionLimits(*a)

    def test_input_order_permutation_and_independent_policy_cursors(self):
        rows=[(0,0,0),(.1,.15,.2),(.2,.2,.45)]
        a,b=feed(rows),feed(rows[::-1])
        self.assertEqual(a.arrivals,b.arrivals)
        x,y=a.cursor(),a.cursor();x.advance(.2);y.advance(.05)
        self.assertEqual(y.latest.sample_s,0)
        self.assertEqual(x.latest.sample_s,.2)
        with self.assertRaises(ValueError):x.advance(.1)

    def test_empty_stream_defers(self):
        c=DriveFeed([]).cursor();c.advance(10)
        self.assertIsNone(c.latest)
        self.assertEqual(c.forecast(0,0)[1],"insufficient_samples")


class FeedbackReplay(unittest.TestCase):
    def test_slowdown_recovers_at_independent_crossing(self):
        original,od,*_=evaluate("slowdown","nominal")
        active,d,_,_,audit=evaluate("slowdown")
        self.assertEqual((original["recovered_targets"],active["recovered_targets"]),(0,1))
        self.assertAlmostEqual(od[0].contact_s,.8)
        self.assertAlmostEqual(d[0].contact_s,1+1/15)
        row=audit.changes[-1]
        self.assertEqual(row["state"],"reserved")
        self.assertLessEqual(row["latest_evidence_available_s"],row["at_s"])
        self.assertLessEqual(row["forecast_from_sample_s"],.26)
        self.assertAlmostEqual(row["speed_m_s"],1.5)

    def test_stop_restart_defers_then_resumes(self):
        result,d,_,_,m=evaluate("restart")
        self.assertEqual(result["recovered_targets"],1)
        self.assertAlmostEqual(d[0].contact_s,1.3)
        self.assertIn("belt_stopped",[r["state"] for r in m.changes])

    def test_stop_after_commitment_preserves_unmatched_reservation(self):
        res,d,_,contacts,_=evaluate("committed_stop")
        self.assertEqual(res["recovered_targets"],0)
        self.assertAlmostEqual(d[0].decision_s,.63)
        self.assertAlmostEqual(d[0].contact_s,.8)
        self.assertEqual(contacts[0]["outcome"],"no_match")

    def test_stale_stream_is_not_filled_by_reference(self):
        actual,d,tracks,_,audit=evaluate("dropout")
        self.assertFalse(d)
        self.assertEqual(actual["reservations"],0)
        self.assertEqual(audit.changes[-1]["state"],"stale_reading")
        self.assertEqual(tracks[0]["status"],"stale_reading")
        control,dd,*_=evaluate("dropout","nominal")
        self.assertEqual(control["recovered_targets"],1)

    def test_feedback_without_reference_encoder_keeps_schedule_unscored(self):
        result,d,_,contacts,_=evaluate("slowdown",reference=False)
        self.assertTrue(d)
        self.assertEqual(result["evaluation_status"],"missing_reference_encoder")
        self.assertIsNone(result["recovered_targets"])
        self.assertEqual(contacts[0]["outcome"],"unassessed")

    def test_reference_data_and_labels_do_not_select_reservations(self):
        scene=EX/'drive_slowdown';f,t,c=load_scene(scene);drive=load_drive(scene)
        expected=evaluate("slowdown")[1]
        for truth,enc in ((None,None),([],None),([Object("x","coal",0,0)],EncoderTrace([(0,0),(2,.1)],3))):
            rep,d,*_=analyse(f,truth,c,"deadline",drive=drive,encoder=enc)
            self.assertEqual(d,expected)

    def test_contact_horizon_is_measured_from_latest_sample(self):
        scene=EX/'drive_slowdown';f,t,c=load_scene(scene);base=load_drive(scene)
        drive=DriveFeed(base.arrivals,MotionLimits(.12,.10,.065))
        audit=MotionAudit()
        dec,_,_=replay(f,c,drive=drive,motion_audit=audit)
        self.assertFalse(dec)
        self.assertIn("forecast_limit",[r["state"] for r in audit.changes])

    def test_stationary_belt_inside_pick_window_is_held(self):
        cfg=Config(min_hits=1)
        frame=Frame(0,0,0,(Box("a","gangue",.9,2.0,0,.03,.03),))
        audit=MotionAudit()
        d,_,_=replay([frame],cfg,drive=feed([(-.1,-.1,10),(0,0,10)]),motion_audit=audit)
        self.assertFalse(d)
        self.assertIn("belt_stopped",[r["state"] for r in audit.changes])

    def test_association_uses_measured_displacement_for_a_stopped_belt(self):
        b=Box("p","gangue",.9,.4,0,.02,.02)
        frames=[Frame(0,0,0,(b,)),Frame(1,.08,.08,(replace(b,id='q'),))]
        cfg=Config()
        drive=feed([(-.1,-.1,0),(0,0,0),(.08,.08,0)])
        _,nom,_=replay(frames,cfg);audit=MotionAudit()
        _,actual,_=replay(frames,cfg,drive=drive,motion_audit=audit)
        self.assertEqual([t["hits"] for t in nom],[1,1])
        self.assertEqual([t["hits"] for t in actual],[2])
        self.assertEqual(audit.tracking[-1]["previous_tracks_with_motion"],1)

    def test_unknown_displacement_does_not_silently_link(self):
        b=Box("p","gangue",.9,.4,0,.02,.02)
        frames=[Frame(0,0,0,(b,)),Frame(1,.04,.04,(replace(b,id='q',x=.5),))]
        audit=MotionAudit()
        _,tracks,_=replay(frames,Config(),drive=DriveFeed([]),motion_audit=audit)
        self.assertEqual(len(tracks),2)
        self.assertEqual(audit.tracking[-1]["previous_tracks_without_motion"],1)

    def test_late_prediction_can_reopen_before_measured_exit(self):
        frame=Frame(0,0,0,(Box("rock","gangue",.95,1.85,0,.02,.02),))
        cfg=Config(min_hits=1)
        samples=[(-.05,-.05,1.8),(0,0,2)] + [(k/100,k/100,2+.5*k/100) for k in range(1,51)]
        audit=MotionAudit()
        d,_,_=replay([frame],cfg,drive=feed(samples),motion_audit=audit)
        self.assertEqual(audit.changes[0]["state"],"predicted_too_late")
        self.assertEqual(len(d),1)
        self.assertAlmostEqual(d[0].contact_s,.30)

    def test_window_and_forecast_horizon_boundaries_are_inclusive(self):
        frame=Frame(0,0,0,(Box("p","gangue",.9,1.8,0,.02,.02),))
        cfg=Config(min_hits=1,reserve_lead_s=.2)
        signal=[(-.1,-.1,0),(0,0,.25)]
        expected,_,_=replay([frame],cfg,drive=feed(signal,MotionLimits(.1,0,.08)))
        self.assertEqual(len(expected),1)
        self.assertAlmostEqual(expected[0].contact_s,.08)
        rejected,_,_=replay([frame],cfg,drive=feed(signal,MotionLimits(.1,0,.079)))
        self.assertFalse(rejected)

    def test_moving_belt_shift_of_meter_origin_cancels(self):
        sc=EX/'drive_restart';f,t,c=load_scene(sc);original=load_drive(sc)
        changed=DriveFeed([replace(p,distance_m=p.distance_m+71) for p in original.arrivals],original.limits)
        a,_,_=replay(f,c,drive=original);b,_,_=replay(f,c,drive=changed)
        self.assertAlmostEqual(a[0].decision_s,b[0].decision_s)
        self.assertAlmostEqual(a[0].contact_s,b[0].contact_s)

    def test_multiple_candidates_still_respect_single_arm_and_policy(self):
        f,truth,cfg=load_scene(EX/'conflict')
        drive=feed([(k/20,k/20,k/20*2.5) for k in range(-2,25)],MotionLimits(.1,.15,1))
        by_policy={}
        for p in ("deadline","confidence","travel"):
            decisions,_,_=replay(f,cfg,p,drive=drive)
            self.assertTrue(all(a.release_s<=b.decision_s for a,b in zip(decisions,decisions[1:])))
            by_policy[p]=len(decisions)
        self.assertEqual(by_policy,{"deadline":2,"confidence":1,"travel":2})


class FeedbackFiles(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.tmp=Path(self.temp.name)
        self.scene=self.tmp/'scene';shutil.copytree(EX/'drive_slowdown',self.scene)

    def cli(self,*args):
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            return main(list(map(str,args)))

    def test_feedback_auto_nominal_and_explicit_paths(self):
        for mode in ("auto","feedback","nominal"):
            out=self.tmp/mode
            self.cli("replay",self.scene,out,"--motion",mode)
            summary=read_json(out/"summary.json")[1]
            self.assertEqual(summary["recovered_targets"],int(mode!="nominal"))
            self.assertEqual((out/"deadline/motion_events.csv").exists(),mode!="nominal")
        self.assertEqual((self.tmp/"auto/summary.json").read_bytes(),(self.tmp/"feedback/summary.json").read_bytes())

    def test_orphan_settings_and_required_drive_leave_no_partial_result(self):
        (self.scene/"drive_encoder.csv").unlink()
        for mode in ("auto","feedback"):
            dst=self.tmp/mode
            with self.assertRaises(SystemExit) as e: self.cli("replay",self.scene,dst,"--motion",mode)
            self.assertEqual(e.exception.code,2);self.assertFalse(dst.exists())
        self.cli("replay",self.scene,self.tmp/"nominal","--motion","nominal")

    def test_invalid_reversal_is_atomic(self):
        with (self.scene/"drive_encoder.csv").open('a') as f:f.write('3,3,0\n')
        with self.assertRaises(SystemExit):self.cli("replay",self.scene,self.tmp/"partial")
        self.assertFalse((self.tmp/"partial").exists())

    def test_clocked_capture_and_receipt_round_trip(self):
        fields=("sample_s","available_s","distance_m")
        rows=read_csv(self.scene/"drive_encoder.csv",fields)
        for r in rows:r["sample_s"]=f"{float(r['sample_s']) + .12:.6f}"
        write_csv(self.scene/"drive_encoder.csv",fields,rows)
        maps={"frames.csv":{"capture_s":"line","ready_s":"line"},
              "truth.csv":{"zero_s":"line"},"encoder.csv":{"t_s":"line"},
              "drive_encoder.csv":{"sample_s":"wheel","available_s":"line"}}
        write_json(self.scene/"clock_map.json",dict(run_id="belt",reference_clock="line",channels=maps,
                   devices={"wheel":{"max_rate_error_ppm":0,"max_anchor_gap_s":5}}))
        with (self.scene/"clock_pulses.csv").open('w',newline='') as dst:
            csv.writer(dst).writerows([["run_id","device","pulse_id","role","local_s","reference_s","uncertainty_s"],
                ["belt","wheel","a","anchor","-.88","-1","0"],["belt","wheel","b","anchor","3.12","3","0"]])
        self.cli("align-clocks",self.scene,self.tmp/"aligned")
        self.cli("replay",self.scene,self.tmp/"direct")
        self.cli("replay",self.tmp/"aligned",self.tmp/"materialized")
        self.assertTrue((self.tmp/"aligned/motion.json").exists())
        for fn in ("summary.json","deadline/decisions.csv","deadline/motion_events.csv"):
            self.assertEqual((self.tmp/"direct"/fn).read_bytes(),(self.tmp/"materialized"/fn).read_bytes())
        self.assertEqual(read_json(self.tmp/"direct/summary.json")[1]["recovered_targets"],1)
