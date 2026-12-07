"""Normalize declared run clocks and retain raw timestamps and calibration evidence."""
from collections import defaultdict
from pathlib import Path
from shutil import copyfile

from .clocks import SCENARIOS, ClockMap, SyncPulse, TimeBand, seconds
from .files import read_csv, read_json, read_table, write_csv, write_json

# Filename, timestamp columns, and an optional record identifier for the audit.
TIME_TABLES = {
    "frames.csv": (("capture_s", "ready_s"), "frame"),
    "truth.csv": (("zero_s",), "object_id"),
    "encoder.csv": (("t_s",), ""),
    "drive_encoder.csv": (("sample_s", "available_s"), ""),
    "outlets.csv": (("t_s",), "event_id"),
    "meter.csv": (("t_s",), ""),
    "cycles.csv": (("start_s", "end_s"), "cycle_id"),
}
PULSE_FIELDS = ("run_id", "device", "pulse_id", "role", "local_s", "reference_s", "uncertainty_s")
STAMP_FIELDS = ("file", "data_row", "record_id", "column", "clock", "raw_s", "earliest_s",
                "midpoint_s", "latest_s", "width_s", "selected_s")


def _name(x, field):
    if not isinstance(x, str) or not x.strip():
        raise ValueError(f"{field} must be a nonempty string")


def _object(value, keys, name):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError(f"{name} requires exactly {', '.join(sorted(keys))}")


def _band_row(band, scenario):
    return dict(earliest_s=float(band.earliest), midpoint_s=float(band.midpoint),
                latest_s=float(band.latest), width_s=float(band.latest-band.earliest),
                selected_s=float(band.select(scenario)))


