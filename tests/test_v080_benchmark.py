import json
import math
from types import SimpleNamespace

import pytest

from tests.fusion import benchmark, perf_benchmark
from tests.fusion.benchmark_stats import attempt, percentiles
from tests.fusion.v080_perf_gate import evaluate


def test_median_and_nearest_rank_tails_exclude_cold_pair():
    assert percentiles(range(1, 101)) == {"p50": 50.5, "p95": 95, "p99": 99}
    rows = [{"ms": v} for v in (20000, 800, 1000, 1200, 900, 1100)]
    warm = benchmark.summary(rows[1:])["ms"]
    assert warm == {"p50": 1000, "p95": 1200, "p99": 1200}
    assert perf_benchmark.plate_summary(rows) == {
        "ms": 1000,
        "p50_ms": 1000,
        "p95_ms": 1200,
        "p99_ms": 1200,
    }


@pytest.mark.parametrize("values", [[], [float("nan")], [float("inf")], [-1]])
def test_invalid_benchmark_values_are_rejected(values):
    with pytest.raises(ValueError):
        percentiles(values)


@pytest.mark.parametrize("target", ["document_id", "snapshot"])
async def test_blank_read_target_never_falls_through_to_writing_plates(target):
    args = SimpleNamespace(document_id=None, snapshot=None)
    setattr(args, target, " ")
    with pytest.raises(ValueError, match="document ID"):
        await perf_benchmark.run(args, {})


def test_failed_run_archives_partial_attempts_and_does_not_replay(
    monkeypatch, tmp_path
):
    calls = []

    async def run(args, report):
        with attempt(report):
            calls.append("baseline")
        with attempt(report):
            calls.append("candidate")
            raise RuntimeError("Geometry mismatch")

    monkeypatch.setattr(perf_benchmark, "run", run)
    args = SimpleNamespace(output=tmp_path / "test" / "plates.json")
    with pytest.raises(RuntimeError, match="Geometry mismatch"):
        perf_benchmark.collect(args)
    saved = json.loads(args.output.read_text("utf8"))
    assert saved == {
        "completed": False,
        "attempts": 2,
        "failures": 1,
        "failure_rate": 0.5,
    }
    assert not evaluate(saved, "plates")["passed"]
    with pytest.raises(FileExistsError):
        perf_benchmark.collect(args)
    assert calls == ["baseline", "candidate"]


@pytest.mark.parametrize(
    "fault", [None, "reused", "switched", "misplaced", "wrong_volume"]
)
async def test_live_array_uses_only_a_new_document_and_checks_placement(
    monkeypatch, fault
):
    old = "bridge:existing:Original"
    doc = "bridge:existing:Renamed" if fault == "reused" else "bridge:fresh:Fixture"
    writes = []

    async def invoke(session, tool, action, document=None, **params):
        if tool == "document" and action == "list":
            return [{"document_id": old}], ""
        if tool == "document" and action == "new":
            assert params == {"intent": "hybrid"}
            return {"document_id": doc}, ""
        if tool == "status":
            return {"document_id": old if fault == "switched" else doc}, ""
        assert document == doc
        if tool == "component" and action == "list":
            rows = [
                {"body_count": 1, "translation_mm": [25 * i, 25 * j, 0]}
                for i in range(12)
                for j in range(10)
            ]
            if fault == "misplaced":
                rows[0] = rows[-1]
            return rows, ""
        writes.append(tool)
        if tool == "component":
            return {"path": "Spacer:1", "token": "seed"}, ""
        if tool == "round_stock":
            return {
                "body": {"volume_mm3": 0 if fault == "wrong_volume" else 600 * math.pi}
            }, ""
        assert tool == "pattern" and params["entities"] == ["seed"]
        return {}, ""

    monkeypatch.setattr(perf_benchmark, "invoke", invoke)
    if fault:
        with pytest.raises(RuntimeError):
            await perf_benchmark.create_array(None)
    else:
        assert await perf_benchmark.create_array(None) == doc
        assert writes == ["component", "round_stock", "pattern"]
    if fault in ("reused", "switched"):
        assert not writes
