"""Evaluate paired v0.8.0 performance reports without a Fusion session."""

import argparse
import json
import math
import statistics
from fractions import Fraction
from pathlib import Path

PLATE_LIMITS = {"p50_ms": 1056.0, "p95_ms": 1300.0, "bridge_requests": 7}


def object_at(report, key, failures):
    value = report.get(key)
    if not isinstance(value, dict):
        failures.append(f"{key} must be an object")
        return {}
    return value


def number_at(report, key, failures, *, path="", minimum=0, integer=False):
    value = report.get(key)
    if integer:
        valid = type(value) is int
    else:
        try:
            valid = type(value) in (int, float) and math.isfinite(value)
        except OverflowError:
            valid = False
    if not valid or value < minimum:
        kind = "an integer" if integer else "a finite number"
        failures.append(f"{path}{key} must be {kind} >= {minimum}")
        return None
    return value


def check_reduction(before, after, percent, label, failures):
    if before is None or after is None:
        return
    if before == 0:
        failures.append(f"{label} needs a positive baseline to measure reduction")
        return
    # Counts can exceed float precision. Timings have decimal precision in JSON.
    baseline = Fraction(str(before)) if isinstance(before, float) else before
    current = Fraction(str(after)) if isinstance(after, float) else after
    if current * 100 > baseline * (100 - percent):
        failures.append(f"{label} reduction must be at least {percent}%")


def check_evidence(report, expected_attempts, failures, candidate, expected_bridge):
    if report.get("completed") is not True:
        failures.append("completed must confirm a finished benchmark")
    if report.get("versions") != ["0.6.0", candidate]:
        failures.append(
            f"versions must identify baseline 0.6.0 and candidate {candidate}"
        )
    if report.get("bridge") != expected_bridge:
        failures.append(f"bridge must identify version {expected_bridge}")
    fusion = report.get("fusion")
    if not isinstance(fusion, str) or not fusion.strip():
        failures.append("fusion version or fixture identifier is required")
    check_attempts(report, expected_attempts, failures)


def check_attempts(report, expected_attempts, failures):
    attempts = number_at(report, "attempts", failures, integer=True, minimum=1)
    if attempts is not None and attempts != expected_attempts:
        failures.append(
            f"attempts must match the {expected_attempts} measured operations"
        )
    failed = number_at(report, "failures", failures, integer=True)
    rate = number_at(report, "failure_rate", failures)
    if (failed is not None and failed != 0) or (rate is not None and rate != 0):
        failures.append("failures and failure_rate must be zero")


def plate_samples(rows, group, failures):
    times = []
    requests = []
    for index, row in enumerate(rows):
        path = f"samples.{group}[{index}]"
        if not isinstance(row, dict):
            failures.append(f"{path} must be an object")
            continue
        if row.get("failure"):
            failures.append(f"{path} reports a failed operation")
        ms = number_at(row, "ms", failures, path=f"{path}.", minimum=0.01)
        count = number_at(
            row, "bridge_requests", failures, path=f"{path}.", minimum=1, integer=True
        )
        number_at(
            row, "response_bytes", failures, path=f"{path}.", minimum=1, integer=True
        )
        if index and ms is not None:
            times.append(ms)
        if index and count is not None:
            requests.append(count)
    if max(0, len(rows) - 1) < 5:
        failures.append(f"{group} needs at least 5 warm samples")
    return times, requests


