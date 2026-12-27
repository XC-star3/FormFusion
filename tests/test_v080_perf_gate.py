import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.fusion.v080_perf_gate import evaluate


@pytest.mark.parametrize(
    ("name", "scenario"),
    [
        ("array", "overview"),
        ("snapshot", "snapshot"),
        ("plates", "plates"),
        ("fixture-compact", "overview"),
        ("fixture-compact", "snapshot"),
    ],
)
def test_archived_v080_evidence(name, scenario):
    folder = Path(__file__).resolve().parents[1] / "docs/benchmarks/v080"
    report = json.loads((folder / f"{name}.json").read_text("utf8"))
    result = evaluate(report, scenario)
    assert result["passed"], result["failures"]


def evidence(attempts):
    return {
        "completed": True,
        "versions": ["0.6.0", "0.8.0"],
        "fusion": "2707.1.38",
        "bridge": "0.8.0",
        "attempts": attempts,
        "failures": 0,
        "failure_rate": 0.0,
    }


def plate_report(warm=(950, 960, 970, 980, 990)):
    def samples(times, requests):
        return [
            {"ms": value, "bridge_requests": requests, "response_bytes": 120}
            for value in times
        ]

    return {
        **evidence(2 * (1 + len(warm))),
        "samples": [
            samples([15000, *([1500] * len(warm))], 25),
            samples([1800, *warm], 7),
        ],
        "excluded_first_pair": True,
        "geometry_verified": True,
        "baseline": {"ms": 1500},
        "current": {"ms": 970},
    }


def overview_report():
    return {
        **evidence(2),
        "compact_bridge": True,
        "tokenizer": "o200k_base",
        "components": 120,
        "joints": 12,
        "equivalent": True,
        "baseline": {
            "mcp_calls": 2,
            "bridge_requests": 2,
            "response_bytes": 1200,
            "response_tokens": 300,
            "timeline_rows": 80,
            "repeated_timeline_rows": 40,
        },
        "current": {
            "mcp_calls": 1,
            "bridge_requests": 1,
            "response_bytes": 450,
            "response_tokens": 150,
            "timeline_rows": 40,
            "repeated_timeline_rows": 0,
        },
    }


def snapshot_report(*, nested=False):
    return {
        **(
            {"attempts": 2, "failures": 0, "failure_rate": 0}
            if nested
            else {**evidence(2), "snapshot_summary": True}
        ),
        "equivalent": True,
        "timeline_count": 40,
        "user_parameters": 20,
        "model_parameters": 10,
        "baseline": {
            "repeated_timeline_rows": 40,
            "repeated_parameter_rows": 20,
            "repeated_rows": 60,
        },
        "current": {
            "repeated_timeline_rows": 0,
            "repeated_parameter_rows": 0,
            "repeated_rows": 0,
        },
    }


@pytest.mark.parametrize(
    ("scenario", "report"),
    [
        ("plates", plate_report()),
        ("overview", overview_report()),
        ("snapshot", snapshot_report()),
        ("snapshot", {**overview_report(), "snapshot": snapshot_report(nested=True)}),
    ],
)
def test_paired_benchmark_reports_pass(scenario, report):
    assert evaluate(report, scenario) == {
        "passed": True,
        "failures": [],
        "scenario": scenario,
    }


@pytest.mark.parametrize("scenario", ["overview", "snapshot", "plates"])
@pytest.mark.parametrize("report", [{}, None, [], {"current": {}}])
def test_empty_or_invalid_report_fails(report, scenario):
    result = evaluate(report, scenario)
    assert not result["passed"]
    assert result["failures"]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("versions", ["0.7.0", "0.8.0"]),
        ("completed", False),
        ("versions", ["0.6.0", "0.7.0"]),
        ("bridge", "0.7.0"),
        ("fusion", ""),
        ("attempts", 1),
        ("attempts", True),
        ("failures", 1),
        ("failure_rate", 0.5),
        ("failure_rate", float("nan")),
        ("failure_rate", -1),
    ],
)
def test_read_report_requires_current_versions_and_complete_success_evidence(
    key, value
):
    report = overview_report()
    report[key] = value
    result = evaluate(report, "overview")
    assert not result["passed"]
    assert any(key in error for error in result["failures"])


@pytest.mark.parametrize("key", ["attempts", "failures", "failure_rate"])
def test_plate_requires_explicit_success_evidence(key):
    report = plate_report()
    del report[key]
    assert any(key in error for error in evaluate(report, "plates")["failures"])


def test_plate_rejects_short_mismatched_unverified_and_failed_samples():
    report = plate_report()
    report["geometry_verified"] = False
    report["excluded_first_pair"] = False
    report["samples"][0].pop()
    report["samples"][1][0]["failure"] = "verification failed"
    failures = evaluate(report, "plates")["failures"]
    for expected in (
        "5 warm samples",
        "sample counts",
        "geometry_verified",
        "excluded_first_pair",
        "failed operation",
        "attempts",
    ):
        assert any(expected in failure for failure in failures)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ms", float("inf")),
        ("ms", float("nan")),
        ("ms", -1),
        ("ms", 0),
        ("ms", True),
        ("bridge_requests", 0),
        ("bridge_requests", 1.5),
        ("bridge_requests", True),
        ("response_bytes", 0),
    ],
)
def test_plate_rejects_invalid_measurements(field, value):
    report = plate_report()
    report["samples"][1][2][field] = value
    assert any(field in message for message in evaluate(report, "plates")["failures"])


