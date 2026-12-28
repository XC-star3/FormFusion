"""Gate v0.8.0 mounting plate rebuilds against 20 independent parameter edits."""

import argparse
import asyncio
import json
import math
import sys
import uuid
from collections import Counter
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path

from fusion_mcp import __version__
from fusion_mcp.config import ROOT

if __package__:
    from .live import client, invoke
else:
    from live import client, invoke

ARCHIVE_VERSION = "0.8.0"
RATE_LIMIT = 0.95
TRIAL_VALUES = {
    "plate_length": (90, 105, 135, 150, 175),
    "plate_width": (55, 65, 90, 105, 120),
    "plate_thickness": (4, 6, 10, 12, 16),
    "hole_diameter": (3, 4, 5, 7, 9),
}
CHECKS = (
    "value",
    "dependent_parameters",
    "healthy",
    "constrained",
    "body_count",
    "size",
)


def plate_job():
    return {
        **json.loads(
            (ROOT / "skills/fusion-design/examples/mounting-plate.json").read_text(
                encoding="utf-8"
            )
        ),
        "strict": True,
    }


def expected_geometry(parameters):
    length, width, thickness = (
        parameters[key] for key in ("plate_length", "plate_width", "plate_thickness")
    )
    radius = parameters["corner_radius"]
    diameter = parameters["hole_diameter"]
    area = (
        length * width - (4 - math.pi) * radius**2 - 4 * math.pi * (diameter / 2) ** 2
    )
    return {"size_mm": [length, width, thickness], "volume_mm3": area * thickness}


def trial_groups(job):
    cases = [
        {
            "parameter": parameter,
            "value_mm": value,
            "expected_size_mm": expected_geometry(
                {**job["parameters"], parameter: value}
            )["size_mm"],
        }
        for values in zip(*TRIAL_VALUES.values(), strict=True)
        for parameter, value in zip(TRIAL_VALUES, values, strict=True)
    ]
    return [cases[:10], cases[10:]]


def close(actual, expected):
    try:
        return type(actual) in (int, float) and math.isclose(
            actual, expected, rel_tol=1e-6, abs_tol=1e-5
        )
    except OverflowError:
        return False


def measurement_checks(actual, expected):
    actual = actual if isinstance(actual, dict) else {}
    validation = actual.get("validation")
    validation = validation if isinstance(validation, dict) else {}
    size = actual.get("size_mm")
    return {
        "single_body": type(actual.get("body_count")) is int
        and actual["body_count"] == 1,
        "healthy": validation.get("healthy") is True,
        "fully_constrained": validation.get("fully_constrained") is True,
        "size": isinstance(size, list)
        and len(size) == 3
        and all(close(a, b) for a, b in zip(size, expected["size_mm"], strict=True)),
        "volume": close(actual.get("volume_mm3"), expected["volume_mm3"]),
    }


