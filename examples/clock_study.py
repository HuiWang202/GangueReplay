"""Verify clock bands against an exact difference-constraint oracle and hand-derived pick deadlines."""
import argparse
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import random

from ganguereplay import ClockMap, SyncPulse
from ganguereplay.clocks import SCENARIOS
from ganguereplay.clockio import open_clock
from ganguereplay.files import analyse, load_scene, new_output, write_csv, write_json


def shortest_path_bounds(anchors, ppm, query):
    """Difference constraints T[j] - T[i] <= weight; node 0 is fixed at reference time 0."""
    ts = sorted({p.local_s for p in anchors} | {query})
    ids = {t:i+1 for i,t in enumerate(ts)}
    n = len(ts)+1
    dist = [[None]*n for _ in range(n)]
    for i in range(n):
        dist[i][i] = F(0)
    for p in anchors:
        i = ids[p.local_s]
        dist[0][i] = p.reference_s + p.uncertainty_s
        dist[i][0] = p.uncertainty_s - p.reference_s
    error = F(ppm, 1_000_000)
    for a, b in zip(ts, ts[1:]):
        i, j = ids[a], ids[b]
        dist[i][j] = (1+error)*(b-a)
        dist[j][i] = -(1-error)*(b-a)
    for k in range(n):
        for i in range(n):
            if dist[i][k] is None:
                continue
            for j in range(n):
                if dist[k][j] is None:
                    continue
                via = dist[i][k]+dist[k][j]
                if dist[i][j] is None or via < dist[i][j]:
                    dist[i][j] = via
    if any(dist[i][i]<0 for i in range(n)):
        raise ValueError("negative cycle in oracle")
    return -dist[ids[query]][0], dist[0][ids[query]]


def band_study():
    rng = random.Random(5829)
    rows = []
    for case in range(64):
        ppm = (0,200,1000,20_000)[case % 4]
        real = [F(rng.randint(-80,80),1000)]
        for i in range(3):
            real.append(real[-1]+1+F(rng.randint(-ppm,ppm),1_000_000))
        anchors = []
        for i in range(4):
            width_us = rng.randrange(251)
            centre = real[i]+F(rng.randint(-width_us,width_us),1_000_000)
            anchors.append(SyncPulse(str(i), i, centre, F(width_us,1_000_000)))
        model = ClockMap(anchors,max_rate_error_ppm=ppm,max_anchor_gap_s=1)
        for k in range(13):
            query = F(k,4)
            band = model.at(query)
            a,b = shortest_path_bounds(anchors,ppm,query)
            index = min(int(query),2)
            true = real[index]+(query-index)*(real[index+1]-real[index])
            if (a,b)!=(band.earliest,band.latest) or not a<=true<=b:
                raise AssertionError((case,query,band,a,b,true))
            rows.append(dict(case=case, max_rate_error_ppm=ppm, local_s=float(query),
                             underlying_reference_s=float(true), earliest_s=float(band.earliest),
                             latest_s=float(band.latest), oracle_earliest_s=float(a), oracle_latest_s=float(b)))
    return rows


def deadline_study(ex):
    model = open_clock(ex/"clock_deadline").devices["detector"]
    frames, truth, config = load_scene(ex/"conflict")
    rows = []
    for i in range(21):
        centre = F(300+5*i,1000)
        # This fixture's local detector time is 80 ms ahead of reference.
        local = [centre+F(60,1000),centre+F(80,1000)]
        for mode in SCENARIOS:
            chosen = [model.at(t).select(mode) for t in local]
            scenario_frames = [replace(f,ready=float(t)) for f,t in zip(frames,chosen)]
            summary,_,_,_ = analyse(scenario_frames,truth,config,"deadline")
            # A exits at 0.44 s after an 80 ms approach. B is always within reach here.
            expected = 2 if chosen[1] <= F(36,100) else 1
            if summary["recovered_targets"] != expected:
                raise AssertionError((centre,mode,chosen,expected,summary))
            rows.append(dict(central_ready_s=float(centre), scenario=mode, selected_ready_s=float(chosen[1]),
                             analytic_contacts=expected, modelled_contacts=summary["recovered_targets"]))
    return rows


def study(output):
    ex=Path(__file__).resolve().parent
    bands=band_study()
    deadlines=deadline_study(ex)
    changing=sum(1 for ms in range(300,401,5) if len({r["modelled_contacts"] for r in deadlines
                                                     if r["central_ready_s"]==ms/1000})>1)
    summary=dict(kind="synthetic_clock_and_deadline_checks", clocks=64, queries_per_clock=13,
                 exact_query_pairs=len(bands), centre_times=21, scenario_runs=len(deadlines),
                 changing_centres=changing, centres_serving_both={mode:sum(r["modelled_contacts"]==2
                     for r in deadlines if r["scenario"]==mode) for mode in SCENARIOS})
    with new_output(output) as out:
        write_csv(out/"bands.csv",tuple(bands[0]),bands)
        write_csv(out/"deadlines.csv",tuple(deadlines[0]),deadlines)
        write_json(out/"summary.json",summary)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    study(parser.parse_args().output)