def test_plate_rejects_missing_raw_measurements_and_inconsistent_summary():
    report = plate_report()
    del report["samples"][0][0]["response_bytes"]
    report["current"]["ms"] = 900
    failures = evaluate(report, "plates")["failures"]
    assert any("response_bytes" in failure for failure in failures)
    assert any("warm sample median" in failure for failure in failures)


def test_plate_checks_absolute_limits_and_recomputes_relative_reduction():
    report = plate_report((1040, 1056, 1060, 1060, 1301, 1302))
    report["current"]["ms"] = 1060
    report["samples"][1][-1]["bridge_requests"] = 8
    report["reduction_pct"] = {"ms": 100}
    failures = evaluate(report, "plates")["failures"]
    for expected in ("warm p50", "warm p95", "warm Bridge requests", "at least 30%"):
        assert any(expected in failure for failure in failures)


def test_plate_passes_with_exact_limits_and_excludes_cold_latency():
    report = plate_report((1000, 1040, 1056, 1200, 1300))
    report["baseline"]["ms"] = 1600
    report["current"]["ms"] = 1056
    for row in report["samples"][0][1:]:
        row["ms"] = 1600
    report["samples"][1][0]["bridge_requests"] = 9
    assert evaluate(report, "plates")["passed"]


def test_overview_checks_absolute_and_relative_limits_independently():
    report = overview_report()
    report["current"].update(
        mcp_calls=2,
        bridge_requests=2,
        response_tokens=151,
        timeline_rows=65,
        repeated_timeline_rows=25,
    )
    failures = evaluate(report, "overview")["failures"]
    for expected in (
        "current.mcp_calls",
        "current.bridge_requests",
        "current.response_tokens",
        "current.repeated_timeline_rows",
        "mcp_calls reduction",
        "response_tokens reduction",
        "repeated_timeline_rows reduction",
    ):
        assert any(expected in failure for failure in failures)


def test_overview_gate_requires_equivalence_and_complete_observations():
    report = overview_report()
    report["equivalent"] = 1
    del report["baseline"]["repeated_timeline_rows"]
    report["current"]["response_bytes"] = 0
    failures = evaluate(report, "overview")["failures"]
    for expected in (
        "equivalent",
        "baseline.repeated_timeline_rows",
        "current.response_bytes",
    ):
        assert any(expected in failure for failure in failures)


def test_overview_redundant_baseline_must_measure_same_timeline():
    report = overview_report()
    report["current"]["timeline_rows"] = 39
    assert any(
        "unique timeline rows" in error
        for error in evaluate(report, "overview")["failures"]
    )


def test_snapshot_checks_equivalence_and_absolute_and_relative_repeat_counts():
    report = snapshot_report()
    report["equivalent"] = False
    report["current"].update(
        repeated_timeline_rows=20, repeated_parameter_rows=6, repeated_rows=30
    )
    report["reduction_pct"] = {"repeated_rows": 100}
    failures = evaluate(report, "snapshot")["failures"]
    for expected in (
        "equivalent",
        "current.repeated_timeline_rows",
        "current.repeated_parameter_rows",
        "sum of both",
        "at least 60%",
    ):
        assert any(expected in failure for failure in failures)


def test_snapshot_requires_its_own_evidence_in_a_fixture_wrapper():
    report = {"snapshot": snapshot_report(nested=True), **overview_report()}
    report["snapshot"]["current"] = report["current"]
    del report["failures"]
    failures = evaluate(report, "snapshot")["failures"]
    assert any("failures" in failure for failure in failures)
    assert any("current.repeated_parameter_rows" in failure for failure in failures)


def test_snapshot_with_zero_baseline_cannot_evidence_reduction():
    report = snapshot_report()
    report["baseline"] = report["current"].copy()
    assert any(
        "positive baseline" in error
        for error in evaluate(report, "snapshot")["failures"]
    )


def test_nested_snapshot_cannot_borrow_passing_outer_statistics():
    report = {"snapshot": snapshot_report(nested=True), **overview_report()}
    report["snapshot"].update(failures=1, failure_rate=0.5)
    assert not evaluate(report, "snapshot")["passed"]


def test_snapshot_cannot_repeat_more_records_than_it_contains():
    report = snapshot_report()
    report.update(timeline_count=0, model_parameters=0, user_parameters=0)
    assert not evaluate(report, "snapshot")["passed"]


@pytest.mark.parametrize("contents", [json.dumps(overview_report()), "invalid JSON"])
def test_cli_emits_json_and_matching_exit_status(tmp_path, contents):
    report = tmp_path / "report.json"
    report.write_text(contents, encoding="utf-8-sig")
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.fusion.v080_perf_gate",
            str(report),
            "--scenario",
            "overview",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    passed = contents != "invalid JSON"
    assert proc.returncode == (0 if passed else 1)
    assert json.loads(proc.stdout)["passed"] is passed