def evaluate_group(group, expected_cases, job):
    failures = []
    result = group.get("result")
    result = result if isinstance(result, dict) else {}
    rows = result.get("cases", [])
    if result.get("state") not in ("completed", "partial"):
        failures.append(f"Unexpected run state: {result.get('state')}")
    if not isinstance(rows, list) or len(rows) != len(expected_cases):
        failures.append(f"Expected exactly {len(expected_cases)} case results")
        rows = rows if isinstance(rows, list) else []

    before = group.get("open_before")
    after = group.get("open_after")
    doc = result.get("document_id")
    document_ids = (before, after)
    valid_lists = all(
        isinstance(ids, list) and all(isinstance(value, str) and value for value in ids)
        for ids in document_ids
    )
    if (
        not isinstance(doc, str)
        or not doc
        or not valid_lists
        or not doc.startswith("bridge:")
        or len(doc.split(":", 2)) != 3
        or not doc.split(":", 2)[1]
        # Linked designs may expose several occurrences with identical IDs.
        # Require one fresh creation ID and exact multiplicity for every old ID.
        or any(old.split(":", 2)[:2] == doc.split(":", 2)[:2] for old in before)
        or Counter(after) != Counter([*before, doc])
    ):
        failures.append("Could not verify isolation in one new test document")

    baseline = expected_geometry(job["parameters"])
    samples = []
    for index, case in enumerate(expected_cases):
        row = rows[index] if index < len(rows) else None
        row = row if isinstance(row, dict) else {}
        parameter = case["parameter"]
        value = case["value_mm"]
        matches = row.get("parameter") == parameter and row.get("value_mm") == value
        if not matches:
            failures.append(f"Case {index + 1} does not match {parameter}={value} mm")
        baseline_checks = measurement_checks(row.get("baseline"), baseline)
        if not all(baseline_checks.values()):
            failures.append(f"Case {index + 1} has an invalid baseline")
        restored = row.get("restored") is True
        if not restored:
            failures.append(f"Case {index + 1} has no verified restoration")
        core_checks = row.get("checks")
        core_passed = row.get("passed")
        checks_passed = isinstance(core_checks, dict) and all(
            core_checks.get(check) is True for check in CHECKS
        )
        if type(core_passed) is not bool:
            failures.append(f"Case {index + 1} has no known outcome")
        if core_passed is True and not checks_passed:
            failures.append(
                f"Case {index + 1} lacks passing checks for the reported outcome"
            )
        expected = expected_geometry({**job["parameters"], parameter: value})
        measured = measurement_checks(row.get("changed"), expected)
        samples.append(
            {
                "parameter": parameter,
                "value_mm": value,
                "expected": expected,
                "baseline_checks": baseline_checks,
                "measurement_checks": measured,
                "restored": restored,
                "passed": matches
                and restored
                and core_passed is True
                and checks_passed
                and all(baseline_checks.values())
                and all(measured.values()),
            }
        )
    known_failed = any(
        isinstance(row, dict) and row.get("passed") is False for row in rows
    )
    if (
        result.get("state") == "partial" and (not known_failed or result.get("error"))
    ) or (result.get("state") == "completed" and known_failed):
        failures.append("Run state does not agree with the reported case outcomes")
    if group.get("error"):
        failures.append(group["error"])
    return {"samples": samples, "failures": failures}


def bridge_ready(bridge, candidate):
    return (
        isinstance(bridge, dict)
        and bridge.get("bridge_version") == candidate
        and bridge.get("plate_recipe") == 1
        and isinstance(bridge.get("version"), str)
        and bool(bridge["version"].strip())
    )


def evaluate(report, candidate=ARCHIVE_VERSION, expected_bridge=None):
    expected_bridge = expected_bridge or candidate
    job = plate_job()
    expected_groups = trial_groups(job)
    sample_count = sum(map(len, expected_groups))
    failures = []
    if report.get("mcp_version") != candidate:
        failures.append(f"Expected the v{candidate} MCP server")
    if not bridge_ready(report.get("bridge"), expected_bridge):
        failures.append(
            f"Expected a connected v{expected_bridge} Bridge with plate recipe support"
        )
    if report.get("error"):
        failures.append(report["error"])
    groups = report.get("groups", [])
    if not isinstance(groups, list) or len(groups) != len(expected_groups):
        failures.append(
            f"Expected exactly {len(expected_groups)} completed trial groups"
        )
        groups = groups if isinstance(groups, list) else []

    samples = []
    for index, (group, cases) in enumerate(
        zip(groups, expected_groups, strict=False), 1
    ):
        if not isinstance(group, dict):
            failures.append(f"Invalid group {index}")
            continue
        evaluation = evaluate_group(group, cases, job)
        samples.extend(evaluation["samples"])
        failures.extend(f"Group {index}: {error}" for error in evaluation["failures"])
        if (
            index == 2
            and isinstance(groups[0], dict)
            and (group.get("open_before") != groups[0].get("open_after"))
        ):
            failures.append("Open documents changed between trial groups")
    successes = sum(sample["passed"] for sample in samples)
    rate = successes / sample_count
    if rate < RATE_LIMIT:
        failures.append(f"Expected at least {RATE_LIMIT:.0%} successful rebuilds")
    return {
        "expected_samples": sample_count,
        "successful_samples": successes,
        "success_rate": rate,
        "minimum_success_rate": RATE_LIMIT,
        "passed": not failures,
        "failures": failures,
        "samples": samples,
    }


