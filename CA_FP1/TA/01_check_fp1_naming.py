#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import List, Set


def expected_files(group_id: int) -> Set[str]:
    gid = f"G{group_id:02d}"
    return {
        f"core_0_{gid}.csv",
        f"core_1_{gid}.csv",
        f"core_2_{gid}.csv",
        f"core_3_{gid}.csv",
        f"mlp_dram_map_{gid}.json",
        f"mlp_weights_{gid}.bin",
        f"student_hw_{gid}.h",
    }


def find_unexpected_entries(group_dir: Path, expected: Set[str]) -> List[str]:
    unexpected: List[str] = []
    for item in group_dir.iterdir():
        # Ignore hidden files like .DS_Store / editor temp files if desired.
        if item.name.startswith('.'):
            continue
        if item.name not in expected:
            unexpected.append(item.name)
    return sorted(unexpected)


def check_group(submission_dir: Path, group_id: int) -> dict:
    gid = f"G{group_id:02d}"
    group_name = f"CA_FP1_{gid}"
    group_dir = submission_dir / group_name

    result = {
        "Group": group_name,
        "Submitted": "X",
        "NamingError": "X",
        "Detail": "No submission folder",
    }

    if not group_dir.exists():
        return result

    if not group_dir.is_dir():
        result["Submitted"] = "O"
        result["NamingError"] = "O"
        result["Detail"] = "Expected a directory, but found a non-directory item"
        return result

    result["Submitted"] = "O"
    expected = expected_files(group_id)
    actual = {p.name for p in group_dir.iterdir() if not p.name.startswith('.')}

    missing = sorted(expected - actual)
    unexpected = find_unexpected_entries(group_dir, expected)

    issues: List[str] = []
    if missing:
        issues.append("Missing: " + ", ".join(missing))
    if unexpected:
        issues.append("Unexpected: " + ", ".join(unexpected))

    if issues:
        result["NamingError"] = "O"
        result["Detail"] = " | ".join(issues)
    else:
        result["NamingError"] = "X"
        result["Detail"] = "OK"

    return result


def find_unmatched_submission_dirs(submission_dir: Path, num_groups: int) -> List[str]:
    expected_dirs = {f"CA_FP1_G{i:02d}" for i in range(1, num_groups + 1)}
    unmatched: List[str] = []

    if not submission_dir.exists() or not submission_dir.is_dir():
        return unmatched

    for item in submission_dir.iterdir():
        if item.name.startswith('.'):
            continue
        if item.is_dir() and item.name not in expected_dirs:
            unmatched.append(item.name)

    return sorted(unmatched)


def write_summary_csv(rows: List[dict], output_csv: Path) -> None:
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Group", "Submitted", "NamingError"])
        for row in rows:
            writer.writerow(
                [row["Group"], row["Submitted"], row["NamingError"]])


def write_detail_csv(rows: List[dict], detail_csv: Path) -> None:
    detail_csv.parent.mkdir(parents=True, exist_ok=True)
    with detail_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Group", "Submitted", "NamingError", "Detail"])
        for row in rows:
            writer.writerow([
                row["Group"],
                row["Submitted"],
                row["NamingError"],
                row["Detail"],
            ])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check FP1 submission folders for missing submissions and naming errors."
    )
    parser.add_argument(
        "num_groups",
        type=int,
        help="Total number of groups for this FP1 run (example: 20)",
    )
    parser.add_argument(
        "--submission-dir",
        type=Path,
        default=Path("/workspace/FP1/submission_example"),
        help="Submission root directory",
    )
    parser.add_argument(
        "--output-csv",
        type=Path,
        default=Path(
            "/workspace/FP1/outcome/fp1_submission_status.csv"),
        help="Output summary CSV path",
    )
    parser.add_argument(
        "--detail-csv",
        type=Path,
        default=Path(
            "/workspace/FP1/outcome/fp1_submission_status_detail.csv"),
        help="Output detail CSV path",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if args.num_groups <= 0:
        raise SystemExit("num_groups must be a positive integer")

    submission_dir: Path = args.submission_dir
    output_csv: Path = args.output_csv
    detail_csv: Path = args.detail_csv

    rows = [check_group(submission_dir, gid)
            for gid in range(1, args.num_groups + 1)]

    write_summary_csv(rows, output_csv)
    write_detail_csv(rows, detail_csv)

    submitted_count = sum(1 for r in rows if r["Submitted"] == "O")
    naming_error_count = sum(1 for r in rows if r["NamingError"] == "O")
    missing_count = args.num_groups - submitted_count

    print("=== FP1 Submission Check Finished ===")
    print(f"Submission directory : {submission_dir}")
    print(f"Total groups         : {args.num_groups}")
    print(f"Submitted            : {submitted_count}")
    print(f"Not submitted        : {missing_count}")
    print(f"Naming errors        : {naming_error_count}")
    print(f"Summary CSV          : {output_csv}")
    print(f"Detail CSV           : {detail_csv}")

    unmatched_dirs = find_unmatched_submission_dirs(
        submission_dir, args.num_groups)
    if unmatched_dirs:
        print(
            "\n[Warning] Found directories under submission/ that do not match expected group names:")
        for name in unmatched_dirs:
            print(f"  - {name}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