def gate_plate(report, candidate, expected_bridge):
    failures = []
    if report.get("excluded_first_pair") is not True:
        failures.append("excluded_first_pair must confirm a cold pair was excluded")
    if report.get("geometry_verified") is not True:
        failures.append("geometry_verified must confirm all plates were verified")
    groups = report.get("samples")
    if (
        not isinstance(groups, list)
        or len(groups) != 2
        or not all(isinstance(group, list) for group in groups)
    ):
        failures.append("samples must contain baseline and candidate sample arrays")
        return failures
    if len(groups[0]) != len(groups[1]):
        failures.append("baseline and candidate sample counts must match")
    check_evidence(report, sum(map(len, groups)), failures, candidate, expected_bridge)

    medians = {}
    for group, rows in zip(("baseline", "current"), groups, strict=True):
        times, requests = plate_samples(rows, group, failures)
        summary = object_at(report, group, failures)
        reported_median = number_at(summary, "ms", failures, path=f"{group}.")
        if times and len(times) == len(rows) - 1:
            medians[group] = statistics.median(times)
            if reported_median is not None and reported_median != medians[group]:
                failures.append(f"{group}.ms must match the warm sample median")
            if group == "current":
                p50 = medians[group]
                p95 = sorted(times)[(95 * len(times) + 99) // 100 - 1]
                for label, value in (("p50", p50), ("p95", p95)):
                    limit = PLATE_LIMITS[f"{label}_ms"]
                    if value > limit:
                        failures.append(f"warm {label} {value:.2f} ms > {limit:.2f} ms")
        if (
            group == "current"
            and requests
            and max(requests) > PLATE_LIMITS["bridge_requests"]
        ):
            failures.append(
                f"warm Bridge requests must be <= {PLATE_LIMITS['bridge_requests']}"
            )

    check_reduction(
        medians.get("baseline"),
        medians.get("current"),
        30,
        "warm plate median",
        failures,
    )
    return failures


def paired_counts(report, metrics, failures):
    if report.get("equivalent") is not True:
        failures.append(
            "equivalent must confirm matching baseline and candidate results"
        )
    return {
        group: {
            key: number_at(
                values, key, failures, path=f"{group}.", minimum=minimum, integer=True
            )
            for key, minimum in metrics.items()
        }
        for group in ("baseline", "current")
        for values in (object_at(report, group, failures),)
    }


def exact_count(counts, key, expected, failures):
    if counts[key] is not None and counts[key] != expected:
        failures.append(f"current.{key} must equal {expected}")


def gate_overview(report, candidate, expected_bridge):
    failures = []
    check_evidence(report, 2, failures, candidate, expected_bridge)
    if report.get("tokenizer") != "o200k_base":
        failures.append("Expected o200k_base response token counts")
    if report.get("compact_bridge") is not True:
        failures.append("Expected compact_bridge support")
    number_at(report, "components", failures, integer=True, minimum=1)
    number_at(report, "joints", failures, integer=True)
    counts = paired_counts(
        report,
        {
            "mcp_calls": 1,
            "bridge_requests": 1,
            "response_bytes": 1,
            "response_tokens": 1,
            "timeline_rows": 0,
            "repeated_timeline_rows": 0,
        },
        failures,
    )
    before, after = counts["baseline"], counts["current"]
    exact_count(after, "mcp_calls", 1, failures)
    exact_count(after, "bridge_requests", 1, failures)
    tokens = after["response_tokens"]
    if tokens is not None and tokens > 150:
        failures.append("current.response_tokens must be <= 150")
    exact_count(after, "repeated_timeline_rows", 0, failures)
    unique = []
    for group, values in counts.items():
        rows, repeated = values["timeline_rows"], values["repeated_timeline_rows"]
        if rows is not None and repeated is not None:
            if repeated > rows:
                failures.append(f"{group}.repeated_timeline_rows exceeds timeline_rows")
            unique.append(rows - repeated)
    if len(unique) == 2 and unique[0] != unique[1]:
        failures.append(
            "baseline and current must cover the same number of unique timeline rows"
        )
    for key, minimum in (
        ("mcp_calls", 50),
        ("response_tokens", 50),
        ("repeated_timeline_rows", 60),
    ):
        check_reduction(before[key], after[key], minimum, key, failures)
    return failures


def gate_snapshot(report, candidate, expected_bridge):
    failures = []
    check_evidence(report, 2, failures, candidate, expected_bridge)
    snapshot = (
        object_at(report, "snapshot", failures) if "snapshot" in report else report
    )
    if snapshot is not report:
        check_attempts(snapshot, 2, failures)
    elif report.get("snapshot_summary") is not True:
        failures.append("Expected snapshot_summary support")
    counts = paired_counts(
        snapshot,
        {"repeated_timeline_rows": 0, "repeated_parameter_rows": 0, "repeated_rows": 0},
        failures,
    )
    sizes = {
        key: number_at(snapshot, key, failures, integer=True)
        for key in ("timeline_count", "user_parameters", "model_parameters")
    }
    for group, values in counts.items():
        timeline = values["repeated_timeline_rows"]
        parameters = values["repeated_parameter_rows"]
        total = values["repeated_rows"]
        if None not in (timeline, parameters, total) and total != timeline + parameters:
            failures.append(
                f"{group}.repeated_rows must equal the sum of both repeated row counts"
            )
        # The collector observes at most two full responses per snapshot.
        if None not in sizes.values() and (
            (timeline is not None and timeline > sizes["timeline_count"])
            or (
                parameters is not None
                and parameters > sizes["user_parameters"] + sizes["model_parameters"]
            )
        ):
            failures.append(f"{group} repeats exceed the records in the snapshot")
    before, after = counts["baseline"], counts["current"]
    exact_count(after, "repeated_timeline_rows", 0, failures)
    exact_count(after, "repeated_parameter_rows", 0, failures)
    check_reduction(
        before["repeated_rows"], after["repeated_rows"], 60, "repeated_rows", failures
    )
    return failures


def evaluate(report, scenario, candidate="0.8.0", expected_bridge=None):
    gates = {"plates": gate_plate, "overview": gate_overview, "snapshot": gate_snapshot}
    if scenario not in gates:
        raise ValueError("scenario must be plates, overview or snapshot")
    failures = (
        gates[scenario](report, candidate, expected_bridge or candidate)
        if isinstance(report, dict)
        else ["report must be a JSON object"]
    )
    return {"passed": not failures, "failures": failures, "scenario": scenario}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument(
        "--scenario", choices=("plates", "overview", "snapshot"), required=True
    )
    parser.add_argument(
        "--current",
        action="store_true",
        help="Check the current checkout instead of the frozen v0.8.0 archive",
    )
    parser.add_argument(
        "--bridge-version",
        choices=["0.8.0"],
        help="Require a specific compatibility Bridge with --current",
    )
    args = parser.parse_args()
    if args.bridge_version and not args.current:
        parser.error("Use --current for mixed-version compatibility checks")
    candidate = "0.8.0"
    if args.current:
        from fusion_mcp import __version__

        candidate = __version__
    try:
        report = json.loads(args.report.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        result = {
            "passed": False,
            "failures": [f"could not read paired benchmark JSON: {exc}"],
            "scenario": args.scenario,
        }
    else:
        result = evaluate(report, args.scenario, candidate, args.bridge_version)
    print(json.dumps(result, indent=2), flush=True)
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