async def open_documents(session):
    rows = await invoke(session, "document", "list")
    if isinstance(rows, dict):
        rows = rows["documents"]
    return sorted(row["document_id"] for row in rows)


async def run_trials(session, job, cases):
    response = await session.call_tool(
        "fusion_robustness_test",
        {"action": "run", "params": {"job": job, "cases": cases}},
    )
    payload = response.structuredContent or {}
    result = payload.get("result")
    # MCP flags partial runs as errors even when every edit was accounted for.
    if isinstance(result, dict) and (
        not response.isError
        or result.get("state") in ("failed", "partial", "unknown", "cancelled")
    ):
        return result
    raise RuntimeError(payload.get("error") or "Missing structured rebuild result")


async def collect(report, expected_bridge=__version__):
    report["mcp_version"] = version("fusion-design-mcp")
    if report["mcp_version"] != __version__:
        return
    async with client() as session:
        status = await invoke(session, "status", "get")
        report["bridge"] = status.get("bridge")
        if status.get("server_version") != __version__ or not bridge_ready(
            report["bridge"], expected_bridge
        ):
            return
        job = plate_job()
        case_groups = trial_groups(job)
        preflights = report["preflights"] = []
        for cases in case_groups:
            checked = await invoke(
                session, "robustness_test", "check", job=job, cases=cases
            )
            if [(row["parameter"], row["value_mm"]) for row in checked["cases"]] != [
                (case["parameter"], case["value_mm"]) for case in cases
            ]:
                raise RuntimeError("Robustness preflight case list mismatch")
            preflights.append(checked)
        for cases in case_groups:
            group = {"open_before": await open_documents(session)}
            if (
                report["groups"]
                and group["open_before"] != report["groups"][-1]["open_after"]
            ):
                raise RuntimeError("Open documents changed between trial groups")
            report["groups"].append(group)
            group["result"] = await run_trials(session, job, cases)
            group["open_after"] = await open_documents(session)
            if evaluate_group(group, cases, job)["failures"]:
                break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--live", action="store_true", help="Create two new unsaved test designs"
    )
    mode.add_argument(
        "--from-report", type=Path, help="Reevaluate an archived report offline"
    )
    parser.add_argument(
        "--output", type=Path, help="Write the JSON report to this new file"
    )
    parser.add_argument(
        "--current",
        action="store_true",
        help="Reevaluate a current-version report instead of a v0.8.0 archive",
    )
    parser.add_argument("--bridge-version", choices=(__version__, ARCHIVE_VERSION))
    args = parser.parse_args()
    if args.from_report and not args.current and args.bridge_version:
        parser.error("Use --current for mixed-version compatibility checks")
    output = args.output
    if args.live and output is None:
        output = ROOT / ".local" / f"v080-rebuild-{uuid.uuid4().hex[:8]}.json"
    with ExitStack() as stack:
        stream = None
        if output is not None:
            try:
                output.parent.mkdir(parents=True, exist_ok=True)
                stream = stack.enter_context(output.open("x", encoding="utf-8"))
            except OSError as error:
                parser.error(str(error))
        if args.from_report:
            report = json.loads(args.from_report.read_text(encoding="utf-8"))
        else:
            report = {"groups": []}
            try:
                asyncio.run(collect(report, args.bridge_version or __version__))
            except Exception as error:
                report["error"] = f"Collection stopped: {error}"
        report["gate"] = evaluate(
            report,
            __version__ if args.live or args.current else ARCHIVE_VERSION,
            args.bridge_version,
        )
        serialized = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if stream is not None:
            stream.write(serialized)
    if output is not None:
        print(f"Report written to {output}", file=sys.stderr)
    print(serialized, end="", flush=True)
    return 0 if report["gate"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
