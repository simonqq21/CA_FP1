#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Batch profit-score evaluator for FP1.

Flow:
1. Read fp1_submission_status.csv
2. Read compare_summary.csv
3. Only groups with:
   - Submitted == O
   - NamingError == X   (i.e. no naming error)
   - compare_summary status == PASS
   are eligible for profit-score evaluation.
4. For each eligible group, call TA_eval_profit.py with --json
5. Write one merged CSV summary to outcome/
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


DEFAULT_FP1_ROOT = Path("/workspace/FP1")
DEFAULT_OUTCOME_ROOT = DEFAULT_FP1_ROOT / "outcome"
DEFAULT_SUBMISSION_ROOT = DEFAULT_FP1_ROOT / "submission_example"
DEFAULT_STATUS_CSV = DEFAULT_OUTCOME_ROOT / "fp1_submission_status.csv"
DEFAULT_COMPARE_CSV = DEFAULT_OUTCOME_ROOT / "compare_summary.csv"
DEFAULT_OUTPUT_CSV = DEFAULT_OUTCOME_ROOT / "fp1_profit_summary.csv"

DEFAULT_EVAL_SCRIPT = Path("/workspace/TA/TA_eval_profit.py")
DEFAULT_BASELINE_CONFIG = Path("/workspace/SystemC/include/baseline_hw.h")
DEFAULT_BASELINE_CYCLES = 146406.0

DEFAULT_SIM_LOG_NAME = "sim.log"


def natural_sort_key(text: str):
    parts = re.split(r"(\d+)", text)
    key = []
    for p in parts:
        key.append(int(p) if p.isdigit() else p)
    return key


