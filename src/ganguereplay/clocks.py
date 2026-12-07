"""Bounds on a device clock in reference seconds, using paired physical events."""
from bisect import bisect_left
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction

SCENARIOS = ("earliest", "midpoint", "latest")


def seconds(value, name="time"):
    """Retain decimal timestamp precision when a device uses a large local epoch."""
    if isinstance(value, Fraction):
        return value
    try:
        decimal = Decimal(str(value))
        if not decimal.is_finite():
            raise ValueError
        return Fraction(decimal)
    except (ValueError, InvalidOperation, TypeError) as exc:
        raise ValueError(f"{name} must be a finite decimal number") from exc


@dataclass(frozen=True)
class SyncPulse:
    pulse_id: str
    local_s: Fraction
    reference_s: Fraction
    uncertainty_s: Fraction = Fraction(0)
    role: str = "anchor"

    def __post_init__(self):
        if not isinstance(self.pulse_id, str) or not self.pulse_id.strip():
            raise ValueError("pulse_id must be a nonempty string")
        if self.role not in ("anchor", "check"):
            raise ValueError("pulse role must be anchor or check")
        for field in ("local_s", "reference_s", "uncertainty_s"):
            object.__setattr__(self, field, seconds(getattr(self, field), field))
        if self.uncertainty_s < 0:
            raise ValueError("uncertainty_s must be nonnegative")


@dataclass(frozen=True)
class TimeBand:
    earliest: Fraction
    latest: Fraction

    @property
    def midpoint(self):
        return (self.earliest + self.latest) / 2

    def select(self, scenario):
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown clock scenario {scenario!r}")
        return getattr(self, scenario)


def _intersection(low, high, pulse_id):
    if low > high:
        raise ValueError(f"inconsistent pulse {pulse_id!r} under the declared clock-rate bounds")
    return TimeBand(low, high)


def _anchor_bands(pulses, slow, fast):
    """Forward and backward reachable intervals for an ordered path of timestamps."""
    bands = []
    for i, pulse in enumerate(pulses):
        low = pulse.reference_s - pulse.uncertainty_s
        high = pulse.reference_s + pulse.uncertainty_s
        if i:
            gap = pulse.local_s - pulses[i-1].local_s
            low = max(low, bands[-1].earliest + slow * gap)
            high = min(high, bands[-1].latest + fast * gap)
        bands.append(_intersection(low, high, pulse.pulse_id))
    for i in range(len(bands)-2, -1, -1):
        gap = pulses[i+1].local_s - pulses[i].local_s
        low = max(bands[i].earliest, bands[i+1].earliest - fast * gap)
        high = min(bands[i].latest, bands[i+1].latest - slow * gap)
        bands[i] = _intersection(low, high, pulses[i].pulse_id)
    return bands


class ClockMap:
    """Pointwise attainable times under bounded rate, without extrapolation.

    Check pulses test the anchor-only model and are kept out of the reported bands.
    The slope is d(reference seconds)/d(local second), including between pulses.
    """
    def __init__(self, pulses, *, max_rate_error_ppm, max_anchor_gap_s):
        self.pulses = tuple(pulses)
        self.ppm = seconds(max_rate_error_ppm, "max_rate_error_ppm")
        self.max_gap = seconds(max_anchor_gap_s, "max_anchor_gap_s")
        if not 0 <= self.ppm < 1_000_000 or self.max_gap <= 0:
            raise ValueError("require 0 <= max_rate_error_ppm < 1000000 and positive max_anchor_gap_s")
        if len({p.pulse_id for p in self.pulses}) != len(self.pulses):
            raise ValueError("pulse IDs must be unique for a device")
        if any(b.local_s <= a.local_s for a, b in zip(self.pulses, self.pulses[1:])):
            raise ValueError("pulse times must increase in device recording order; split clock resets")
        self.anchors = tuple(p for p in self.pulses if p.role == "anchor")
        if len(self.anchors) < 2:
            raise ValueError("each device clock needs at least two anchor pulses")
        self.slow = 1 - self.ppm / 1_000_000
        self.fast = 1 + self.ppm / 1_000_000
        self.times = tuple(p.local_s for p in self.anchors)
        self.bands = _anchor_bands(self.anchors, self.slow, self.fast)
        checks = [p for p in self.pulses if p.role == "check"]
        for p in checks:
            band = self.at(p.local_s)
            if band.earliest > p.reference_s + p.uncertainty_s or band.latest < p.reference_s - p.uncertainty_s:
                raise ValueError(f"held-out pulse {p.pulse_id!r} falls outside the calibration envelope")
        if checks:
            # Independent points may each fit, yet admit no single joint trajectory.
            try:
                _anchor_bands(self.pulses, self.slow, self.fast)
            except ValueError as exc:
                raise ValueError(f"held-out checks are jointly inconsistent: {exc}") from exc

    def at(self, local_s):
        t = seconds(local_s)
        i = bisect_left(self.times, t)
        if i < len(self.times) and t == self.times[i]:
            return self.bands[i]
        if i == 0 or i == len(self.times):
            raise ValueError(f"time {float(t):.12g} lies outside the device's anchor span")
        t0, t1 = self.times[i-1], self.times[i]
        if t1 - t0 > self.max_gap:
            raise ValueError(f"time {float(t):.12g} lies in an anchor gap above max_anchor_gap_s")
        left, right = self.bands[i-1], self.bands[i]
        low = max(left.earliest + self.slow * (t-t0), right.earliest - self.fast * (t1-t))
        high = min(left.latest + self.fast * (t-t0), right.latest - self.slow * (t1-t))
        return TimeBand(low, high)
