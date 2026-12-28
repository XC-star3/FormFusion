import json
from contextlib import asynccontextmanager
from math import pi

import pytest
from mcp.types import CallToolResult

from fusion_mcp.catalog import validate
from fusion_mcp.robustness import prepare
from tests.fusion import v080_rebuild as rebuild


def measure(parameters):
    length, width, thickness = [
        parameters[name] for name in ("plate_length", "plate_width", "plate_thickness")
    ]
    # Use an independently written formula for the fixture's rounded corners and holes.
    r = parameters["corner_radius"]
    d = parameters["hole_diameter"]
    return {
        "body_count": 1,
        "validation": {"healthy": True, "fully_constrained": True},
        "size_mm": [length, width, thickness],
        "volume_mm3": thickness * (length * width - 4 * r * r + pi * (r * r - d * d)),
    }


@pytest.fixture
def report():
    job = rebuild.plate_job()
    groups = []
    documents = ["bridge:source:Saved Model"]
    for index, cases in enumerate(rebuild.trial_groups(job)):
        doc = f"bridge:test{index}:Untitled"
        groups.append(
            {
                "open_before": sorted(documents),
                "open_after": sorted([*documents, doc]),
                "result": {
                    "document_id": doc,
                    "state": "completed",
                    "cases": [
                        {
                            **case,
                            "passed": True,
                            "restored": True,
                            "checks": dict.fromkeys(rebuild.CHECKS, True),
                            "baseline": measure(job["parameters"]),
                            "changed": measure(
                                {
                                    **job["parameters"],
                                    case["parameter"]: case["value_mm"],
                                }
                            ),
                        }
                        for case in cases
                    ],
                },
            }
        )
        documents.append(doc)
    return {
        "mcp_version": "0.8.0",
        "bridge": {"bridge_version": "0.8.0", "version": "test", "plate_recipe": 1},
        "groups": groups,
    }


def test_trials_fit_catalog_and_real_robustness_preflight():
    job = rebuild.plate_job()
    pairs = set()
    for cases in rebuild.trial_groups(job):
        assert len(cases) == 10
        assert {case["parameter"] for case in cases} == set(rebuild.TRIAL_VALUES)
        params = {"job": job, "cases": cases}
        validate("robustness_test", "check", params)
        validate("robustness_test", "run", params)
        planned = prepare(params)
        assert len(planned["cases"]) == len(cases)
        for case in cases:
            pairs.add((case["parameter"], case["value_mm"]))
    assert len(pairs) == 20


def test_clean_report_and_inclusive_95_percent_threshold(report):
    assert rebuild.evaluate(report)["success_rate"] == 1
    report["groups"][0]["result"]["cases"][0]["changed"]["volume_mm3"] += 10
    result = rebuild.evaluate(report)
    assert result["passed"] and result["success_rate"] == 0.95
    report["groups"][1]["result"]["cases"][0]["changed"]["size_mm"][0] += 1
    result = rebuild.evaluate(report)
    assert not result["passed"] and result["success_rate"] == 0.9


def test_known_partial_with_all_cases_restored_is_counted(report):
    group = report["groups"][0]["result"]
    group["state"] = "partial"
    case = group["cases"][0]
    case.update(passed=False, error="Parameter rejected")
    del case["changed"]
    result = rebuild.evaluate(report)
    assert result["passed"] and result["successful_samples"] == 19


@pytest.mark.parametrize(
    "field", ["unknown", "short", "restored", "baseline", "isolation", "identity"]
)
def test_incomplete_or_unsafe_report_fails_even_at_threshold(report, field):
    group = report["groups"][1]
    run = group["result"]
    case = run["cases"][-1]
    if field == "unknown":
        run["state"] = "unknown"
    elif field == "short":
        run["cases"].pop()
    elif field == "restored":
        case["restored"] = False
    elif field == "baseline":
        case["baseline"]["validation"]["healthy"] = False
    elif field == "isolation":
        group["open_after"].remove(group["open_before"][0])
    else:
        case["value_mm"] += 1
    result = rebuild.evaluate(report)
    assert not result["passed"] and result["success_rate"] >= 0.95


