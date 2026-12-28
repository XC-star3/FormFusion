"""Regression checks for local operations and concurrent MCP sessions."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from filelock import FileLock

from fusion_mcp import __version__, backends, engine
from fusion_mcp.backends import NotStarted, Unavailable, UnknownOutcome
from fusion_mcp.catalog import validate
from fusion_mcp.config import Settings
from fusion_mcp.server import _full_schema, definitions


@pytest.fixture
async def service(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "HOME", tmp_path)
    instance = engine.Engine(Settings(backend="bridge", timeout=0.4, segment_size=1))
    instance.bridge.call = AsyncMock(side_effect=Unavailable("offline"))
    try:
        yield instance
    finally:
        await instance.close()


def job():
    return dict(
        action="run",
        params=dict(
            background=True,
            steps=[
                {"operation": "sketch.create", "name": name} for name in ("one", "two")
            ],
        ),
    )


async def test_cross_session_task_control_and_rotation(service, tmp_path):
    started, finish = asyncio.Event(), asyncio.Event()
    calls = []

    async def bridge(tool, action, params, doc=None):
        if tool == "document":
            return {"document_id": "bridge:test"}
        calls.append(params["name"])
        started.set()
        await finish.wait()
        return {"token": "t"}

    service.bridge.call = bridge
    other = engine.Engine(service.cfg)
    try:
        _, submitted = await service.invoke("batch", job(), "first")
        await asyncio.wait_for(started.wait(), 2)
        key = submitted["task_id"]
        token = submitted["takeover_token"]

        async def control(caller, action, **fields):
            params = {} if action == "list" else dict(task_id=key, **fields)
            return (
                await other.invoke("task", dict(action=action, params=params), caller)
            )[1]

        assert token not in json.dumps(await control("second", "list"))
        assert not any(token in p.read_text("utf8") for p in tmp_path.rglob("*.json"))
        with pytest.raises(PermissionError):
            await control("second", "cancel")
        with pytest.raises(PermissionError):
            await control("second", "takeover", takeover_token="invalid")
        assert not engine.path("cancel", key).exists()
        changed = await control("second", "takeover", takeover_token=token)
        assert changed["takeover_token"] != token
        with pytest.raises(PermissionError):
            await control("first", "takeover", takeover_token=token)
        with pytest.raises(PermissionError):
            await control("first", "cancel")
        request = await control("second", "cancel")
        assert (await control("first", "get"))["cancel_requested"]
        assert (await control("second", "cancel"))["cancellation"] == request[
            "cancellation"
        ]
        assert (await control("first", "list"))[0]["cancellation"][
            "session"
        ] == "second"
        finish.set()
        await asyncio.gather(*service.jobs)
        final = await control("first", "get")
        assert final["state"] == "cancelled" and final["done"] == ["step1"]
        assert final["session"] == "second" and calls == ["one"]
        with pytest.raises(ValueError, match="no longer active"):
            await control(
                "second", "takeover", takeover_token=changed["takeover_token"]
            )
    finally:
        finish.set()
        await other.close()


async def test_waiting_job_can_be_cancelled_while_blocked(service):
    async with service.exclusive():
        _, submitted = await service.invoke("batch", job(), "creator")
        await asyncio.sleep(0)
        service.task("cancel", submitted, "creator")
        await asyncio.wait_for(asyncio.gather(*service.jobs), 1)
        assert service.task("get", submitted)["state"] == "cancelled"
    service.bridge.call.assert_not_awaited()


async def test_recover_abandoned_worker_without_replaying(service):
    key = engine.uid()
    row = dict(task_id=key, session="old", state="running", done=["base"])
    lease, _ = service.control.start(row, True)
    assert service.task("get", row)["state"] == "running"
    lease.release()
    result = service.task("get", row)
    assert result["state"] == "unknown" and result["done"] == ["base"]
    assert "Do not replay" in result["recovery"]
    assert engine.load("tasks", key)["state"] == "unknown"
    service.bridge.call.assert_not_awaited()


async def test_offline_feedback_never_waits_on_cad(service):
    left, right = engine.uid(), engine.uid()
    for key, value in ((left, 1), (right, 2)):
        engine.save(
            "snapshots",
            key,
            dict(document_id="bridge:1", parameters=[dict(name="L", value=value)]),
        )
    async with service.exclusive(), asyncio.timeout(0.25):
        _, data = await service.invoke(
            "snapshot", dict(action="get", params={"snapshot_id": left}), "s"
        )
        assert data["document_id"] == "bridge:1"
        for action in ("diff", "delta"):
            _, result = await service.invoke(
                "compare",
                dict(action=action, params=dict(before=left, after=right)),
                "s",
            )
            assert result
        with pytest.raises(ValueError, match="another document"):
            await service.invoke(
                "snapshot",
                dict(action="get", document_id="wrong", params={"snapshot_id": left}),
                "s",
            )
    service.bridge.call.assert_not_awaited()
    actions = (await service.capabilities({}))["operations"]
    assert {row["action"]: row["via"] for row in actions["snapshot"]["actions"]} == {
        "get": ["core"],
        "take": [],
    }
    for row in actions["compare"]["actions"]:
        assert row["via"] == ["core"] and row["requires"] == ["after"]
    with pytest.raises(Unavailable):
        await service.invoke(
            "compare", dict(action="diff", params=dict(before=left)), "s"
        )


@pytest.mark.parametrize("external", [False, True])
async def test_lock_timeout_and_recovery(service, tmp_path, external):
    service.cfg.timeout = 0.08

    async def attempt():
        async with service.exclusive():
            pytest.fail("overlapping operations")

    async with asyncio.timeout(1):
        if external:
            with FileLock(str(tmp_path / "fusion.lock")):
                with pytest.raises(NotStarted):
                    await attempt()
        else:
            async with service.exclusive():
                with pytest.raises(NotStarted):
                    await attempt()
        async with service.exclusive():
            await asyncio.sleep(0.1)  # timeout bounds acquisition only


@pytest.mark.parametrize(
    ("message", "error"),
    [
        ("Not started", NotStarted),
        ("Outcome unknown. Inspect before retry.", UnknownOutcome),
        ("other timeout", UnknownOutcome),
    ],
)
async def test_timeout_classification(monkeypatch, message, error):
    monkeypatch.setattr(backends, "secret", lambda _: "x" * 32)
    seen = []

    def reply(req):
        seen.append(req.url)
        return httpx.Response(
            200, json={"ok": False, "type": "Timeout", "error": message}
        )

    bridge = backends.Bridge(Settings())
    bridge.client = httpx.AsyncClient(transport=httpx.MockTransport(reply))
    try:
        with pytest.raises(error):
            await bridge.call("sketch", "create", {}, "bridge:a")
        assert len(seen) == 1
    finally:
        await bridge.close()


async def test_old_bridge_never_silently_ignores_bom_scope(service):
    service.bridge.call.side_effect = None
    service.bridge.call.return_value = {"bridge_version": "0.8.0"}
    with pytest.raises(Unavailable, match="0.8.1"):
        await service.invoke("bom", dict(action="list", params={"max_depth": 2}), "s")
    assert service.bridge.call.await_count == 1
    await service.invoke(
        "bom", dict(action="list", params={"purchase_boundaries": ["M"]}), "s"
    )
    assert service.bridge.call.await_args.args[0] == "bom"


@pytest.mark.parametrize(
    "p",
    [
        {"max_depth": 0},
        {"max_depth": True},
        {"max_depth": 65},
        {"page_start": -1},
        {"limit": 101},
        {"diagnostics": 1},
        {"purchase_boundaries": ["x", "x"]},
        {"purchase_boundaries": [" "]},
        {"subassembly": ""},
    ],
)
def test_invalid_bom_scope(p):
    with pytest.raises(ValueError):
        validate("bom", "list", p)


def test_standard_schema_budget_and_detail_cache():
    schema = [
        x.model_dump(exclude_none=True, by_alias=True) for x in definitions("standard")
    ]
    size = len(json.dumps(schema, ensure_ascii=False, separators=(",", ":")).encode())
    assert size <= 74843 * 0.8
    _full_schema.cache_clear()
    for _ in range(2):
        assert "properties" in _full_schema("bom")
    assert _full_schema.cache_info().misses == 1
    assert _full_schema.cache_info().hits == 1


def test_current_and_historical_reports_are_distinct():
    from fusion_mcp.config import ROOT
    from tests.fusion.v080_perf_gate import evaluate

    archive = json.loads((ROOT / "docs/benchmarks/v080/array.json").read_text("utf8"))
    assert evaluate(archive, "overview")["passed"]
    assert not evaluate(archive, "overview", __version__)["passed"]
    candidate = dict(archive, versions=["0.6.0", __version__])
    assert not evaluate(candidate, "overview", __version__)["passed"]
    assert evaluate(candidate, "overview", __version__, "0.8.0")["passed"]
    assert not evaluate(candidate, "overview")["passed"]


@pytest.mark.parametrize(
    "case", ["ok", "split", "failed", "cancelled", "component", "full", "legacy"]
)
async def test_plate_prefetch_keeps_order_and_confirmations(case):
    from types import SimpleNamespace

    from fusion_mcp.batching import BatchCancelled, Runner

    done = []
    events = []

    async def call(tool, action, params, doc=None):
        assert doc == "doc"
        events.append(tool)
        if tool == "segment":
            assert [r[0:2] for r in params["rows"]] == [
                ("parameters", "set"),
                ("parameters", "list"),
            ]
            if case == "failed":
                return {"items": [], "error": "bad parameter"}
            if case == "cancelled":
                return {"items": [["applied"]], "cancelled": True}
            return {
                "items": [["applied"]] if case == "split" else [["applied"], ["fresh"]]
            }
        assert tool == "parameters"
        return ["fresh"] if action == "list" else ["applied"]

    runner = Runner(
        SimpleNamespace(call=call),
        "doc",
        1 if case == "full" else 6,
        plate_recipe=case != "legacy",
    )
    rows = [("$L", "parameters", "set", {"name": "L", "value": 120})]
    following = [
        (
            "plate",
            "plate",
            "create",
            {"component": "sub"} if case == "component" else {},
        )
    ]

    async def run():
        return await runner.run_group(
            rows, following, lambda name, value: done.append((name, value))
        )

    if case in ("failed", "cancelled"):
        with pytest.raises(ValueError if case == "failed" else BatchCancelled):
            await run()
        assert events == ["segment"]
    elif case in ("component", "full", "legacy"):
        assert await run() is None
        assert events == ["parameters"]
    else:
        replies = await run()
        assert replies == ["fresh"]
        assert events == (["segment", "parameters"] if case == "split" else ["segment"])
    assert done == ([] if case == "failed" else [("$L", ["applied"])])


@pytest.mark.parametrize(
    ("filename", "scenario", "errors"),
    [
        ("array", "overview", []),
        ("snapshot", "snapshot", []),
        ("fixture-compact", "overview", []),
        ("fixture-compact", "snapshot", []),
        ("plates-before", "plates", ["reduction"]),
        ("plates", "plates", ["p95", "reduction"]),
    ],
)
def test_v081_archives_preserve_measurements_and_gate_failures(
    filename, scenario, errors
):
    from fusion_mcp.config import ROOT
    from tests.fusion.v080_perf_gate import evaluate

    raw = (ROOT / "docs/benchmarks/v081" / (filename + ".json")).read_text("utf8")
    assert not any(
        k in raw for k in ("document_id", "file_id", "output_dir", "urn:", "bridge:")
    )
    version = "0.8.1" if filename == "fixture-compact" else "0.8.0"
    result = evaluate(json.loads(raw), scenario, "0.8.1", version)
    assert result["passed"] == (not errors)
    assert len(result["failures"]) == len(errors)
    for needle in errors:
        assert any(needle in msg for msg in result["failures"])


def test_benchmark_phase_totals_only_report_complete_evidence():
    from tests.fusion.perf_benchmark import phase_totals

    assert phase_totals([]) == {}
    assert phase_totals([{"queue_ms": 2, "api_ms": 8}, {"queue_ms": 3}]) == {
        "queue_ms": 5
    }
    assert phase_totals([{"queue_ms": 2, "api_ms": 8, "recompute_ms": 5}]) == {
        "queue_ms": 2,
        "api_ms": 8,
    }


async def test_batch_not_started_is_not_a_safe_replay_after_a_write(service):
    async def call(t, a, p, doc=None):
        if t == "document":
            return {"document_id": "bridge:created"}
        raise NotStarted("Not started")

    service.bridge.call = call
    payload = job()
    payload["params"]["background"] = False
    _, report = await service.invoke("batch", payload, "A")
    assert report["state"] == "partial"
    assert report["last_request_outcome"] == "not_started"
    assert report["document_id"] == "bridge:created"
    assert report["done"] == []


async def test_legacy_task_record_can_be_read_without_worker_files(service):
    key = engine.uid()
    record = dict(task_id=key, session="old", state="completed", done=["first"])
    engine.save("tasks", key, record)
    assert service.task("get", record) == record
    assert service.task("list", {}) == [record]
