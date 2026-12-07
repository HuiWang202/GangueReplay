"""Rolling forecasts against published rotary-encoder measurements on a laboratory cam."""
import argparse
from bisect import bisect_left
import csv
import hashlib
import json
from math import degrees,  fsum, pi, sqrt
from pathlib import Path

from ganguereplay import DriveFeed, DriveSample, MotionLimits
from ganguereplay.files import new_output, read_csv, write_csv, write_json

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "shaft_measurement"
INPUT_FIELDS = ("experiment", "source_index", "t_s", "angle_rad_unwrapped")
HORIZONS = (0.005, 0.020, 0.050)


def convert_source(folder, destination):
    """Recreate the measured angle table from the three unmodified cited CSV files."""
    origin = json.loads((SOURCE / "origin.json").read_text())
    rows = []
    for exp in origin["experiments"]:
        path = Path(folder) / f"exp{exp}.csv"
        if hashlib.sha256(path.read_bytes()).hexdigest() != origin["raw_sha256"][str(exp)]:
            raise ValueError(f"unexpected contents in {path.name}")
        with path.open(newline="") as stream:
            reader = csv.reader(stream)
            times = next(reader)
            angles = [float(v) for v in next(reader)]
        if len(angles) != len(times):
            raise ValueError("rotary position and sample times differ in length")
        turns = 0
        for i, a in enumerate(angles):
            if i:
                change = a - angles[i-1]
                if change < -pi:
                    turns += 1
                elif change > pi:
                    turns -= 1
            rows.append(dict(experiment=exp, source_index=i, t_s=times[i],
                             angle_rad_unwrapped=repr(a + turns*2*pi)))
    write_csv(destination, INPUT_FIELDS, rows, mode="x")


def future_angle(t, times, angles):
    k = bisect_left(times, t)
    if k == len(times):
        return None
    if times[k] == t:
        return angles[k]
    left, right = times[k-1], times[k]
    return angles[k-1] + (angles[k]-angles[k-1]) * ((t-left)/(right-left))


def summarize(errors):
    return (fsum(abs(v) for v in errors)/len(errors),
            sqrt(fsum(v*v for v in errors)/len(errors)), max(abs(v) for v in errors))


def evaluate(source, output):
    rows = read_csv(source, INPUT_FIELDS)
    summary, evidence = [], []
    for exp in sorted({int(r["experiment"]) for r in rows}):
        series = [r for r in rows if int(r["experiment"]) == exp]
        times = [float(r["t_s"]) for r in series]
        angles = [float(r["angle_rad_unwrapped"]) for r in series]
        samples = [DriveSample(t, t, a) for t,a,r in zip(times, angles, series)
                   if int(r["source_index"]) % 20 == 0]
        # Last anchor of the first fifth of the controller samples. Evaluation starts after it.
        train_end = max(1, len(samples)//5-1)
        first, last = samples[0], samples[train_end]
        fixed_rate = (last.distance_m-first.distance_m)/(last.sample_s-first.sample_s)
        cursor = DriveFeed(samples, MotionLimits(.020,.012,.060)).cursor()
        grouped = {h: ([],[]) for h in HORIZONS}
        for sample in samples[train_end+1:]:
            t, a = sample.sample_s, sample.distance_m
            cursor.advance(t)
            curve, problem = cursor.forecast(t, a)
            if problem:
                raise ValueError(f"experiment {exp}, t={t}: {problem}")
            for h in HORIZONS:
                actual = future_angle(t+h,times,angles)
                if actual is None:
                    continue
                predicted = curve.position(t+h)
                fixed = a + fixed_rate*h
                err, fixed_err = degrees(predicted-actual), degrees(fixed-actual)
                grouped[h][0].append(err)
                grouped[h][1].append(fixed_err)
                evidence.append(dict(experiment=exp, issue_s=t, horizon_ms=round(h*1000),
                                     previous_sample_s=curve.left.sample_s, last_sample_s=curve.right.sample_s,
                                     target_s=t+h, measured_rad=actual, receipt_forecast_rad=predicted,
                                     fixed_forecast_rad=fixed, receipt_error_deg=err, fixed_error_deg=fixed_err))
        for h,(feedback,fixed) in grouped.items():
            fmae, frmse, fmax = summarize(feedback)
            bmae, brmse, bmax = summarize(fixed)
            summary.append(dict(experiment=exp, controller_samples=len(samples), fixed_rate_fit_samples=train_end+1,
                                fit_end_s=last.sample_s, horizon_ms=round(h*1000), pairs=len(feedback),
                                receipt_mae_deg=fmae, fixed_mae_deg=bmae, receipt_rmse_deg=frmse,
                                fixed_rmse_deg=brmse, receipt_max_abs_deg=fmax, fixed_max_abs_deg=bmax))
    write_csv(output/"forecasts.csv", evidence[0].keys(), evidence)
    write_csv(output/"by_experiment.csv", summary[0].keys(), summary)
    pooled = []
    for h in HORIZONS:
        ms = round(h*1000)
        group = [r for r in evidence if r["horizon_ms"] == ms]
        fm= summarize([r["receipt_error_deg"] for r in group])
        bm= summarize([r["fixed_error_deg"] for r in group])
        pooled.append(dict(horizon_ms=ms, pairs=len(group), receipt_mae_deg=fm[0], fixed_mae_deg=bm[0],
                           receipt_rmse_deg=fm[1], fixed_rmse_deg=bm[1]))
    write_csv(output/"pooled.csv", pooled[0].keys(), pooled)
    write_json(output/"summary.json",dict(experiments=sorted({r["experiment"] for r in summary}),
               retained_measurements=len(rows), rolling_forecasts=len(evidence), immediate_delivery_assumed=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command",required=True)
    a=sub.add_parser("verify"); a.add_argument("output",type=Path)
    a=sub.add_parser("convert-source"); a.add_argument("source",type=Path); a.add_argument("csv",type=Path)
    args=parser.parse_args()
    if args.command=="convert-source":
        convert_source(args.source,args.csv)
    else:
        with new_output(args.output) as out:
            evaluate(SOURCE/"angle.csv",out)


if __name__ == "__main__":
    main()