class ClockRun:
    def __init__(self, folder, scenario="midpoint"):
        self.folder = Path(folder)
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown clock scenario {scenario!r}")
        self.scenario = scenario
        config = read_json(self.folder / "clock_map.json")
        _object(config, ("run_id", "reference_clock", "channels", "devices"), "clock_map.json")
        self.run_id, self.reference = config["run_id"], config["reference_clock"]
        _name(self.run_id, "run_id")
        _name(self.reference, "reference_clock")
        self.channels, devices = config["channels"], config["devices"]
        if not isinstance(devices, dict) or self.reference in devices:
            raise ValueError("devices must be a mapping excluding the reference clock")
        for device, bounds in devices.items():
            _name(device, "device")
            _object(bounds, ("max_rate_error_ppm", "max_anchor_gap_s"), f"bounds for {device}")
        available = {name for name in TIME_TABLES if (self.folder / name).is_file()}
        if not available:
            raise ValueError("the clock manifest has no supported time-bearing input file")
        _object(self.channels, available, "clock channels for present files")
        for name, mapping in self.channels.items():
            _object(mapping, TIME_TABLES[name][0], f"clock channels for {name}")
            for clock in mapping.values():
                _name(clock, "channel clock")
                if clock != self.reference and clock not in devices:
                    raise ValueError(f"undeclared clock {clock!r} in {name}")

        raw = read_csv(self.folder / "clock_pulses.csv", PULSE_FIELDS)
        by_device = defaultdict(list)
        for row in raw:
            device = row["device"]
            if row["run_id"] != self.run_id or device not in devices:
                raise ValueError("pulse run_id or device does not match the clock manifest")
            pulse = SyncPulse(row["pulse_id"], row["local_s"], row["reference_s"],
                              row["uncertainty_s"], row["role"])
            by_device[device].append(pulse)
        self.devices = {}
        for device, limits in devices.items():
            try:
                self.devices[device] = ClockMap(by_device[device], **limits)
            except ValueError as exc:
                raise ValueError(f"clock {device}: {exc}") from exc
        self.pulses = raw
        self.timestamps = []
        self._tables = {}

    def table(self, path, required):
        path = Path(path)
        if path.parent.resolve() != self.folder.resolve() or path.name not in self.channels:
            raise ValueError(f"{path.name} is not a declared time table of this run")
        if path.name not in self._tables:
            clock_fields, id_field = TIME_TABLES[path.name]
            header, rows = read_table(path, clock_fields)
            stamps = []
            for row_number, row in enumerate(rows, 1):
                if row.get("run_id") and row["run_id"] != self.run_id:
                    raise ValueError(f"{path.name} data row {row_number} belongs to a different run_id")
                for key in clock_fields:
                    clock = self.channels[path.name][key]
                    raw = row[key]
                    try:
                        t = seconds(raw, key)
                        band = TimeBand(t, t) if clock == self.reference else self.devices[clock].at(t)
                        interval = _band_row(band, self.scenario)
                    except (ValueError, OverflowError) as exc:
                        raise ValueError(f"{path.name} data row {row_number}, {key}, {clock}: {exc}") from exc
                    row[key] = str(interval["selected_s"])
                    stamps.append(dict(file=path.name, data_row=row_number, record_id=row.get(id_field, ""),
                                       column=key, clock=clock, raw_s=raw, **interval))
                if path.name == "drive_encoder.csv" and float(row["available_s"]) < float(row["sample_s"]):
                    raise ValueError(f"{path.name} data row {row_number}: selected receipt precedes sampling")
                if path.name == "frames.csv":
                    if float(row["capture_s"]) < 0 or float(row["ready_s"]) < float(row["capture_s"]):
                        raise ValueError(f"{path.name} data row {row_number}: selected times violate capture-before-ready")
                if path.name == "cycles.csv" and float(row["end_s"]) <= float(row["start_s"]):
                    raise ValueError(f"{path.name} data row {row_number}: selected cycle has nonpositive duration")
            self.timestamps.extend(stamps)
            self._tables[path.name] = header, rows
        header, rows = self._tables[path.name]
        if not set(required).issubset(header) or any(row.get(k) is None for row in rows for k in required):
            raise ValueError(f"{path.name} requires populated columns {', '.join(required)}")
        return header, rows

    def write_evidence(self, folder):
        folder = Path(folder)
        folder.mkdir()
        device_rows = {}
        records = []
        for device, model in self.devices.items():
            checks = [p for p in model.pulses if p.role == "check"]
            device_rows[device] = dict(anchors=len(model.anchors), held_out_checks=len(checks),
                max_rate_error_ppm=float(model.ppm), max_anchor_gap_s=float(model.max_gap),
                max_abs_check_midpoint_residual_s=max((float(abs(model.at(p.local_s).midpoint - p.reference_s))
                                                       for p in checks), default=None))
        for row in self.pulses:
            band = self.devices[row["device"]].at(row["local_s"])
            residual = band.midpoint - seconds(row["reference_s"])
            inside = abs(band.select(self.scenario) - seconds(row["reference_s"])) <= seconds(row["uncertainty_s"])
            records.append(dict(row, **_band_row(band, self.scenario),
                                midpoint_minus_reference_s=float(residual), selected_in_observed_interval=inside))
        pulse_fields = PULSE_FIELDS + STAMP_FIELDS[6:] + ("midpoint_minus_reference_s", "selected_in_observed_interval")
        write_csv(folder / "pulses.csv", pulse_fields, records)
        write_csv(folder / "timestamps.csv", STAMP_FIELDS, self.timestamps)
        write_json(folder / "summary.json", dict(run_id=self.run_id, reference_clock=self.reference,
                   scenario=self.scenario, model="bounded_rate_anchor_envelope", devices=device_rows,
                   mapped_timestamps=len(self.timestamps), max_timestamp_width_s=max(
                       (r["width_s"] for r in self.timestamps), default=None)))


def open_clock(folder, scenario=None):
    folder = Path(folder)
    if (folder / "clock_map.json").is_file():
        if not (folder / "clock_pulses.csv").is_file():
            raise ValueError("clock_map.json requires clock_pulses.csv")
        return ClockRun(folder, "midpoint" if scenario is None else scenario)
    if scenario is not None or (folder / "clock_pulses.csv").exists():
        raise ValueError("a clock scenario or pulse file requires clock_map.json")
    return None


def export_aligned(source, output, scenario=None):
    """Write standard inputs and their timing audit to a fresh staging directory."""
    source, output = Path(source), Path(output)
    clock = open_clock(source, scenario)
    if clock is None:
        raise ValueError("align-clocks requires a clock_map.json and clock_pulses.csv")
    for name in TIME_TABLES:
        if name in clock.channels:
            header, rows = clock.table(source / name, TIME_TABLES[name][0])
            write_csv(output / name, header, rows)
    for name in ("config.json", "detections.csv", "observation_links.csv", "calibration.json",
                 "pixel_results.json", "origin.json", "motion.json", "reference_limit.json", "outlet_weighing.json", "scale_offset.json"):
        if (source / name).is_file():
            copyfile(source / name, output / name)
    clock.write_evidence(output / "clock_audit")
    copyfile(source / "clock_map.json", output / "clock_audit/clock_map.json")
    copyfile(source / "clock_pulses.csv", output / "clock_audit/clock_pulses.csv")
