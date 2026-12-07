"""Hide terminal identities in a known synthetic cohort and check every possible fill."""
import argparse
import itertools
import json
import math
from pathlib import Path

from ganguereplay import Config, OutletEvent, assess_outlets
from ganguereplay.files import load_reference, new_output, write_csv, write_json


def direct_fractions(cohort, rejected, targets):
    values = {}
    for label, members in (("target", [o for o in cohort if o.label in targets]),
                           ("non_target", [o for o in cohort if o.label not in targets])):
        selected = [o for o in members if o.id in rejected]
        values[label+"_count"] = len(selected)/len(members)
        values[label+"_mass"] = sum(o.mass_kg for o in selected)/sum(o.mass_kg for o in members)
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    cohort = load_reference(Path(__file__).resolve().parent/"outlet_trace")
    cfg = Config()
    # Define a separate fully labelled fixture. The partial example has no privileged fill.
    fixed_rejects = {"G2", "G3", "G4", "C1"}
    rows, completions = [], 0
    for flags in itertools.product((False, True), repeat=len(cohort)):
        hidden = [o.id for o, hide in zip(cohort, flags) if hide]
        known_rejects = fixed_rejects.difference(hidden)
        readings = [OutletEvent(o.run_id, "event-"+o.id, o.id, o.zero_s+1,
                                "reject" if o.id in fixed_rejects else "product")
                    for o, hide in zip(cohort, flags) if not hide]
        measured = assess_outlets(cohort, readings, cfg).summary
        row = dict(masked_objects=len(hidden), masked_ids=json.dumps(hidden))
        for group in ("target", "non_target"):
            for unit, interval in (("count", measured[group]["count_reject_fraction"]),
                                   ("mass", measured[group]["mass"]["reject_fraction"])):
                row[group+"_"+unit+"_lower"] = interval["lower"]
                row[group+"_"+unit+"_upper"] = interval["upper"]
        fills = []
        for choices in itertools.product((False, True), repeat=len(hidden)):
            rejected = known_rejects.union(oid for oid, to_reject in zip(hidden, choices) if to_reject)
            fills.append(direct_fractions(cohort, rejected, cfg.target_labels))
        completions += len(fills)
        for metric in fills[0]:
            actual = [fill[metric] for fill in fills]
            if not (math.isclose(row[metric+"_lower"], min(actual)) and
                    math.isclose(row[metric+"_upper"], max(actual))):
                raise RuntimeError(f"outlet bounds differ from enumeration for {hidden}, {metric}")
        rows.append(row)
    with new_output(args.output) as out:
        write_csv(out/"masks.csv", tuple(rows[0]), rows)
        write_json(out/"origin.json", dict(kind="synthetic", cohort=len(cohort), known_rejects=sorted(fixed_rejects),
                   masks=len(rows), binary_completions=completions, groups=["target","non_target"],
                   units=["object_count","incoming_mass_kg"], check="extrema verified by exhaustive completion"))
    print(args.output)


if __name__ == "__main__":
    main()
