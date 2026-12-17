from unittest.mock import AsyncMock

import httpx
import pytest

from addin.FusionDesignBridge.segments import run
from fusion_mcp import backends, engine
from fusion_mcp.backends import Bridge, UnknownOutcome
from fusion_mcp.batching import Runner
from fusion_mcp.config import Settings


def test_deadline_and_cancellation(tmp_path):
    task = "b" * 32
    rows = [["sketch", "create", {}]] * 5
    clock = iter([0, 0.059, 0.061])
    reply = run({"rows": rows}, "d", lambda *args: 42, clock=lambda: next(clock))
    assert reply == {"items": [42, 42]}
    (tmp_path / "cancel").mkdir()

    def cancel(*args):
        (tmp_path / "cancel" / (task + ".json")).touch()
        return 1

    assert run({"rows": rows, "task_id": task}, "d", cancel, tmp_path) == {
        "items": [1],
        "cancelled": True,
    }


@pytest.mark.parametrize(
    "rows",
    [
        [("save", "save", {})],
        [("document", "new", {})],
        [("modify", "delete", {})],
        [("segment", "run", {})],
        [("sketch", "create", {})] * 9,
        [],
    ],
)
def test_restricted(rows):
    with pytest.raises(ValueError):
        run({"rows": rows}, "doc", lambda *args: pytest.fail("dispatched"))


@pytest.mark.parametrize(
    "event", ["success", "error", "cancelled", "disconnect", "switch"]
)
async def test_order_and_progress(tmp_path, monkeypatch, event):
    monkeypatch.setattr(engine, "HOME", tmp_path)
    seen = []

    async def bridge(t, a, p, doc=None):
        if t == "document":
            return {"document_id": "d"}
        if t == "status":
            return {"segment_limit": 8, "document_id": "d"}
        assert doc == "d"
        if t == "segment":
            seen.append(t)
            assert len(p["rows"]) == 2
            if event == "disconnect":
                raise UnknownOutcome("lost reply")
            if event == "cancelled":
                return {"items": [{"token": "a"}], "cancelled": True}

            def execute(tool, action, params, target):
                assert target == "d"
                if params["name"] == "second" and event in ("error", "switch"):
                    raise ValueError(
                        "Active document changed"
                        if event == "switch"
                        else "invalid constraint"
                    )
                return {"token": params["name"]}

            return run(p, doc, execute, tmp_path)
        if t == "sketch_geometry":
            seen.append(p["sketch"])
            return {"token": "point"}
        assert t == "validate"
        return {"healthy": True}

    service = engine.Engine(Settings(backend="bridge"))
    service.bridge.call = bridge
    _, result = await service.invoke(
        "batch",
        {
            "action": "run",
            "params": {
                "steps": [
                    {"id": "a", "operation": "sketch.create", "name": "first"},
                    {"id": "b", "operation": "sketch.create", "name": "second"},
                    {
                        "id": "c",
                        "operation": "sketch_geometry.point",
                        "sketch": "@b.token",
                        "point": [0, 0],
                    },
                ]
            },
        },
        "s",
    )
    persisted = service.task("get", result)
    assert persisted["state"] == {
        "success": "completed",
        "disconnect": "unknown",
        "cancelled": "cancelled",
    }.get(event, "partial")
    if event == "success":
        assert persisted["done"] == ["a", "b", "c"] and seen == ["segment", "second"]
    elif event == "disconnect":
        assert (
            persisted["done"] == []
            and persisted["observed_document_id"] == "d"
            and seen == ["segment"]
        )
    else:
        assert (
            persisted["done"] == ["a"]
            and persisted["last_done"] == "a"
            and persisted["step"] == "b"
            and seen == ["segment"]
        )


async def test_partial_ack_and_invalid_reply():
    b = AsyncMock()
    b.call.side_effect = [{"items": [1]}, {"items": [2, 3]}, {"items": []}]
    runner = Runner(b, "d", 4)
    rows = [(str(i), "sketch", "create", {"name": str(i)}) for i in range(3)]
    assert await runner.run(rows) == [1, 2, 3]
    assert b.call.await_args.args[2]["rows"][0][-1] == {"name": "1"}
    with pytest.raises(UnknownOutcome):
        await runner.run(rows)


async def test_connection_lifetime(monkeypatch):
    keys = iter(["a" * 40, "b" * 40, "c" * 40])
    monkeypatch.setattr(backends, "secret", lambda _: next(keys))
    calls = []

    def handler(request):
        calls.append(request.headers["Authorization"])
        if len(calls) == 2:
            raise httpx.ReadTimeout("lost")
        return httpx.Response(200, json={"ok": True, "result": 42})

    b = Bridge(Settings())
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    b.client = client
    assert await b.call("status", "get", {}) == 42
    with pytest.raises(UnknownOutcome):
        await b.call("sketch", "create", {}, "d")
    assert len(calls) == 2 and not client.is_closed
    assert await b.call("status", "get", {}) == 42
    assert len(set(calls)) == 3
    await b.close()
    assert client.is_closed and b.client is None
