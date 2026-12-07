"""Capture or re-analyse bracketed readings of two clocks on the same host."""
import argparse
from fractions import Fraction
from pathlib import Path
import platform
from statistics import median
import time

from ganguereplay import ClockMap, SyncPulse
from ganguereplay.files import new_output, read_csv, write_csv, write_json

FIELDS = ("pair", "role", "device_ns", "reference_before_ns", "reference_after_ns")
NS = 1_000_000_000


def capture(output, count=81, interval_s=0.05, anchor_stride=10):
    if count < 3 or anchor_stride < 2 or interval_s <= 0:
        raise ValueError("use at least three pairs, positive sampling interval and anchor stride >= 2")
    if not hasattr(time, "CLOCK_MONOTONIC_RAW") or not hasattr(time, "clock_gettime_ns"):
        raise ValueError("capture needs a raw monotonic clock; verify can replay the supplied CSV")
    rows = []
    with new_output(output) as out:
        for i in range(count):
            before = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
            device = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
            after = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
            if i == 0:
                device_origin, reference_origin = device, before
            role = "anchor" if i % anchor_stride == 0 or i == count-1 else "check"
            rows.append(dict(pair=i, role=role, device_ns=device-device_origin,
                             reference_before_ns=before-reference_origin, reference_after_ns=after-reference_origin))
            if i + 1 < count:
                time.sleep(interval_s)
        write_csv(out/"readings_ns.csv", FIELDS, rows)
        write_json(out/"origin.json", dict(kind="measured_same_host_clock_reads", os=platform.system(),
                   python=platform.python_version(), local_clock="CLOCK_MONOTONIC_RAW",
                   reference_clock="CLOCK_MONOTONIC", count=count, anchor_stride=anchor_stride,
                   requested_interval_s=interval_s, units="nanoseconds relative to the first read of each clock",
                   acquisition_order=["reference_before","device","reference_after"]))


def verify(path, output, rate_ppm=500, max_gap_s=2):
    pulses = []
    for row in read_csv(path, FIELDS):
        before = Fraction(int(row["reference_before_ns"]), NS)
        after = Fraction(int(row["reference_after_ns"]), NS)
        if after < before:
            raise ValueError("reference bracket is reversed")
        pulses.append(SyncPulse(row["pair"], Fraction(int(row["device_ns"]), NS),
                                (after+before)/2, (after-before)/2, row["role"]))
    model = ClockMap(pulses, max_rate_error_ppm=rate_ppm, max_anchor_gap_s=max_gap_s)
    rows = []
    for p in pulses:
        if p.role != "check":
            continue
        band = model.at(p.local_s)
        residual = band.midpoint - p.reference_s
        rows.append(dict(pair=p.pulse_id, bracket_width_us=float(2*p.uncertainty_s*1_000_000),
                         band_width_us=float((band.latest-band.earliest)*1_000_000),
                         midpoint_minus_bracket_center_us=float(residual*1_000_000),
                         midpoint_inside_bracket=abs(residual)<=p.uncertainty_s,
                         band_intersects_bracket=(band.earliest<=p.reference_s+p.uncertainty_s and
                                                  band.latest>=p.reference_s-p.uncertainty_s)))
    if not rows:
        raise ValueError("this comparison requires at least one held-out observation")
    summary = dict(kind="reanalysis_of_measured_pairs", pairs=len(pulses), anchors=len(model.anchors),
            checks=len(rows), elapsed_device_s=float(pulses[-1].local_s-pulses[0].local_s),
            max_rate_error_ppm=float(model.ppm), max_anchor_gap_s=float(model.max_gap),
            checks_with_overlap=sum(r["band_intersects_bracket"] for r in rows),
            midpoints_in_brackets=sum(r["midpoint_inside_bracket"] for r in rows),
            median_bracket_width_us=median(r["bracket_width_us"] for r in rows),
            max_band_width_us=max(r["band_width_us"] for r in rows),
            max_abs_midpoint_to_bracket_center_us=max(abs(r["midpoint_minus_bracket_center_us"]) for r in rows))
    with new_output(output) as out:
        write_csv(out/"checks.csv", tuple(rows[0]), rows)
        write_json(out/"summary.json", summary)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="mode",required=True)
    cap=sub.add_parser("capture");cap.add_argument("output",type=Path)
    check=sub.add_parser("verify");check.add_argument("readings",type=Path);check.add_argument("output",type=Path)
    args=parser.parse_args()
    if args.mode=="capture":
        capture(args.output)
    else:
        verify(args.readings,args.output)
