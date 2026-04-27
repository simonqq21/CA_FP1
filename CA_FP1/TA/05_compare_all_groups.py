#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Compare all group output_tensor.bin files against the reference_output.bin.

Reference:
    /workspace/SystemC/TA/FP1/pattern/reference_output.bin

Student outputs:
    /workspace/FP1/outcome/CA_FP1_GXX/output_tensor.bin

For each group:
    write compare report to
    /workspace/FP1/outcome/CA_FP1_GXX/compare_report.txt

Also write one summary CSV to:
    /workspace/FP1/outcome/compare_summary.csv
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

import numpy as np


DEFAULT_REF_BIN = Path(
    "/workspace/TA/pattern/reference_output.bin")
DEFAULT_OUTCOME_ROOT = Path("/workspace/FP1/outcome")
DEFAULT_STUDENT_BIN_NAME = "output_tensor.bin"
DEFAULT_REPORT_NAME = "compare_report.txt"
DEFAULT_SUMMARY_NAME = "compare_summary.csv"
NUM_CLASSES = 10


def natural_sort_key(path: Path):
    parts = re.split(r"(\d+)", path.name)
    key = []
    for p in parts:
        if p.isdigit():
            key.append(int(p))
        else:
            key.append(p)
    return key


def read_vec(path: Path, dim: int = NUM_CLASSES) -> np.ndarray:
    if not path.exists():
        raise FileNotFoundError(f"[ERROR] file not found: {path}")

    arr = np.fromfile(path, dtype="<f4")

    if arr.size < dim:
        raise ValueError(
            f"[ERROR] {path} only has {arr.size} FP32 values, expected at least {dim}."
        )

    return arr[:dim].astype(np.float64, copy=False)


def build_report(
    group_name: str,
    ref_path: Path,
    stu_path: Path,
    ref: np.ndarray,
    stu: np.ndarray,
    atol: float,
    rtol: float,
) -> tuple[str, dict]:
    diff = stu - ref
    abs_diff = np.abs(diff)
    close_mask = np.isclose(stu, ref, atol=atol, rtol=rtol)

    ref_pred = int(np.argmax(ref))
    stu_pred = int(np.argmax(stu))
    allclose_pass = bool(np.all(close_mask))
    argmax_match = ref_pred == stu_pred
    final_pass = allclose_pass

    lines = []
    lines.append("=== MNIST Numeric Compare Report ===")
    lines.append(f"group           : {group_name}")
    lines.append(f"reference file  : {ref_path}")
    lines.append(f"student file    : {stu_path}")
    lines.append(f"ref argmax      : {ref_pred}")
    lines.append(f"student argmax  : {stu_pred}")
    lines.append(f"argmax match    : {argmax_match}")
    lines.append(f"atol            : {atol}")
    lines.append(f"rtol            : {rtol}")
    lines.append(f"max abs diff    : {float(abs_diff.max()):.10e}")
    lines.append(f"mean abs diff   : {float(abs_diff.mean()):.10e}")
    lines.append(f"allclose pass   : {allclose_pass}")
    lines.append(f"final result    : {'PASS' if final_pass else 'FAIL'}")
    lines.append("")
    lines.append(
        "class | reference       | student         | abs diff        | pass")
    lines.append(
        "------|-----------------|-----------------|-----------------|------")

    for i in range(NUM_CLASSES):
        lines.append(
            f"{i:>5} | {ref[i]:>15.10f} | {stu[i]:>15.10f} | {abs_diff[i]:>15.10e} | {str(bool(close_mask[i]))}"
        )

    stats = {
        "group": group_name,
        "status": "PASS" if final_pass else "FAIL",
        "ref_argmax": ref_pred,
        "student_argmax": stu_pred,
        "argmax_match": argmax_match,
        "max_abs_diff": float(abs_diff.max()),
        "mean_abs_diff": float(abs_diff.mean()),
        "report_name": DEFAULT_REPORT_NAME,
    }

    return "\n".join(lines) + "\n", stats


def build_error_report(group_name: str, ref_path: Path, stu_path: Path, reason: str) -> str:
    lines = []
    lines.append("=== MNIST Numeric Compare Report ===")
    lines.append(f"group           : {group_name}")
    lines.append(f"reference file  : {ref_path}")
    lines.append(f"student file    : {stu_path}")
    lines.append("final result    : FAIL")
    lines.append(f"reason          : {reason}")
    lines.append("")
    return "\n".join(lines)


