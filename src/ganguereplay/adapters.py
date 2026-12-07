"""Image-box import and a separate summary of recorded electrical signals."""
from collections import defaultdict
from pathlib import Path
from .clockio import open_clock
from math import fsum, isclose
from .files import DET, read_csv, read_json, write_csv, write_json
from .model import Box, number
from .plane import (POINT_FIELDS, RESIDUAL_FIELDS, SCHEMA, hull, inside, inspect_plane,
                    project, require_one_side, validate_matrix)
from .power import CycleWindow, PowerSample, audit_power, split_energy


def _projector(matrix):
    if len(matrix) != 3 or any(len(row) != 3 for row in matrix):
        raise ValueError("pixel_to_belt must be a 3 by 3 matrix")
    h = [[number(v, "homography") for v in row] for row in matrix]
    scale = max(abs(v) for row in h for v in row)
    if scale == 0:
        raise ValueError("zero homography")
    (a,b,c),(d,e,f),(g,i,j) = [[v / scale for v in row] for row in h]
    if abs(a*(e*j-f*i) - b*(d*j-f*g) + c*(d*i-e*g)) < 1e-15:
        raise ValueError("singular or ill-conditioned homography")
    def project(x, y, w, height):
        corners = [(x, y), (x + w, y), (x, y + height), (x + w, y + height)]
        den = [g*u + i*v + j for u,v in corners]
        if min(abs(z) for z in den) < 1e-12 or min(den) < 0 < max(den):
            raise ValueError("box crosses a projective horizon")
        xs = [(a*u + b*v + c)/z for (u,v),z in zip(corners, den)]
        ys = [(d*u + e*v + f)/z for (u,v),z in zip(corners, den)]
        return ((min(xs)+max(xs))/2, (min(ys)+max(ys))/2, max(xs)-min(xs), max(ys)-min(ys))
    return project


def _bounded_projector(config):
    if config["plane_schema"] != SCHEMA:
        raise ValueError("unrecognized planar calibration format")
    vertices = config["support_polygon_px"]
    if not isinstance(vertices, list) or any(not isinstance(p, (tuple, list)) or len(p)!=2 for p in vertices):
        raise ValueError("invalid support_polygon_px")
    ring = hull([tuple(number(v, "support polygon coordinate") for v in p) for p in vertices])
    evidence = config["validation"]
    matrix = validate_matrix(config["pixel_to_belt"])
    _, verified_ring, _, audit = inspect_plane(evidence["landmarks"], evidence["max_error_m"],
                                               candidate=matrix)
    if not audit["accepted"] or ring != verified_ring:
        raise ValueError("calibration disagrees with its stored landmark evidence or support")
    require_one_side(matrix, ring)
    def bounded(x, y, width, height):
        corners = [(x,y),(x+width,y),(x,y+height),(x+width,y+height)]
        if not all(inside(ring,p) for p in corners):
            raise ValueError("box extends outside the calibrated pixel support")
        xy = [project(matrix,p) for p in corners]
        xs,ys = zip(*xy)
        return ((min(xs)+max(xs))/2,(min(ys)+max(ys))/2,max(xs)-min(xs),max(ys)-min(ys))
    return bounded


def plane_report(points_path, settings_path, output, *, max_error_m, audit_existing=False,
                 allow_one_outlier=False):
    """Write point errors for accepted and rejected maps. Only accepted ones can be imported."""
    settings = read_json(settings_path)
    labels = settings["labels"]
    if not isinstance(labels, dict) or not labels or any(not k.strip() or not isinstance(v,str)
                                                        or not v.strip() for k,v in labels.items()):
        raise ValueError("labels must map category IDs to nonempty class names")
    candidate = settings["pixel_to_belt"] if audit_existing else None
    if audit_existing and candidate is None:
        raise ValueError("audit-existing requires a supplied pixel_to_belt matrix")
    matrix, ring, residuals, summary = inspect_plane(read_csv(points_path, POINT_FIELDS), max_error_m,
                                    candidate=candidate, allow_one_outlier=allow_one_outlier)
    write_csv(output/"landmarks.csv", RESIDUAL_FIELDS, residuals)
    write_json(output/"summary.json", summary)
    if summary["accepted"]:
        excluded = set(summary["excluded_anchor_ids"])
        records = [{k:r[k] for k in POINT_FIELDS} for r in residuals if r["point_id"] not in excluded]
        write_json(output/"calibration.json", dict(plane_schema=SCHEMA, labels=labels,
                   pixel_to_belt=matrix, support_polygon_px=ring,
                   validation=dict(max_error_m=summary["max_error_m"], landmarks=records)))
    return summary


def pixel_boxes(results, calibration):
    records, config = read_json(results), read_json(calibration)
    if not isinstance(records, list):
        raise ValueError("pass a list of COCO-style detector results")
    if "support_polygon_px" in config and "plane_schema" not in config:
        raise ValueError("support_polygon_px requires a recognized plane_schema")
    projector = _bounded_projector(config) if "plane_schema" in config else _projector(config["pixel_to_belt"])
    labels = config["labels"]
    rows = []
    for k, rec in enumerate(records):
        if type(rec["image_id"]) is not int:
            raise ValueError("image_id must be an integer matching the frame id")
        label = labels.get(str(rec["category_id"]))
        if not label:
            raise ValueError(f"unmapped category in record {k}")
        x, y, w, h = (number(v, "bbox") for v in rec["bbox"])
        if min(w, h) <= 0:
            raise ValueError("pixel box dimensions must be positive")
        try:
            box = Box(str(k), label, rec["score"], *projector(x, y, w, h))
        except ValueError as exc:
            raise ValueError(f"pixel record {k}, image {rec['image_id']}: {exc}") from exc
        rows.append((rec["image_id"], box))
    return rows


