"""Integrate a single, signed real-power channel over logged controller cycles."""
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from math import fsum, isclose, isfinite

from .model import number


def _identifier(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")


@dataclass(frozen=True)
class PowerSample:
    run_id: str
    t_s: float
    active_power_w: float | None

    def __post_init__(self):
        _identifier(self.run_id, "meter run_id")
        object.__setattr__(self, "t_s", number(self.t_s, "meter t_s"))
        if self.active_power_w is not None:
            watts = number(self.active_power_w, "active_power_w")
            object.__setattr__(self, "active_power_w", watts)


@dataclass(frozen=True)
class CycleWindow:
    run_id: str
    cycle_id: str
    start_s: float
    end_s: float

    def __post_init__(self):
        _identifier(self.run_id, "cycle run_id")
        _identifier(self.cycle_id, "cycle_id")
        for name in ("start_s", "end_s"):
            object.__setattr__(self, name, number(getattr(self, name), name))
        if self.end_s <= self.start_s:
            raise ValueError(f"cycle {self.cycle_id!r} requires start_s < end_s")


@dataclass
class PowerAudit:
    windows: list
    gaps: list
    summary: dict


def split_energy(left_w, right_w, duration_s):
    """Positive area and magnitude of negative area of one linear segment, in J."""
    if min(left_w, right_w) >= 0:
        return duration_s * (left_w / 2 + right_w / 2), 0.0
    if max(left_w, right_w) <= 0:
        return 0.0, -duration_s * (left_w / 2 + right_w / 2)
    positive, negative = max(left_w, right_w), -min(left_w, right_w)
    # A zero divides the two triangles in the ratio of the endpoint magnitudes.
    scale = max(positive, negative)
    weight = positive / scale + negative / scale
    pos_duration = duration_s * ((positive / scale) / weight)
    neg_duration = duration_s * ((negative / scale) / weight)
    return pos_duration * (positive / 2), neg_duration * (negative / 2)


def _energy_result(duration, covered, complete, imported, returned):
    if not all(isfinite(x) for x in (duration, covered, imported, returned)):
        raise ValueError("duration or energy exceeds the numerical range")
    if duration == 0:
        status, fraction = "empty", None
    elif complete:
        status, fraction = "complete", 1.0
    else:
        status, fraction = "incomplete", min(1.0, covered / duration)
    return dict(duration_s=duration, covered_s=duration if complete else covered,
                coverage_fraction=fraction, status=status,
                import_j=imported if complete else None, return_j=returned if complete else None,
                net_j=(imported - returned) if complete else None)


def _watts_at(t, a, b):
    if t == a.t_s:
        return a.active_power_w
    if t == b.t_s:
        return b.active_power_w
    weight = (t - a.t_s) / (b.t_s - a.t_s)
    return (1 - weight) * a.active_power_w + weight * b.active_power_w


class _MeterTrace:
    def __init__(self, samples, gap_limit):
        self.samples = samples
        self.times = [sample.t_s for sample in samples]
        self.gap_limit = gap_limit
        if any(b <= a for a, b in zip(self.times, self.times[1:])):
            raise ValueError("meter times must increase strictly in recording order")

    def integrate(self, start, end):
        covered, imported, returned, gaps = [], [], [], []

        def missing(a, b, reason, left=None, right=None):
            if b > a:
                gaps.append(dict(start_s=a, end_s=b, reason=reason,
                                 left_sample_s=left, right_sample_s=right))

        if not self.samples:
            missing(start, end, "no_samples")
        else:
            missing(start, min(end, self.times[0]), "before_meter", right=self.times[0])
            missing(max(start, self.times[-1]), end, "after_meter", left=self.times[-1])
            first = max(0, bisect_right(self.times, start) - 1)
            for i in range(first, len(self.samples) - 1):
                a, b = self.samples[i], self.samples[i + 1]
                if a.t_s >= end:
                    break
                left, right = max(start, a.t_s), min(end, b.t_s)
                if left >= right:
                    continue
                span = b.t_s - a.t_s
                if span > self.gap_limit and not isclose(span, self.gap_limit, rel_tol=1e-12, abs_tol=0):
                    missing(left, right, "gap_exceeds_limit", a.t_s, b.t_s)
                    continue
                if a.active_power_w is None or b.active_power_w is None:
                    missing(left, right, "missing_power", a.t_s, b.t_s)
                    continue
                duration = right - left
                pos, neg = split_energy(_watts_at(left, a, b), _watts_at(right, a, b), duration)
                covered.append(duration)
                imported.append(pos)
                returned.append(neg)
        result = _energy_result(end - start, fsum(covered), not gaps, fsum(imported), fsum(returned))
        return result, sorted(gaps, key=lambda gap: gap["start_s"])


def _pool(rows):
    complete = all(row["status"] == "complete" for row in rows)
    return _energy_result(fsum(row["duration_s"] for row in rows), fsum(row["covered_s"] for row in rows),
                         complete, fsum(row["import_j"] for row in rows if row["import_j"] is not None),
                         fsum(row["return_j"] for row in rows if row["return_j"] is not None))


def audit_power(samples: Iterable[PowerSample], cycles: Iterable[CycleWindow], *, max_gap_s=0.25) -> PowerAudit:
    """Partition a single-run trace by recorded cycle boundaries, withholding incomplete energy."""
    samples = list(samples)
    cycles = sorted(cycles, key=lambda c: c.start_s)
    gap_limit = number(max_gap_s, "max_gap_s")
    if gap_limit <= 0:
        raise ValueError("max_gap_s must be positive")
    run_ids = {s.run_id for s in samples} | {c.run_id for c in cycles}
    if len(run_ids) != 1:
        raise ValueError("power audit requires exactly one common run_id across the inputs")
    run_id = run_ids.pop()
    if len({c.cycle_id for c in cycles}) != len(cycles):
        raise ValueError("cycle IDs must be unique in the recorded run")
    if any(b.start_s < a.end_s for a, b in zip(cycles, cycles[1:])):
        raise ValueError("single-arm controller cycles overlap")
    trace = _MeterTrace(samples, gap_limit)
    starts = [c.start_s for c in cycles[:1]] + trace.times[:1]
    ends = [c.end_s for c in cycles[-1:]] + trace.times[-1:]
    start, end = min(starts), max(ends)
    windows, gaps = [], []

    def append_window(kind, cid, a, b):
        result, holes = trace.integrate(a, b)
        key = dict(run_id=run_id, kind=kind, cycle_id=cid)
        windows.append(dict(key, start_s=a, end_s=b, **result))
        gaps.extend(dict(key, **hole) for hole in holes)

    cursor = start
    for c in cycles:
        if cursor < c.start_s:
            append_window("outside_cycles", "", cursor, c.start_s)
        append_window("cycle", c.cycle_id, c.start_s, c.end_s)
        cursor = c.end_s
    if cursor < end:
        append_window("outside_cycles", "", cursor, end)
    full, _ = trace.integrate(start, end)
    summary = dict(run_id=run_id, samples=len(samples), cycles=len(cycles), max_gap_s=gap_limit,
                   start_s=start, end_s=end, full_span=full,
                   declared_cycles=_pool([r for r in windows if r["kind"] == "cycle"]),
                   outside_cycles=_pool([r for r in windows if r["kind"] == "outside_cycles"]))
    return PowerAudit(windows, gaps, summary)