def find_group_dirs(outcome_root: Path) -> list[Path]:
    if not outcome_root.exists():
        raise FileNotFoundError(
            f"[ERROR] outcome root not found: {outcome_root}")

    group_dirs = [p for p in outcome_root.iterdir() if p.is_dir()]
    group_dirs.sort(key=natural_sort_key)
    return group_dirs


def write_summary_csv(summary_path: Path, rows: list[dict]) -> None:
    fieldnames = [
        "group",
        "status",
        "ref_argmax",
        "student_argmax",
        "argmax_match",
        "max_abs_diff",
        "mean_abs_diff",
        "report_path",
        "student_bin_path",
    ]

    with summary_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ref_bin", type=Path, default=DEFAULT_REF_BIN)
    parser.add_argument("--outcome_root", type=Path,
                        default=DEFAULT_OUTCOME_ROOT)
    parser.add_argument("--student_bin_name", type=str,
                        default=DEFAULT_STUDENT_BIN_NAME)
    parser.add_argument("--report_name", type=str, default=DEFAULT_REPORT_NAME)
    parser.add_argument("--summary_name", type=str,
                        default=DEFAULT_SUMMARY_NAME)
    parser.add_argument("--atol", type=float, default=1e-8)
    parser.add_argument("--rtol", type=float, default=1e-8)
    args = parser.parse_args()

    ref = read_vec(args.ref_bin)
    group_dirs = find_group_dirs(args.outcome_root)

    if not group_dirs:
        print(f"[ERROR] no group directories found under: {args.outcome_root}")
        return 2

    summary_rows = []
    has_fail = False

    for group_dir in group_dirs:
        group_name = group_dir.name
        stu_path = group_dir / args.student_bin_name
        report_path = group_dir / args.report_name

        if not stu_path.exists():
            has_fail = True
            report = build_error_report(
                group_name=group_name,
                ref_path=args.ref_bin,
                stu_path=stu_path,
                reason="student output_tensor.bin not found",
            )
            report_path.write_text(report, encoding="utf-8")

            print(f"[FAIL] {group_name} -> missing {args.student_bin_name}")

            summary_rows.append(
                {
                    "group": group_name,
                    "status": "FAIL",
                    "ref_argmax": "",
                    "student_argmax": "",
                    "argmax_match": "",
                    "max_abs_diff": "",
                    "mean_abs_diff": "",
                    "report_path": str(report_path),
                    "student_bin_path": str(stu_path),
                }
            )
            continue

        try:
            stu = read_vec(stu_path)
            report, stats = build_report(
                group_name=group_name,
                ref_path=args.ref_bin,
                stu_path=stu_path,
                ref=ref,
                stu=stu,
                atol=args.atol,
                rtol=args.rtol,
            )
            report_path.write_text(report, encoding="utf-8")

            if stats["status"] != "PASS":
                has_fail = True

            print(
                f"[{stats['status']}] {group_name} "
                f"(ref argmax={stats['ref_argmax']}, student argmax={stats['student_argmax']}, "
                f"max abs diff={stats['max_abs_diff']:.10e})"
            )

            summary_rows.append(
                {
                    "group": group_name,
                    "status": stats["status"],
                    "ref_argmax": stats["ref_argmax"],
                    "student_argmax": stats["student_argmax"],
                    "argmax_match": stats["argmax_match"],
                    "max_abs_diff": f"{stats['max_abs_diff']:.10e}",
                    "mean_abs_diff": f"{stats['mean_abs_diff']:.10e}",
                    "report_path": str(report_path),
                    "student_bin_path": str(stu_path),
                }
            )

        except Exception as e:
            has_fail = True
            report = build_error_report(
                group_name=group_name,
                ref_path=args.ref_bin,
                stu_path=stu_path,
                reason=str(e),
            )
            report_path.write_text(report, encoding="utf-8")

            print(f"[FAIL] {group_name} -> {e}")

            summary_rows.append(
                {
                    "group": group_name,
                    "status": "FAIL",
                    "ref_argmax": "",
                    "student_argmax": "",
                    "argmax_match": "",
                    "max_abs_diff": "",
                    "mean_abs_diff": "",
                    "report_path": str(report_path),
                    "student_bin_path": str(stu_path),
                }
            )

    summary_path = args.outcome_root / args.summary_name
    write_summary_csv(summary_path, summary_rows)

    print("")
    print(f"[INFO] summary written to: {summary_path}")
    print(f"[INFO] per-group report name: {args.report_name}")

    return 2 if has_fail else 0


if __name__ == "__main__":
    sys.exit(main())
