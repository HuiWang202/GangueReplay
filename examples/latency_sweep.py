"""Add a specified delay to the delivery clock and replay the same detections."""
import argparse
import csv
from dataclasses import replace
from pathlib import Path
import sys
from ganguereplay.files import analyse, load_encoder, load_scene
from ganguereplay.replay import POLICIES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("delay_ms", type=int, nargs="+", help="one or more additional delays in milliseconds")
    args = parser.parse_args()
    if min(args.delay_ms) < 0:
        parser.error("added delays must be nonnegative")
    frames, truth, cfg = load_scene(args.scene)
    encoder = load_encoder(args.scene, cfg)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("added_delay_ms", "policy", "reservations", "recovered_targets", "reference_targets"))
    for delay in args.delay_ms:
        shifted = [replace(f, ready=f.ready + delay / 1000) for f in frames]
        for policy in POLICIES:
            stats, _, _, _ = analyse(shifted, truth, cfg, policy, encoder=encoder)
            writer.writerow((delay, policy, stats["reservations"], stats.get("recovered_targets"),
                             stats.get("reference_targets")))


if __name__ == "__main__":
    main()
