"""Controller-visible cumulative belt travel, indexed by packet arrival and sample time."""
from bisect import bisect_left
from dataclasses import dataclass, field, fields
from math import inf, isfinite

from .model import number

DRIVE_FIELDS = ("sample_s", "available_s", "distance_m")
MOTION_FIELDS = ("track_id", "state", "at_s", "capture_s", "left_sample_s", "left_available_s",
                 "right_sample_s", "right_available_s", "latest_evidence_available_s",
                 "capture_distance_m", "capture_estimate", "speed_m_s", "x_now_m",
                 "predicted_contact_s", "forecast_from_sample_s")
LINK_TIMING_FIELDS = ("frame", "capture_s", "ready_s", "previous_tracks_with_motion",
                      "previous_tracks_without_motion")
EPS = 1e-10


@dataclass(frozen=True)
class DriveSample:
    sample_s: float
    available_s: float
    distance_m: float

    def __post_init__(self):
        for item in fields(self):
            object.__setattr__(self, item.name, number(getattr(self, item.name), item.name))
        if self.available_s < self.sample_s:
            raise ValueError("drive available_s must be at or after sample_s")


@dataclass(frozen=True)
class MotionLimits:
    max_sample_gap_s: float = 0.25
    max_age_s: float = 0.15
    max_forecast_s: float = 0.35

    def __post_init__(self):
        for item in fields(self):
            value = number(getattr(self, item.name), item.name)
            if value < 0 or (item.name == "max_sample_gap_s" and value == 0):
                raise ValueError("motion limits require a positive sample gap and nonnegative age and horizon")
            object.__setattr__(self, item.name, value)


class DriveFeed:
    """Validated samples. Each policy creates its own cursor over the same arrival sequence."""
    def __init__(self, samples, limits=None):
        self.limits = MotionLimits() if limits is None else limits
        if not isinstance(self.limits, MotionLimits):
            raise ValueError("limits must be MotionLimits")
        entries = list(samples)
        if not all(isinstance(p, DriveSample) for p in entries):
            raise ValueError("drive samples must be DriveSample records")
        ordered = sorted(entries, key=lambda p: p.sample_s)
        for a, b in zip(ordered, ordered[1:]):
            if b.sample_s == a.sample_s or b.distance_m < a.distance_m:
                raise ValueError("drive sample times must be unique and cumulative travel nondecreasing")
        self.arrivals = tuple(sorted(entries, key=lambda p: (p.available_s, p.sample_s)))

    def cursor(self):
        return DriveCursor(self)


@dataclass(frozen=True)
class Position:
    value: float
    last_available_s: float
    method: str


@dataclass(frozen=True)
class Forecast:
    capture: Position
    left: DriveSample
    right: DriveSample
    x_at_sample: float
    speed: float

    def position(self, t):
        return self.x_at_sample + self.speed * (t - self.right.sample_s)

    def crossing(self, x):
        return self.right.sample_s + (x - self.x_at_sample) / self.speed


class DriveCursor:
    """Advance through receipts; the position calculations only see the delivered samples."""
    def __init__(self, feed):
        self._arrivals = feed.arrivals
        self.limits = feed.limits
        self._index = 0
        self._times = []
        self._seen = []
        self.now = -inf

    @property
    def next_arrival(self):
        if self._index == len(self._arrivals):
            return inf
        return self._arrivals[self._index].available_s

    @property
    def latest(self):
        return self._seen[-1] if self._seen else None

    @property
    def previous(self):
        return self._seen[-2] if len(self._seen) >= 2 else None

    def advance(self, now):
        now = number(now, "decision time")
        if now < self.now:
            raise ValueError("drive cursor cannot move back in decision time")
        self.now = now
        while self.next_arrival <= now:
            packet = self._arrivals[self._index]
            self._index += 1
            if not self._times or packet.sample_s > self._times[-1]:
                self._times.append(packet.sample_s)
                self._seen.append(packet)
            else:
                i = bisect_left(self._times, packet.sample_s)
                self._times.insert(i, packet.sample_s)
                self._seen.insert(i, packet)

    def speed_pair(self):
        a, b = self.previous, self.latest
        if a is None:
            return None, "insufficient_samples"
        gap = b.sample_s - a.sample_s
        if gap > self.limits.max_sample_gap_s + EPS:
            return None, "sample_gap"
        speed = (b.distance_m - a.distance_m) / gap
        if not isfinite(speed):
            raise ValueError("drive readings produce a nonfinite speed")
        return speed, None

    def at_capture(self, t):
        """Recover a past position at this receipt cutoff. Never extrapolate backwards."""
        if t > self.now or not self._times:
            return None
        i = bisect_left(self._times, t)
        for k in (i, i-1):
            if 0 <= k < len(self._times) and abs(t - self._times[k]) <= EPS:
                p = self._seen[k]
                return Position(p.distance_m, p.available_s, "sample")
        if i == 0:
            return None
        a = self._seen[i-1]
        if i < len(self._seen):
            b = self._seen[i]
            gap = b.sample_s - a.sample_s
            if gap > self.limits.max_sample_gap_s + EPS:
                return None
            value = a.distance_m + (b.distance_m - a.distance_m) * ((t - a.sample_s) / gap)
            return Position(value, max(a.available_s, b.available_s), "interpolated")
        speed, problem = self.speed_pair()
        age_limit = min(self.limits.max_age_s, self.limits.max_forecast_s)
        if problem or t - a.sample_s > age_limit + EPS:
            return None
        last_available = max(a.available_s, self.previous.available_s)
        return Position(a.distance_m + (t - a.sample_s) * speed, last_available, "projected")

    def displacement(self, start, end):
        a, b = self.at_capture(start), self.at_capture(end)
        if a is None or b is None:
            return None
        return b.value - a.value

    def forecast(self, capture_s, x_at_capture):
        speed, problem = self.speed_pair()
        if problem:
            return None, problem
        b = self.latest
        if self.now - b.sample_s > self.limits.max_age_s + EPS:
            return None, "stale_reading"
        origin = self.at_capture(capture_s)
        if origin is None:
            return None, "unsupported_capture"
        x_at_sample = x_at_capture + (b.distance_m - origin.value)
        return Forecast(origin, self.previous, b, x_at_sample, speed), None


@dataclass
class MotionAudit:
    changes: list = field(default_factory=list)
    tracking: list = field(default_factory=list)
    last: dict = field(default_factory=dict)

    def event(self, track, state, cursor, forecast=None, contact=None):
        if self.last.get(track.id) == state:
            return
        self.last[track.id] = state
        a, b = cursor.previous, cursor.latest
        receipts = [p.available_s for p in (a, b) if p is not None]
        if forecast is not None:
            receipts.append(forecast.capture.last_available_s)
        row = dict(track_id=track.id, state=state, at_s=cursor.now, capture_s=track.t,
                   left_sample_s=a.sample_s if a else None, left_available_s=a.available_s if a else None,
                   right_sample_s=b.sample_s if b else None, right_available_s=b.available_s if b else None,
                   latest_evidence_available_s=max(receipts, default=None),
                   capture_distance_m=forecast.capture.value if forecast else None,
                   capture_estimate=forecast.capture.method if forecast else None,
                   speed_m_s=forecast.speed if forecast else None,
                   x_now_m=forecast.position(cursor.now) if forecast else None,
                   predicted_contact_s=contact,
                   forecast_from_sample_s=contact-b.sample_s if contact is not None and b else None)
        self.changes.append(row)
