"""Offline reference displacement from time-aligned cumulative encoder readings."""
from bisect import bisect_left
from dataclasses import dataclass, replace
from fractions import Fraction
from math import inf, isclose, isfinite
from .model import number


class CoverageError(ValueError):
    """A requested reference position cannot be supported by this recording."""


@dataclass(frozen=True)
class PositionBand:
    lower: float
    upper: float
    support: str
    left_s: float | None
    right_s: float | None


def forward_travel(start_s, end_s, start, end):
    """Displacement bounds from two position bands on the same forward-only belt."""
    if end_s < start_s:
        raise ValueError("end time precedes start time")
    if end_s == start_s:
        return 0.0, 0.0
    return max(0.0, end.lower - start.upper), max(0.0, end.upper - start.lower)


def decimal_value(value):
    """Exact rational value of a normalized, printed coordinate or timestamp."""
    return value if isinstance(value, Fraction) else Fraction(str(value))


def display_number(value):
    """Nearest float for a public numeric column, with infinity outside its range."""
    try:
        return float(value)
    except OverflowError:
        return inf if value > 0 else -inf


class EncoderTrace:
    """Piecewise-linear reference on supported intervals, with monotone bounds elsewhere."""
    def __init__(self, samples, max_gap_s=0.25, *, max_speed_m_s=None, limit_source=None):
        self.max_gap_s = number(max_gap_s, "encoder_max_gap_s")
        if self.max_gap_s <= 0:
            raise ValueError("encoder_max_gap_s must be positive")
        pairs = [(number(t, "encoder time"), number(s, "encoder displacement")) for t, s in samples]
        if len(pairs) < 2:
            raise ValueError("encoder.csv requires at least two samples")
        for (t0, s0), (t1, s1) in zip(pairs, pairs[1:]):
            if t1 <= t0 or s1 < s0:
                raise ValueError("encoder requires increasing times and nondecreasing cumulative metres")
        self.times, self.positions = zip(*pairs)
        self.speed_limit = None
        self.max_speed_m_s = None
        self.limit_source = None
        if limit_source is not None and (max_speed_m_s is None or
                                         not isinstance(limit_source, str) or not limit_source.strip()):
            raise ValueError("limit_source requires a speed limit and nonempty text")
        if max_speed_m_s is not None:
            self.max_speed_m_s = number(max_speed_m_s, "max_speed_m_s")
            if self.max_speed_m_s < 0:
                raise ValueError("max_speed_m_s must be nonnegative")
            self.limit_source = limit_source
            self.speed_limit = decimal_value(self.max_speed_m_s)
            self._times = tuple(map(decimal_value, self.times))
            self._positions = tuple(map(decimal_value, self.positions))
            for i in range(1, len(pairs)):
                dt = self._times[i] - self._times[i-1]
                ds = self._positions[i] - self._positions[i-1]
                if ds > self.speed_limit * dt:
                    raise ValueError(f"reference readings from {self.times[i-1]:g} to {self.times[i]:g} s "
                                     f"require {display_number(ds / dt):.12g} m/s, above declared "
                                     f"max_speed_m_s={self.max_speed_m_s:g}")

    def limit_metadata(self):
        if self.speed_limit is None:
            return {}
        return {"reference_speed_limit": {"max_speed_m_s": self.max_speed_m_s, "source": self.limit_source}}

    def model_band(self, t):
        """Exact decimal-rational support under a declared speed limit."""
        if self.speed_limit is None:
            return self.bounds_at(t)
        t = number(t, "query time")
        q = decimal_value(t)
        i = bisect_left(self.times, t)
        if i < len(self.times) and t == self.times[i]:
            return PositionBand(self._positions[i], self._positions[i], "sample", t, t)
        if i == 0:
            s = self._positions[0]
            return PositionBand(s-self.speed_limit*(self._times[0]-q), s, "before_record", None, self.times[0])
        if i == len(self.times):
            s = self._positions[-1]
            return PositionBand(s, s+self.speed_limit*(q-self._times[-1]), "after_record", self.times[-1], None)
        left, right = self._times[i-1], self._times[i]
        a, b = self._positions[i-1], self._positions[i]
        gap = self.times[i]-self.times[i-1]
        if gap <= self.max_gap_s or isclose(gap, self.max_gap_s, rel_tol=1e-12, abs_tol=1e-12):
            lo = hi = a+(b-a)*(q-left)/(right-left)
            support = "interpolated"
        else:
            lo = max(a, b-self.speed_limit*(right-q))
            hi = min(b, a+self.speed_limit*(q-left))
            support = "flat_gap" if a == b else "gap"
        return PositionBand(lo, hi, support, self.times[i-1], self.times[i])

    def displacement_band(self, start_s, end_s, start, end):
        low, high = forward_travel(start_s, end_s, start, end)
        if self.speed_limit is not None:
            high = min(high, self.speed_limit*(decimal_value(end_s)-decimal_value(start_s)))
        return low, high

    def bounds_at(self, t):
        if self.speed_limit is not None:
            b = self.model_band(t)
            return replace(b, lower=display_number(b.lower), upper=display_number(b.upper))
        t = number(t, "query time")
        i = bisect_left(self.times, t)
        for k in (i, i - 1):
            if 0 <= k < len(self.times) and isclose(t, self.times[k], abs_tol=1e-10, rel_tol=0.0):
                return PositionBand(self.positions[k], self.positions[k], "sample", self.times[k], self.times[k])
        if i == 0:
            return PositionBand(-inf, self.positions[0], "before_record", None, self.times[0])
        if i == len(self.times):
            return PositionBand(self.positions[-1], inf, "after_record", self.times[-1], None)
        left, right = self.times[i-1], self.times[i]
        a, b = self.positions[i-1], self.positions[i]
        gap = right - left
        if gap > self.max_gap_s and not isclose(gap, self.max_gap_s, rel_tol=1e-12, abs_tol=1e-12):
            return PositionBand(a, b, "flat_gap" if a == b else "gap", left, right)
        value = a + (b-a) * ((t-left)/gap)
        if not isfinite(value):
            # Opposite, large finite offsets can overflow their difference.
            fraction = (t-left)/gap
            value = (1.0-fraction)*a + fraction*b
        return PositionBand(value, value, "interpolated", left, right)

    def point_value(self, t):
        """Strict point in model arithmetic, rejecting all long gaps and extrapolations."""
        band = self.model_band(t)
        if band.support in ("sample", "interpolated"):
            return band.lower
        if band.left_s is None or band.right_s is None:
            raise CoverageError(f"time {float(t):g} s is outside the encoder record")
        raise CoverageError(f"time {float(t):g} s is inside an encoder gap of {band.right_s-band.left_s:g} s")

    def at(self, t):
        return display_number(self.point_value(t))

    def travel_bounds(self, start_s, end_s):
        """Return forward travel bounds; an unbounded upper endpoint is positive infinity."""
        a = number(start_s, "start time")
        b = number(end_s, "end time")
        low, high = self.displacement_band(a, b, self.model_band(a), self.model_band(b))
        return display_number(low), display_number(high)