@pytest.mark.parametrize(
    "change", [None, "version", "partial", "unknown", "unrestored", "incomplete"]
)
async def test_live_orchestration_protects_source(monkeypatch, report, change):
    bridge = report["bridge"]
    bridge["bridge_version"] = rebuild.__version__
    if change == "version":
        bridge["bridge_version"] = "0.7.0"
    results = [group["result"] for group in report["groups"]]
    if change == "unknown":
        results[0]["state"] = "unknown"
    if change == "unrestored":
        results[0]["cases"][-1]["restored"] = False
    if change in ("partial", "incomplete"):
        run = results[0]
        run["state"] = "partial"
        run["cases"][0].update(passed=False, error="Parameter rejected")
        if change == "incomplete":
            run["cases"].pop()
    documents = report["groups"][0]["open_before"][:]
    calls = []

    class Session:
        async def call_tool(self, name, args):
            assert set(args) == {"action", "params"}
            tool = name.removeprefix("fusion_")
            action, params = args["action"], args["params"]
            calls.append((tool, action))
            if tool == "status":
                result = {"bridge": bridge, "server_version": rebuild.__version__}
            elif tool == "document":
                result = {"documents": [{"document_id": doc} for doc in documents]}
            elif action == "check":
                result = prepare(params)
            else:
                result = results.pop(0)
                documents.append(result["document_id"])
            failed = result.get("state") in ("partial", "unknown")
            return CallToolResult(
                isError=failed,
                structuredContent={"ok": not failed, "result": result},
                content=[],
            )

    @asynccontextmanager
    async def mock_client():
        yield Session()

    monkeypatch.setattr(rebuild, "client", mock_client)
    monkeypatch.setattr(rebuild, "version", lambda _: rebuild.__version__)
    evidence = {"groups": []}
    await rebuild.collect(evidence)
    runs = calls.count(("robustness_test", "run"))
    if change == "version":
        assert calls == [("status", "get")]
    else:
        assert calls[:3] == [
            ("status", "get"),
            ("robustness_test", "check"),
            ("robustness_test", "check"),
        ]
        assert runs == (2 if change in (None, "partial") else 1)
    result = rebuild.evaluate(evidence, rebuild.__version__)
    assert result["passed"] == (change in (None, "partial"))
    if change == "partial":
        assert result["success_rate"] == 0.95


def test_cli_reevaluates_archived_report_without_connecting(
    monkeypatch, tmp_path, report
):
    source = tmp_path / "run.json"
    output = tmp_path / "evaluated.json"
    source.write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv", ["rebuild", "--from-report", str(source), "--output", str(output)]
    )
    assert rebuild.main() == 0
    assert json.loads(output.read_text(encoding="utf-8"))["gate"]["passed"] is True


def test_existing_output_fails_before_live_collection(monkeypatch, tmp_path):
    output = tmp_path / "run.json"
    output.write_text("existing report", encoding="utf-8")

    def unexpected_collect(report):
        pytest.fail("Live collection must not start when the report exists")

    monkeypatch.setattr(rebuild, "collect", unexpected_collect)
    monkeypatch.setattr("sys.argv", ["rebuild", "--live", "--output", str(output)])
    with pytest.raises(SystemExit, match="2"):
        rebuild.main()
    assert output.read_text(encoding="utf-8") == "existing report"


def test_existing_duplicate_links_must_keep_exact_multiplicity(report):
    for group in report["groups"]:
        for key in ("open_before", "open_after"):
            group[key].extend(["bridge:bolt:copy"] * 2)
    assert rebuild.evaluate(report)["passed"]
    report["groups"][-1]["open_after"].pop()
    assert not rebuild.evaluate(report)["passed"]


def test_rebuild_rejects_renamed_source_even_if_count_increases(report):
    group = report["groups"][-1]
    doc = group["result"]["document_id"]
    duplicate = "bridge:source:renamed"
    group["open_after"][group["open_after"].index(doc)] = duplicate
    group["result"]["document_id"] = duplicate
    assert not rebuild.evaluate(report)["passed"]
