"""Replay two timing counterexamples and 40 paired streams after an injected delay."""
import argparse
from collections import Counter
from dataclasses import replace
from pathlib import Path

from ganguereplay import __version__
from ganguereplay.files import analyse, load_scene, new_output, write_csv, write_json
from ganguereplay.replay import POLICIES
from ganguereplay.synthetic import REGIMES, scene


def timing_limits():
    frames, truth, cfg = load_scene(Path(__file__).resolve().parent / "async_delivery")
    rows = []
    for observations in (2, 3):
        visible = [replace(f, boxes=()) if i >= observations else f for i, f in enumerate(frames)]
        for first_ready in (.02, .05, .050001, .09, .30, .74, .76, .760001, .80):
            changed = [replace(visible[0], ready=first_ready), *visible[1:]]
            for mode in ("buffer", "drop_stale"):
                s, ds, tr, _ = analyse(changed, truth, replace(cfg, frame_delivery=mode), "deadline")
                rows.append(dict(visible_frames=observations, first_ready_s=first_ready, delivery=mode,
                                 buffered=s["buffered_frames"], stale=s["stale_frames"],
                                 max_wait_s=s["max_added_wait_s"], track_status=tr[0]["status"],
                                 decision_s=ds[0].decision_s if ds else None,
                                 contact_s=ds[0].contact_s if ds else None,
                                 unique_targets=s["recovered_targets"]))
    return rows


def paired_streams(seeds):
    rows = []
    for regime in REGIMES:
        for seed in range(seeds):
            frames, truth, cfg = scene(seed, 80, regime)
            delayed = [replace(f, ready=f.ready+.30) if f.id % 5 == 0 else f for f in frames]
            for mode in ("strict", "buffer", "drop_stale"):
                inputs = frames if mode == "strict" else delayed
                for policy in POLICIES:
                    s, _, tracks, _ = analyse(inputs, truth, replace(cfg, frame_delivery=mode), policy)
                    reasons = Counter(r["status"] for r in tracks)
                    rows.append(dict(regime=regime, seed=seed, policy=policy, delivery=mode,
                                     injected_delay_s=0.0 if mode == "strict" else .30,
                                     frames=s["frames"], buffered=s["buffered_frames"], stale=s["stale_frames"],
                                     max_wait_s=s["max_added_wait_s"], reference_targets=s["reference_targets"],
                                     unique_targets=s["recovered_targets"], no_match=s["no_match"],
                                     non_target=s["non_target"], unconfirmed_tracks=reasons["unconfirmed"]))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seeds", type=int, default=20)
    args = parser.parse_args()
    if args.seeds < 1:
        parser.error("--seeds must be positive")
    with new_output(args.output) as out:
        for name, rows in (("timing_limits.csv", timing_limits()), ("paired_streams.csv", paired_streams(args.seeds))):
            write_csv(out / name, tuple(rows[0]), rows)
        write_json(out / "origin.json", dict(kind="synthetic", release=__version__, seeds=args.seeds,
                   objects_per_stream=80, nominal_fps=25, delayed_every_n_frames=5,
                   added_delay_s=.30, reference_motion="nominal", association_method="optimal"))
    print(args.output)


if __name__ == "__main__":
    main()