def from_coco(results, calibration, out):
    boxes = pixel_boxes(results, calibration)
    rows = (dict(zip(DET, (idx, box.id, box.label, box.score, box.x, box.y, box.width, box.height)))
            for idx, box in boxes)
    write_csv(out, DET, rows, mode="x")


TELEMETRY = ("cycle_id", "t_s", "current_a")


def summarize_telemetry(samples, out, *, max_gap_s=0.25):
    max_gap_s = number(max_gap_s, "max_gap_s")
    if max_gap_s <= 0:
        raise ValueError("max_gap_s must be positive")
    grouped = defaultdict(list)
    for row in read_csv(samples, TELEMETRY):
        cid = row["cycle_id"].strip()
        if not cid:
            raise ValueError("cycle_id must be nonempty")
        t, amp = number(row["t_s"], "t_s"), number(row["current_a"], "current_a")
        watts = row.get("active_power_w", "")
        p = number(watts, "active_power_w") if watts not in ("", None) else None
        if t < 0 or (grouped[cid] and t <= grouped[cid][-1][0]):
            raise ValueError("time must be nonnegative and strictly increasing within each recorded cycle")
        grouped[cid].append((t, amp, p))
    reports = []
    for cid, entries in grouped.items():
        current = [r[1] for r in entries]
        gaps = [b[0]-a[0] for a,b in zip(entries, entries[1:])]
        largest_gap = max(gaps, default=None)
        if largest_gap is None:
            status = "insufficient_samples"
        elif any(r[2] is None for r in entries):
            status = "missing_power"
        elif largest_gap > max_gap_s and not isclose(largest_gap, max_gap_s, rel_tol=1e-12, abs_tol=1e-12):
            status = "gap_exceeds_limit"
        else:
            status = "complete"
        energy = imported = returned = None
        if status == "complete":
            areas = [split_energy(a[2], b[2], b[0] - a[0]) for a, b in zip(entries, entries[1:])]
            imported = fsum(pos for pos, neg in areas)
            returned = fsum(neg for pos, neg in areas)
            energy = sum((b[0]-a[0])*(a[2]+b[2])/2 for a,b in zip(entries, entries[1:]))
        reports.append({"cycle_id": cid, "samples": len(entries), "span_s": entries[-1][0]-entries[0][0],
                        "peak_abs_a": max(abs(v) for v in current), "peak_to_peak_a": max(current)-min(current),
                        "net_energy_j": energy, "max_observed_gap_s": largest_gap,
                        "gap_limit_s": max_gap_s, "energy_status": status,
                        "energy_scope": "sample_span", "import_j": imported, "return_j": returned})
    write_csv(out, ("cycle_id", "samples", "span_s", "peak_abs_a", "peak_to_peak_a", "net_energy_j",
                    "max_observed_gap_s", "gap_limit_s", "energy_status", "energy_scope",
                    "import_j", "return_j"), reports, mode="x")
    return reports


def audit_power_files(samples_path, cycles_path, folder, *, max_gap_s=0.25, clock_scenario=None):
    """Read a continuous meter log and a controller log; write documented audit ledgers."""
    meter_fields = ("run_id", "t_s", "active_power_w")
    cycle_fields = ("run_id", "cycle_id", "start_s", "end_s")
    samples_path, cycles_path = Path(samples_path), Path(cycles_path)
    clock = open_clock(samples_path.parent, clock_scenario)
    if samples_path.parent.resolve() != cycles_path.parent.resolve():
        if clock is not None or open_clock(cycles_path.parent) is not None:
            raise ValueError("clocked meter and controller inputs must share their declared run folder")
    if clock is None:
        meter_rows, cycle_rows = read_csv(samples_path, meter_fields), read_csv(cycles_path, cycle_fields)
    else:
        if (samples_path.name, cycles_path.name) != ("meter.csv", "cycles.csv"):
            raise ValueError("use the declared meter.csv and cycles.csv from the clocked run")
        meter_rows = clock.table(samples_path, meter_fields)[1]
        cycle_rows = clock.table(cycles_path, cycle_fields)[1]
    samples = (PowerSample(r["run_id"], r["t_s"], r["active_power_w"] or None) for r in meter_rows)
    cycles = (CycleWindow(*(r[k] for k in cycle_fields)) for r in cycle_rows)
    audit = audit_power(samples, cycles, max_gap_s=max_gap_s)
    window_fields = ("run_id", "kind", "cycle_id", "start_s", "end_s", "duration_s", "covered_s",
                     "coverage_fraction", "status", "import_j", "return_j", "net_j")
    gap_fields = ("run_id", "kind", "cycle_id", "start_s", "end_s", "reason", "left_sample_s", "right_sample_s")
    write_csv(folder / "windows.csv", window_fields, audit.windows)
    write_csv(folder / "coverage_gaps.csv", gap_fields, audit.gaps)
    write_json(folder / "summary.json", audit.summary)
    if clock is not None:
        clock.write_evidence(folder / "clock_audit")
    return audit