def read_csv_by_group(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"[ERROR] CSV not found: {path}")

    rows: dict[str, dict[str, str]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError(f"[ERROR] CSV has no header: {path}")

        for raw_row in reader:
            row = {str(k).strip(): ("" if v is None else str(v).strip())
                   for k, v in raw_row.items()}
            group = row.get("Group", "") or row.get("group", "")
            if not group:
                continue
            rows[group] = row
    return rows


def ox_token(value: str) -> str:
    v = value.strip().upper()
    if v in {"O", "Y", "YES", "TRUE", "1", "PASS"}:
        return "YES"
    if v in {"X", "N", "NO", "FALSE", "0", "FAIL", ""}:
        return "NO"
    return "UNKNOWN"


def submitted_ok(value: str) -> bool:
    return ox_token(value) == "YES"


def naming_ok(value: str) -> bool:
    # NamingError == X means no naming error.
    return ox_token(value) == "NO"


def function_ok(compare_status: str) -> bool:
    return compare_status.strip().upper() == "PASS"


def extract_group_suffix(group: str) -> str:
    m = re.search(r"(G\d+)$", group)
    if not m:
        raise ValueError(
            f"[ERROR] cannot parse group suffix from group name: {group}")
    return m.group(1)


def resolve_student_hw_path(submission_root: Path, group: str) -> Path:
    group_dir = submission_root / group
    suffix = extract_group_suffix(group)

    preferred = group_dir / f"student_hw_{suffix}.h"
    if preferred.exists():
        return preferred

    candidates = sorted(group_dir.glob("student_hw*.h"),
                        key=lambda p: natural_sort_key(p.name))
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        raise FileNotFoundError(
            f"[ERROR] multiple student_hw*.h files found for {group}; cannot choose uniquely."
        )
    raise FileNotFoundError(
        f"[ERROR] student hw header not found for {group}: {preferred}")


def resolve_candidate_log_path(outcome_root: Path, group: str, sim_log_name: str) -> Path:
    path = outcome_root / group / sim_log_name
    if not path.exists():
        raise FileNotFoundError(
            f"[ERROR] sim log not found for {group}: {path}")
    return path


def add_common_eval_args(cmd: list[str], args: argparse.Namespace) -> None:
    cmd += ["--power-budget", str(args.power_budget)]
    cmd += ["--perf-weight", str(args.perf_weight)]
    cmd += ["--cost-weight", str(args.cost_weight)]
    cmd += ["--area-weight", str(args.area_weight)]
    cmd += ["--sram-bw-weight", str(args.sram_bw_weight)]
    cmd += ["--noc-weight", str(args.noc_weight)]
    cmd += ["--dram-weight", str(args.dram_weight)]
    cmd += ["--power-weight", str(args.power_weight)]
    cmd += ["--noc-cost-exponent", str(args.noc_cost_exponent)]
    cmd += ["--saving-bonus-weight", str(args.saving_bonus_weight)]
    cmd += ["--saving-gate-floor", str(args.saving_gate_floor)]
    cmd += ["--saving-gate-full", str(args.saving_gate_full)]

    if args.cycles_regex:
        cmd += ["--cycles-regex", args.cycles_regex]
    if args.perf_already_throttled:
        cmd += ["--perf-already-throttled"]


def run_eval_for_group(
    group: str,
    student_hw_path: Path,
    candidate_log_path: Path,
    args: argparse.Namespace,
) -> dict[str, Any]:
    cmd = [
        sys.executable,
        str(args.eval_script),
        "--baseline-config",
        str(args.baseline_config),
        "--student-config",
        str(student_hw_path),
        "--candidate-log",
        str(candidate_log_path),
        "--json",
    ]

    if args.baseline_cycles is not None:
        cmd += ["--baseline-cycles", str(args.baseline_cycles)]
    else:
        cmd += ["--baseline-log", str(args.baseline_log)]

    add_common_eval_args(cmd, args)

    proc = subprocess.run(cmd, capture_output=True, text=True)

    if proc.returncode != 0:
        stderr = proc.stderr.strip()
        stdout = proc.stdout.strip()
        raise RuntimeError(
            f"TA_eval_profit.py failed for {group}. "
            f"returncode={proc.returncode}. "
            f"stdout={stdout} stderr={stderr}"
        )

    stdout = proc.stdout.strip()
    try:
        return json.loads(stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(
            f"TA_eval_profit.py output is not valid JSON for {group}: {e}. Output: {stdout}"
        ) from e


def validate_baseline_args(args: argparse.Namespace) -> None:
    if args.baseline_cycles is None and args.baseline_log is None:
        raise ValueError(
            "Please provide either --baseline-cycles or --baseline-log.")

    # If baseline_log is provided, let it override baseline_cycles.
    if args.baseline_log is not None:
        args.baseline_cycles = None


def build_argparser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Batch FP1 evaluator: naming -> function -> profit score -> merged CSV summary."
    )

    parser.add_argument("--status-csv", type=Path, default=DEFAULT_STATUS_CSV)
    parser.add_argument("--compare-csv", type=Path,
                        default=DEFAULT_COMPARE_CSV)
    parser.add_argument("--submission-root", type=Path,
                        default=DEFAULT_SUBMISSION_ROOT)
    parser.add_argument("--outcome-root", type=Path,
                        default=DEFAULT_OUTCOME_ROOT)
    parser.add_argument("--output-csv", type=Path, default=DEFAULT_OUTPUT_CSV)
    parser.add_argument("--sim-log-name", type=str,
                        default=DEFAULT_SIM_LOG_NAME)

    parser.add_argument("--eval-script", type=Path,
                        default=DEFAULT_EVAL_SCRIPT)
    parser.add_argument("--baseline-config", type=Path,
                        default=DEFAULT_BASELINE_CONFIG)
    parser.add_argument("--baseline-cycles", type=float,
                        default=DEFAULT_BASELINE_CYCLES)
    parser.add_argument("--baseline-log", type=Path, default=None)
    parser.add_argument("--cycles-regex", type=str, default=None)

    # Forwarded scoring knobs. Keep defaults identical to TA_eval_profit.py.
    parser.add_argument("--power-budget", type=float, default=1.50)
    parser.add_argument("--perf-weight", type=float, default=100.0)
    parser.add_argument("--cost-weight", type=float, default=45.0)
    parser.add_argument("--area-weight", type=float, default=0.50)
    parser.add_argument("--sram-bw-weight", type=float, default=0.05)
    parser.add_argument("--noc-weight", type=float, default=0.05)
    parser.add_argument("--dram-weight", type=float, default=0.25)
    parser.add_argument("--power-weight", type=float, default=0.15)
    parser.add_argument("--noc-cost-exponent", type=float, default=1.35)
    parser.add_argument("--saving-bonus-weight", type=float, default=0.40)
    parser.add_argument("--saving-gate-floor", type=float, default=0.90)
    parser.add_argument("--saving-gate-full", type=float, default=1.00)
    parser.add_argument("--perf-already-throttled", action="store_true")

    return parser


CSV_FIELDS = [
    "group",
    "submitted_raw",
    "submitted_ok",
    "naming_error_raw",
    "naming_ok",
    "compare_status",
    "function_ok",
    "eligible_for_profit",
    "eval_status",
    "reason",
    "student_hw_path",
    "candidate_log_path",
    "compare_report_path",
    "student_bin_path",
    "ref_argmax",
    "student_argmax",
    "argmax_match",
    "max_abs_diff",
    "mean_abs_diff",
    "baseline_total_cycles",
    "candidate_total_cycles",
    "raw_perf_ratio",
    "Performance_scale",
    "system_power_multiplier",
    "clock_scale_after_throttle",
    "silicon_area_multiplier",
    "sram_bw_cost_multiplier",
    "noc_cost_multiplier",
    "dram_cost_multiplier",
    "power_delivery_cost_multiplier",
    "total_hardware_cost_multiplier",
    "extra_cost_ratio",
    "grading_cost_penalty_ratio",
    "cost_saving_gate",
    "grading_cost_saving_bonus_ratio",
    "grading_cost_adjustment_ratio",
    "profit_score",
]


def blank_row(group: str) -> dict[str, Any]:
    row = {field: "" for field in CSV_FIELDS}
    row["group"] = group
    return row


def main() -> int:
    args = build_argparser().parse_args()
    validate_baseline_args(args)

    status_rows = read_csv_by_group(args.status_csv)
    compare_rows = read_csv_by_group(args.compare_csv)

    all_groups = sorted(set(status_rows.keys()) | set(
        compare_rows.keys()), key=natural_sort_key)
    if not all_groups:
        print("[ERROR] no groups found in status/compare CSV")
        return 2

    output_rows: list[dict[str, Any]] = []
    eligible_count = 0
    eval_ok_count = 0

    for group in all_groups:
        status_row = status_rows.get(group, {})
        compare_row = compare_rows.get(group, {})
        row = blank_row(group)

        row["submitted_raw"] = status_row.get(
            "Submitted", status_row.get("submitted", ""))
        row["naming_error_raw"] = status_row.get(
            "NamingError", status_row.get("namingerror", ""))
        row["compare_status"] = compare_row.get(
            "status", compare_row.get("Status", ""))
        row["compare_report_path"] = compare_row.get("report_path", "")
        row["student_bin_path"] = compare_row.get("student_bin_path", "")
        row["ref_argmax"] = compare_row.get("ref_argmax", "")
        row["student_argmax"] = compare_row.get("student_argmax", "")
        row["argmax_match"] = compare_row.get("argmax_match", "")
        row["max_abs_diff"] = compare_row.get("max_abs_diff", "")
        row["mean_abs_diff"] = compare_row.get("mean_abs_diff", "")

        row["submitted_ok"] = submitted_ok(str(row["submitted_raw"]))
        row["naming_ok"] = naming_ok(str(row["naming_error_raw"]))
        row["function_ok"] = function_ok(str(row["compare_status"]))

        eligible = bool(row["submitted_ok"]
                        and row["naming_ok"] and row["function_ok"])
        row["eligible_for_profit"] = eligible

        if not eligible:
            reasons = []
            if not row["submitted_ok"]:
                reasons.append("not submitted")
            if not row["naming_ok"]:
                reasons.append("naming not qualified")
            if not row["function_ok"]:
                reasons.append("function compare not PASS")
            row["eval_status"] = "SKIPPED"
            row["reason"] = "; ".join(reasons) if reasons else "not eligible"
            output_rows.append(row)
            print(f"[SKIP] {group} -> {row['reason']}")
            continue

        eligible_count += 1

        try:
            student_hw_path = resolve_student_hw_path(
                args.submission_root, group)
            candidate_log_path = resolve_candidate_log_path(
                args.outcome_root, group, args.sim_log_name)
            row["student_hw_path"] = str(student_hw_path)
            row["candidate_log_path"] = str(candidate_log_path)

            result = run_eval_for_group(
                group, student_hw_path, candidate_log_path, args)

            row["eval_status"] = "OK"
            row["reason"] = "N/A"
            row["baseline_total_cycles"] = result.get(
                "baseline_total_cycles", "")
            row["candidate_total_cycles"] = result.get(
                "candidate_total_cycles", "")
            row["raw_perf_ratio"] = result.get("raw_perf_ratio", "")
            row["Performance_scale"] = result.get(
                "Performance_scale", result.get("revenue_scale", ""))
            row["system_power_multiplier"] = result.get(
                "system_power_multiplier", "")
            row["clock_scale_after_throttle"] = result.get(
                "clock_scale_after_throttle", "")
            row["silicon_area_multiplier"] = result.get(
                "silicon_area_multiplier", "")
            row["sram_bw_cost_multiplier"] = result.get(
                "sram_bw_cost_multiplier", "")
            row["noc_cost_multiplier"] = result.get("noc_cost_multiplier", "")
            row["dram_cost_multiplier"] = result.get(
                "dram_cost_multiplier", "")
            row["power_delivery_cost_multiplier"] = result.get(
                "power_delivery_cost_multiplier", "")
            row["total_hardware_cost_multiplier"] = result.get(
                "total_hardware_cost_multiplier", "")
            row["extra_cost_ratio"] = result.get("extra_cost_ratio", "")
            row["grading_cost_penalty_ratio"] = result.get(
                "grading_cost_penalty_ratio", "")
            row["cost_saving_gate"] = result.get("cost_saving_gate", "")
            row["grading_cost_saving_bonus_ratio"] = result.get(
                "grading_cost_saving_bonus_ratio", "")
            row["grading_cost_adjustment_ratio"] = result.get(
                "grading_cost_adjustment_ratio", "")
            row["profit_score"] = result.get("profit_score", "")

            eval_ok_count += 1
            print(
                f"[OK] {group} -> profit_score={row['profit_score']} "
                f"cost={row['total_hardware_cost_multiplier']}"
            )

        except Exception as e:
            row["eval_status"] = "ERROR"
            row["reason"] = str(e)
            print(f"[ERROR] {group} -> {e}")

        output_rows.append(row)

    args.output_csv.parent.mkdir(parents=True, exist_ok=True)
    with args.output_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in output_rows:
            writer.writerow(row)

    print("")
    print(f"[INFO] output csv written to: {args.output_csv}")
    print(f"[INFO] total groups           : {len(all_groups)}")
    print(f"[INFO] eligible groups        : {eligible_count}")
    print(f"[INFO] eval success groups    : {eval_ok_count}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
