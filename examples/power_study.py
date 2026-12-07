"""Check signed energy and coverage against an exact rational antiderivative."""
import argparse
import csv
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path

from ganguereplay import CycleWindow, PowerSample, audit_power
from ganguereplay.files import new_output, write_csv, write_json


# Intervals of known sign, slope (W/s) and intercept (W) of the generating waveform.
PIECES = ((F(0), F(1,5), 0, 100), (F(1,5), F(2,5), -500, 200),
          (F(2,5), F(3,5), -500, 200), (F(3,5), F(7,10), 1000, -700),
          (F(7,10), F(4,5), 1000, -700), (F(4,5), F(6,5), 0, 100))
GRID = tuple(F(i, 20) for i in range(25))


def watts(t):
    for start, end, m, b in PIECES:
        if start <= t <= end:
            return m * t + b
    raise ValueError("time outside the test waveform")


def exact_energy(start, end):
    imported, returned = F(0), F(0)
    for a, b, slope, intercept in PIECES:
        lo, hi = max(start, a), min(end, b)
        if hi > lo:
            area = slope * (hi**2 - lo**2) / 2 + intercept * (hi - lo)
            imported += max(0, area)
            returned -= min(0, area)
    return (imported, returned, imported - returned)


def read_fixture(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return [PowerSample(r["run_id"], r["t_s"], r["active_power_w"]) for r in csv.DictReader(stream)]


def study(output):
    files = Path(__file__).resolve().parent / "power_cycles"
    layouts = {"irregular": read_fixture(files / "meter.csv"),
               "dense_50ms": [PowerSample("M1", float(t), float(watts(t))) for t in GRID],
               "drop_500ms": read_fixture(files / "meter_gap.csv")}
    rows, summaries = [], {}
    for label, samples in layouts.items():
        complete, withheld, max_error, max_coverage_error = 0, 0, 0.0, 0.0
        for start, end in combinations(GRID, 2):
            window = CycleWindow("M1", "test", float(start), float(end))
            result = audit_power(samples, [window])
            measured = result.summary["declared_cycles"]
            actual = tuple(measured[k] for k in ("import_j", "return_j", "net_j"))
            expected = exact_energy(start, end)
            hole = F(0)
            if label == "drop_500ms":
                hole = max(F(0), min(end, F(3,5)) - max(start, F(3,10)))
            expected_covered = end - start - hole
            delta_s = abs(float(expected_covered) - measured["covered_s"])
            if delta_s > 1e-12:
                raise AssertionError((label, start, end, "coverage", delta_s))
            max_coverage_error = max(max_coverage_error, delta_s)
            if hole:
                if measured["status"] != "incomplete" or actual != (None, None, None):
                    raise AssertionError((label, start, end, actual))
                withheld += 1
            else:
                if measured["status"] != "complete":
                    raise AssertionError((label, start, end, measured))
                err = max(abs(a - float(b)) for a, b in zip(actual, expected))
                if err > 1e-10:
                    raise AssertionError((label, start, end, err))
                max_error = max(max_error, err)
                complete += 1
            rows.append(dict(layout=label, start_s=float(start), end_s=float(end),
                             expected_covered_s=float(expected_covered), covered_s=measured["covered_s"],
                             status=measured["status"], analytic_import_j=float(expected[0]),
                             analytic_return_j=float(expected[1]), analytic_net_j=float(expected[2]),
                             import_j=actual[0], return_j=actual[1], net_j=actual[2]))
        summaries[label] = dict(complete=complete, withheld=withheld, max_abs_energy_error_j=max_error,
                                max_abs_coverage_error_s=max_coverage_error)
    with new_output(output) as out:
        write_csv(out / "windows.csv", tuple(rows[0]), rows)
        write_json(out / "verification.json", dict(kind="analytic_synthetic_waveform", windows=len(rows),
                   max_gap_s=0.25, layouts=summaries))
    return summaries


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    study(parser.parse_args().output)
