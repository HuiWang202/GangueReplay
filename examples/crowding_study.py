"""Paired, labelled two-frame association experiment; uses no mine imagery."""
import argparse
import random
from dataclasses import replace
from pathlib import Path
from ganguereplay import Box, Config, Frame
from ganguereplay.perception import Tracker
from ganguereplay.files import new_output, write_csv, write_json

SPACING = (0.025, 0.050, 0.080)
PATTERNS = ("continuous", "turnover")


def observations(seed, spacing, pattern):
    rng = random.Random(seed)
    # Keep scene geometry separate from both detector IDs and tracker IDs.
    centres = {i: (rng.uniform(.14,.18), (i-2.5)*spacing) for i in range(6)}
    active = list(centres)
    leaving = rng.randrange(6)
    # For turnover a different object enters near the vacated position.
    x, y = centres[leaving]
    centres[6] = (x + rng.uniform(-.02,.02), y + rng.uniform(-.02,.02))
    def capture(index, ids):
        ids = list(ids)
        rng.shuffle(ids)
        stamp = .04 * index
        boxes, refs = [], {}
        for j, identity in enumerate(ids):
            x,y = centres[identity]
            tag = f"det{j}"
            boxes.append(Box(tag, "gangue", .9, x + 2.5*stamp + rng.gauss(0,.010),
                             y + rng.gauss(0,.020), .08,.06))
            refs[tag] = identity
        return Frame(index, stamp, stamp+.015, boxes), refs
    first = capture(0, active)
    later = [6 if i == leaving and pattern == "turnover" else i for i in active]
    return first, capture(1, later)


def score_pair(first, second, cfg):
    tracker=Tracker()
    old = {tr.id: first[1][tr.box.id] for tr in tracker.update(first[0],cfg)}
    old_objects=set(old.values())
    result = dict(persistent=0, correct=0, wrong=0, unlinked=0,
                  arrivals=0, false_continuations=0)
    for tr in tracker.update(second[0],cfg):
        expected=second[1][tr.box.id]
        previous=old.get(tr.id)
        if expected in old_objects:
            result["persistent"] += 1
            result["correct" if previous == expected else ("unlinked" if previous is None else "wrong")] += 1
        else:
            result["arrivals"] += 1
            result["false_continuations"] += previous is not None
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    p.add_argument("--seeds",type=int,default=100)
    args=p.parse_args()
    if args.seeds<1: p.error("--seeds must be positive")
    # Exact duplicates alone would be suppressed, isolating association after detection.
    base=Config(nms_iou=1.0)
    rows=[]
    for spacing in SPACING:
        for pattern in PATTERNS:
            for seed in range(args.seeds):
                frames=observations(seed,spacing,pattern)
                for method in ("greedy","optimal"):
                    counts=score_pair(*frames,replace(base,association_method=method))
                    rows.append(dict(spacing_m=spacing,pattern=pattern,seed=seed,
                                     association_method=method,**counts))
    with new_output(args.output) as output:
        write_csv(output/"pairs.csv",list(rows[0]),rows)
        write_json(output/"origin.json",dict(kind="synthetic",seeds=args.seeds,spacing_m=SPACING,
                   patterns=PATTERNS,objects_per_frame=6,x_noise_sd_m=.010,y_noise_sd_m=.020,
                   nms_iou=base.nms_iou,gate_m=base.association_m))
    print(args.output)


if __name__=="__main__":
    main()
