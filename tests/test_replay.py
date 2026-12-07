import csv
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from ganguereplay import Box, Config, Frame, Object, evaluate, replay
from ganguereplay.adapters import from_coco, summarize_telemetry
from ganguereplay.files import analyse, load_scene, save_scene
from ganguereplay.perception import filter_boxes
from ganguereplay.synthetic import scene

def box(tag="1", x=0.0, y=0.0, label="gangue", score=0.9):
    return Box(tag, label, score, x, y, 0.10, 0.10)


class ReplayTests(unittest.TestCase):
    def test_two_object_fixture(self):
        root = Path(__file__).resolve().parents[1] / "examples" / "conflict"
        frames, truth, cfg = load_scene(root)
        for policy, expected in (("confidence", ["B"]), ("deadline", ["A","B"]), ("travel", ["A","B"])):
            picks, _, _ = replay(frames,cfg,policy)
            contacts, stats = evaluate(picks, truth, cfg)
            self.assertEqual([c["object_id"] for c in contacts], expected)
            self.assertEqual(stats["recovered_targets"], len(expected))

    def test_nominal_passage(self):
        c = Config(min_hits=1)
        picks, _, _ = replay([Frame(0, 0, 0.02, [box()])], c)
        self.assertEqual(len(picks), 1)
        self.assertAlmostEqual(picks[0].contact_s, 0.8)
        self.assertAlmostEqual(picks[0].deadline_s, 0.84)

    def test_same_arrival_order_and_clock(self):
        with self.assertRaises(ValueError):
            Frame(0, 0.2, 0.1, [])
        with self.assertRaises(ValueError):
            replay([Frame(0, 0, 0.2, []), Frame(1, 0.1, 0.1, [])], Config())

    def test_late_and_outside_are_distinct(self):
        c = Config(min_hits=1)
        _, audit, _ = replay([Frame(0, 0, 0.9, [box(), box("2", y=0.4)])], c)
        self.assertEqual({r["status"] for r in audit}, {"too_late_even_if_idle", "outside_reach"})

    def test_no_future_frame_at_commit(self):
        c = Config(min_hits=1)
        frames = [Frame(0, 0, 0.01, [box()]), Frame(1, 0.3, 0.79, [box("9", y=0.01)])]
        self.assertEqual(replay(frames[:1], c)[0][0], replay(frames, c)[0][0])

    def test_equal_ready_times_are_batched(self):
        c = Config(min_hits=1, reserve_lead_s=1.0)
        fs = [Frame(0, 0, 0.1, [box(score=0.45)]),
              Frame(1, 0.04, 0.1, [box("b", y=0.2, score=0.99)])]
        self.assertEqual(replay(fs, c, "confidence")[0][0].score, 0.99)

    def test_classwise_filtering(self):
        kept = filter_boxes([box(), box("j", x=0.002, score=0.6), box("k", label="coal")], Config())
        self.assertEqual({b.id for b in kept}, {"1", "k"})

    def test_observation_confirmation(self):
        c = Config()
        fs = [Frame(0, 0, 0.01, [box()]), Frame(1, 0.04, 0.05, [box("b", x=0.1)])]
        picks,audit,_ = replay(fs, c)
        self.assertEqual(len(audit), 1)
        self.assertEqual(len(picks), 1)
        self.assertEqual(picks[0].hits, 2)
        self.assertGreaterEqual(picks[0].decision_s, 0.05)

    def test_resource_and_zero_weight_ablation(self):
        fs, truth, cfg = scene(23, 30, "burst")
        picks,_,_ = replay(fs, cfg, "confidence")
        self.assertEqual(picks, replay(fs, replace(cfg, distance_weight=0), "travel")[0])
        self.assertTrue(all(b.decision_s >= a.release_s-1e-10 for a,b in zip(picks,picks[1:])))
        self.assertTrue(all(d.slack_s >= 0 and d.contact_s <= d.deadline_s+1e-10 for d in picks))
        self.assertEqual(evaluate(picks, truth,cfg)[1]["reference_targets"], sum(t.label in cfg.target_labels for t in truth))

    def test_duplicate_or_non_target_contact(self):
        c=Config(min_hits=1)
        d=replay([Frame(0,0,0,[box()])],c)[0][0]
        truth=[Object("a","gangue",0,0)]
        _,stats=evaluate([d,d],truth,c)
        self.assertEqual((stats["recovered_targets"],stats["repeat"]),(1,1))
        _,stats=evaluate([d],[Object("a","coal",0,0)],c)
        self.assertEqual(stats["non_target"],1)
        self.assertIsNone(stats["recovery_fraction"])

    def test_no_truth_no_performance_numbers(self):
        f,_,c=scene(1,4)
        summary,*_=analyse(f,None,c,"confidence")
        self.assertFalse(summary["scored"])
        self.assertNotIn("recovery_fraction",summary)

    def test_round_trip(self):
        inputs=scene(0,8)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"scene"
            save_scene(path,*inputs)
            self.assertEqual(load_scene(path),inputs)

    def test_import_perspective_and_invalid_plane(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); inp=p/"boxes.json"; cal=p/"cal.json"; out=p/"det.csv"
            inp.write_text(json.dumps([dict(image_id=2,category_id=1,bbox=[10,20,30,40],score=0.75)]))
            cal.write_text(json.dumps(dict(pixel_to_belt=[[.01,0,0],[0,.01,-.25],[0,0,1]],labels={"1":"coal"})))
            from_coco(inp,cal,out)
            with out.open() as f:
                row=next(csv.DictReader(f))
            self.assertAlmostEqual(float(row["x_m"]),.25)
            self.assertAlmostEqual(float(row["y_m"]),.15)
            cal.write_text(json.dumps(dict(pixel_to_belt=[[1,0,0],[0,1,0],[1,0,-20]],labels={"1":"coal"})))
            with self.assertRaises(ValueError):
                from_coco(inp,cal,p/"fail.csv")

    def test_metered_spans_and_missing_power(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); inp=p/"e.csv"
            inp.write_text("cycle_id,t_s,current_a,active_power_w\nA,0,10,100\nA,.05,20,200\nA,.10,10,100\nB,.1,-13,\nB,.2,4,50\n")
            a,b=summarize_telemetry(inp,p/"m.csv")
            self.assertAlmostEqual(a["net_energy_j"],15)
            self.assertEqual((a["peak_abs_a"],b["peak_to_peak_a"]),(20,17))
            self.assertIsNone(b["net_energy_j"])
            inp.write_text("cycle_id,t_s,current_a\nB,.1,8\nB,.1,7\n")
            with self.assertRaises(ValueError):
                summarize_telemetry(inp,p/"dup.csv")


if __name__ == "__main__":
    unittest.main()
