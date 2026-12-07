"""Print pooled counts from the paired benchmark CSV; requires the standard library."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path


def main():
    p = argparse.ArgumentParser()
    p.add_argument("paired_csv", type=Path)
    args = p.parse_args()
    totals = defaultdict(lambda: [0,0,0])
    with args.paired_csv.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            counts = totals[(row["regime"],row.get("association_method","greedy"),row["policy"])]
            for j,name in enumerate(("reference_targets","reservations","recovered_targets")):
                counts[j] += int(row[name])
    print("regime,association_method,policy,reference_targets,reservations,recovered_targets,recovery_percent")
    for (regime,method,policy),(n,picks,found) in sorted(totals.items()):
        percent = f"{100*found/n:.2f}" if n else ""
        print(f"{regime},{method},{policy},{n},{picks},{found},{percent}")


if __name__ == "__main__":
    main()
