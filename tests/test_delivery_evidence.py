import csv
import io
import json
import random
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from itertools import groupby
from pathlib import Path

from ganguereplay import Box, Config, EncoderTrace, Frame, Object, replay
from ganguereplay.cli import main
from ganguereplay.delivery import prepare_delivery
from ganguereplay.files import analyse, load_scene, save_replay, save_scene
from ganguereplay.replay import POLICIES
from ganguereplay.synthetic import scene

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def csv_rows(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def call(*args):
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        return main([str(arg) for arg in args])


def run_in(root, name, frames, truth, cfg, **kwargs):
    out = root / name
    out.mkdir()
    save_replay(out, frames, truth, cfg, **kwargs)
    return out


def box(tag="d", x=0, score=.9, label="gangue", y=0):
    return Box(tag, label, score, x, y, .1, .1)


class DeliveryTests(unittest.TestCase):
    def test_raw_log_override_modes_and_timing_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for mode, count in (("buffer", 0), ("drop_stale", 1)):
                out = base/mode
                call("replay", EXAMPLES/"async_delivery", out, "--frame-delivery", mode)
                reports = json.loads((out/"summary.json").read_text())
                self.assertEqual([s["recovered_targets"] for s in reports], [count]*3)
                timing = csv_rows(out/"frame_timing.csv")
                self.assertEqual([float(r["raw_ready_s"]) for r in timing], [.80,.05,.09])
                if mode == "buffer":
                    self.assertEqual([float(r["tracker_ready_s"]) for r in timing], [.80]*3)
                    self.assertEqual(reports[0]["buffered_frames"],2)
                    self.assertAlmostEqual(reports[0]["max_added_wait_s"],.75)
                else:
                    self.assertEqual([r["tracker_ready_s"] for r in timing], ["","0.05","0.09"])
                    self.assertEqual(reports[0]["stale_frames"],1)
            with self.assertRaises(SystemExit):
                call("replay", EXAMPLES/"async_delivery", base/"strict", "--frame-delivery", "strict")
            self.assertFalse((base/"strict").exists())

    def test_two_confirmations_needed_after_drop(self):
        fs, truth, cfg = load_scene(EXAMPLES/"async_delivery")
        fs[0] = replace(fs[0], ready=.30)
        fs[2] = replace(fs[2], boxes=())
        for mode, expected in (("buffer",1),("drop_stale",0)):
            s, _, audit, _ = analyse(fs, truth, replace(cfg, frame_delivery=mode), "deadline")
            self.assertEqual(s["recovered_targets"],expected)
            self.assertEqual(audit[0]["status"], "reserved" if expected else "unconfirmed")

    def test_boundary_of_last_feasible_result(self):
        fs, truth, cfg = load_scene(EXAMPLES/"async_delivery")
        for t,n in ((.76,1),(.760001,0)):
            changed = [replace(fs[0],ready=t), *fs[1:]]
            s, ds, _, _ = analyse(changed, truth, cfg, "deadline")
            self.assertEqual(s["reservations"],n)
            if n:
                self.assertAlmostEqual(ds[0].decision_s,.76)
                self.assertAlmostEqual(ds[0].contact_s,.84)

    def test_buffer_against_completion_event_queue(self):
        rng = random.Random(53)
        for _ in range(150):
            count = rng.randint(2,20)
            fs = [Frame(i*3, i/100, (i+rng.randrange(12))/100, ()) for i in range(count)]
            completed, expected = set(), []
            idx = 0
            for t, group in groupby(sorted(fs,key=lambda f:f.ready), key=lambda f:f.ready):
                completed.update(f.id for f in group)
                while idx < count and fs[idx].id in completed:
                    expected.append((fs[idx].id,t))
                    idx += 1
            d = prepare_delivery(fs,"buffer")
            self.assertEqual([(f.id,f.ready) for f in d.frames],expected)
            self.assertTrue(all(x.tracker_ready_s >= x.raw_ready_s for x in d.timings))

    def test_future_result_changes_preserve_past_reservations(self):
        rng = random.Random(73)
        fs, _, cfg = scene(11,20,"burst")
        fs = [replace(f,ready=f.ready+rng.choice([0,.12,.5])) for f in fs]
        for cutoff in (.6,1.0,2.1,3.3):
            # Change both availability and content of every result still unavailable at cutoff.
            altered = [replace(f,ready=f.ready+.87,boxes=()) if f.ready>cutoff else f for f in fs]
            for mode in ("buffer","drop_stale"):
                for policy in POLICIES:
                    setting = replace(cfg,frame_delivery=mode)
                    prefix = lambda seq: [d for d in replay(seq,setting,policy)[0] if d.decision_s<=cutoff]
                    self.assertEqual(prefix(fs),prefix(altered))

    def test_equal_completions_are_batched_in_capture_order(self):
        fs = [Frame(8,0,.1,[box(score=.4)]), Frame(5,.04,.1,[box("new",y=.2,score=.99)])]
        for mode in ("strict","buffer","drop_stale"):
            cfg = Config(frame_delivery=mode,min_hits=1,reserve_lead_s=1)
            self.assertEqual([f.id for f in prepare_delivery(fs,mode).frames],[8,5])
            self.assertEqual(replay(fs,cfg,"confidence")[0][0].score,.99)

    def test_invalid_capture_axis_and_unknown_mode(self):
        with self.assertRaises(ValueError):
            Config(frame_delivery="guess")
        for mode in ("strict","buffer","drop_stale"):
            for fs in ([Frame(1,0,0,()),Frame(1,.1,.2,())], [Frame(2,.1,.1,()),Frame(1,0,.2,())]):
                with self.assertRaises(ValueError):
                    prepare_delivery(fs,mode)

    def test_empty_log_and_single_pass_python_inputs(self):
        fs, truth, cfg = load_scene(EXAMPLES/"conflict")
        a = analyse(fs,truth,cfg,"deadline")
        self.assertEqual(a,analyse(iter(fs),iter(truth),cfg,"deadline"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = run_in(root,"once",iter(fs),iter(truth),cfg)
            self.assertEqual([r["reference_targets"] for r in json.loads((out/"summary.json").read_text())],[2]*3)
            none = run_in(root,"empty",[],[],replace(cfg,frame_delivery="buffer"))
            self.assertEqual(csv_rows(none/"frame_timing.csv"),[])
            self.assertEqual(json.loads((none/"summary.json").read_text())[0]["max_added_wait_s"],0)


class ObservationEvidenceTests(unittest.TestCase):
    def test_stale_and_buffered_observations_follow_the_same_named_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for mode in ("buffer","drop_stale"):
                out=base/mode
                call("replay",EXAMPLES/"async_delivery",out,"--frame-delivery",mode)
                rows=csv_rows(out/"deadline/observation_evidence.csv")
                obj=csv_rows(out/"deadline/objects.csv")[0]
                self.assertEqual(obj["object_id"],"G")
                self.assertEqual(obj["linked_observations"],"3")
                if mode=="buffer":
                    self.assertEqual({r["track_status"] for r in rows},{"too_late_even_if_idle"})
                    self.assertEqual(obj["status"],"missed")
                else:
                    self.assertEqual([r["observation_status"] for r in rows],["stale_frame","tracked","tracked"])
                    self.assertEqual(rows[0]["track_id"],"")
                    self.assertEqual(rows[-1]["unique_contact_object_id"],"G")
                    self.assertEqual(obj["tracked_linked_observations"],"2")

    def test_score_suppression_pass_class_and_partial_annotations(self):
        fs=[Frame(0,0,.01,[box("winner"),box("low",score=.1),box("dup",score=.7),
                             box("wrong-class",y=.15,label="coal")])]
        truth=[Object("g","gangue",0,0),Object("b","gangue",0,.15),Object("unknown","gangue",1,0)]
        links=[(0,"dup","g"),(0,"low","g"),(0,"wrong-class","b"),(0,"winner","g")]
        with tempfile.TemporaryDirectory() as tmp:
            out=run_in(Path(tmp),"run",fs,truth,Config(min_hits=1),observation_links=links)
            obs={r["det_id"]:r for r in csv_rows(out/"deadline/observation_evidence.csv")}
            self.assertEqual(obs["low"]["observation_status"],"below_score_floor")
            self.assertEqual(obs["dup"]["observation_status"],"suppressed_nms")
            self.assertEqual(obs["wrong-class"]["track_status"],"pass_class")
            obj={r["object_id"]:r for r in csv_rows(out/"deadline/objects.csv")}
            self.assertEqual(obj["g"]["tracked_linked_observations"],"1")
            self.assertEqual(obj["unknown"]["linked_observations"],"0")
            self.assertEqual(obj["unknown"]["linked_track_ids"],"[]")

    def test_late_annotation_cannot_be_availability_evidence(self):
        fs=[Frame(0,0,.01,[box()]), Frame(1,.04,.40,[box(x=.1)])]
        with tempfile.TemporaryDirectory() as tmp:
            out=run_in(Path(tmp),"run",fs,[Object("g","gangue",0,0)],Config(min_hits=1,reserve_lead_s=1),
                       observation_links=[(0,"d","g"),(1,"d","g")])
            rows=csv_rows(out/"deadline/observation_evidence.csv")
            self.assertEqual([r["available_at_decision"] for r in rows],["True","False"])
            self.assertEqual([r["track_id"] for r in rows],["1","1"])

    def test_annotation_swap_has_no_effect_on_schedule_or_geometric_score(self):
        fs,truth,cfg=load_scene(EXAMPLES/"conflict")
        with tempfile.TemporaryDirectory() as tmp:
            t=Path(tmp)
            a=run_in(t,"a",fs,truth,cfg,observation_links=[(0,"0","A"),(0,"1","B")])
            b=run_in(t,"b",fs,list(reversed(truth)),cfg,observation_links=[(0,"0","B"),(0,"1","A")])
            raw=run_in(t,"raw",fs,truth,cfg)
            for policy in POLICIES:
                for report in ("decisions.csv","tracks.csv","contacts.csv"):
                    expected=(raw/policy/report).read_bytes()
                    self.assertEqual((a/policy/report).read_bytes(),expected)
                    self.assertEqual((b/policy/report).read_bytes(),expected)
            self.assertEqual((a/"summary.json").read_bytes(),(b/"summary.json").read_bytes())
            self.assertFalse((raw/"deadline/observation_evidence.csv").exists())
            rows={r["object_id"]:r for r in csv_rows(a/"confidence/observation_evidence.csv")}
            self.assertEqual(rows["A"]["track_status"],"unserved_after_feasible_observation")
            self.assertEqual(rows["B"]["unique_contact_object_id"],"B")

    def test_ambiguous_and_unassessed_do_not_gain_an_identity(self):
        fs=[Frame(0,0,0,[box()])]
        truth=[Object("A","gangue",0,0),Object("B","coal",0,.01)]
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            for name,encoder,status in (("nom",None,"ambiguous"),("short",EncoderTrace([(0,0),(.1,.25)]),"unassessed")):
                out=run_in(base,name,fs,truth,Config(min_hits=1),encoder=encoder,observation_links=[(0,"d","A")])
                obs=csv_rows(out/"deadline/observation_evidence.csv")[0]
                self.assertEqual(obs["contact_outcome"],status)
                self.assertEqual(obs["unique_contact_object_id"],"")
                self.assertEqual(json.loads(obs["contact_candidate_ids"]),["A","B"] if encoder is None else [])

    def test_malformed_links_reject_atomically_at_cli(self):
        fs,truth,cfg=load_scene(EXAMPLES/"async_delivery")
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            inp=base/"input"
            save_scene(inp,fs,truth,cfg)
            for rows in ("0,bad,G\n","0,d,bad\n","0,d,G\n0,d,G\n","4,d,G\n"):
                (inp/"observation_links.csv").write_text("frame,det_id,object_id\n"+rows)
                with self.assertRaises(SystemExit):
                    call("replay",inp,base/"out")
                self.assertFalse((base/"out").exists())
            (inp/"truth.csv").unlink()
            (inp/"observation_links.csv").write_text("frame,det_id,object_id\n")
            with self.assertRaises(SystemExit):
                call("replay",inp,base/"out")
            self.assertFalse((base/"out").exists())
