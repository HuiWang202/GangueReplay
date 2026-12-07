"""Normalize the six numeric columns of the NIST MASS.DAT download (ASCII)."""
import argparse
import csv
from decimal import Decimal
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path, help="Official NIST MASS.DAT")
    parser.add_argument("output", type=Path, help="New CSV file")
    args = parser.parse_args()
    lines = args.original.read_text(encoding="ascii").splitlines()
    rows = []
    for source_line, line in enumerate(lines[25:], 25):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 6 or not all(Decimal(x).is_finite() for x in fields):
            raise ValueError(f"invalid measurement at zero-based source line {source_line}")
        rows.append((source_line, *fields))
    if not rows:
        raise ValueError("no measurements")
    with args.output.open("x", encoding="ascii", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(("source_line","date_year","standard_id","check_value","balance_id","residual_sd","design_id"))
        writer.writerows(rows)


if __name__ == "__main__":
    main()
