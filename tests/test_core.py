import asyncio
import json
import re

import pytest
from mcp import types as mt

from fusion_mcp import engine
from fusion_mcp.backends import UnknownOutcome, operation, translate, unpack
from fusion_mcp.catalog import OPS, validate
from fusion_mcp.config import SKILL, Settings
from fusion_mcp.server import definitions
from fusion_mcp.workflows import compile_batch, diff, mm, substitute


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "HOME", tmp_path)
    return engine.Engine(Settings(backend="bridge", timeout=1))


@pytest.mark.parametrize(
    "file", sorted((SKILL / "examples").glob("*.json")), ids=lambda p: p.stem
)
def test_workflow(file):
    p = json.loads(file.read_text("utf8"))
    validate("batch", "run", p)
    assert compile_batch(p)


def test_skill():
    import yaml

    entry = (SKILL / "SKILL.md").read_text("utf8")
    meta = yaml.safe_load(entry.split("---")[1])
    assert meta["name"] == SKILL.name
    for path in re.findall(r"\]\(([^)]+)\)", entry):
        assert (SKILL / path).is_file()


@pytest.mark.parametrize("t", list(OPS))
def test_contract(t):
    spec = next(x for x in definitions("full") if x.name == "fusion_" + t)
    for a, fields in OPS[t].items():
        assert a in spec.inputSchema["properties"]["action"]["enum"]
        if any(not x.startswith("?") for x in fields):
            with pytest.raises(ValueError):
                validate(t, a, {})
        with pytest.raises(ValueError):
            validate(t, a, {"invalid_field_name": True})


def test_batch_refs_and_preflight():
    p = {
        "parameters": {"L": 10},
        "steps": [
            {
                "operation": "create_plate",
                "id": "a",
                "length": "$L",
                "width": 8,
                "thickness": 3,
            },
            {"operation": "properties.get", "body": "@a.token"},
        ],
    }
    steps = compile_batch(p)
    assert steps[1][-1]["length"] == "L"
    assert substitute(steps[2][-1], {"a": {"token": "body"}}) == {"body": "body"}
    p["steps"].reverse()
    with pytest.raises(ValueError):
        compile_batch(p)
    for op in (
        "document.save",
        "native.update",
        "modify.delete",
        "batch.run",
        "unknown.x",
    ):
        with pytest.raises(ValueError):
            compile_batch({"steps": [{"operation": op}]})


def test_units_modes():
    assert mm("2.54 cm") == mm("1 in") == mm("25.4 mm")
    with pytest.raises(ValueError):
        mm("1 kg")
    assert (
        len(definitions("compact"))
        < len(definitions("standard"))
        < len(definitions("full"))
    )
    with pytest.raises(ValueError):
        Settings(http_port=27182)


def test_diffs():
    a = {"document_id": "d", "bodies": [{"token": "A", "volume_mm3": 3}]}
    b = {"document_id": "d", "bodies": [{"token": "B", "volume_mm3": 3}]}
    assert not diff(a, b)
    b["bodies"][0]["volume_mm3"] = 8
    assert "bodies" in diff(a, b)
    with pytest.raises(ValueError):
        diff(a, {"document_id": "other"})


def test_native_contracts():
    assert (
        operation("MCP.Create") == "create"
        and operation("MCP.ExecuteTypeScript") is None
    )
    assert (
        translate("parameters", "create", {"name": "width", "value": 3})[1]["object"][
            "parameters"
        ][0]["expression"]
        == "3 mm"
    )
    assert translate("modify", "fillet", {"entities": [2, 3], "radius": 1})[1][
        "object"
    ]["edgeRadiusMap"] == {"1 mm": [2, 3]}
    assert translate("modify", "fillet", {"entities": ["bridge"], "radius": 1}) is None
    assert (
        translate("api_search", "search", {"searchPattern": "Design"})[1]["queryType"]
        == "apiDocumentation"
    )
    with pytest.raises(ValueError):
        translate("native", "update", {"featureType": "script"})
    assert unpack(
        mt.CallToolResult(
            content=[mt.ImageContent(type="image", mimeType="image/png", data="YWJj")]
        )
    ) == {"png": "YWJj"}
    with pytest.raises(ValueError):
        unpack(
            mt.CallToolResult(
                content=[mt.TextContent(type="text", text='{"success":false}')]
            )
        )


async def test_preflight_and_shared_lock(service):
    with pytest.raises(ValueError):
        await service.invoke(
            "plate",
            dict(action="create", params={"length": 1, "width": 2, "thickness": 1}),
            "s",
        )
    async with service.exclusive():

        async def wait():
            async with engine.Engine(service.cfg).exclusive():
                return 1

        other = asyncio.create_task(wait())
        await asyncio.sleep(0.12)
        assert not other.done()
    assert await other == 1


async def test_partial_and_cancel(service):
    entered = asyncio.Event()
    resume = asyncio.Event()

    async def bridge(t, a, p, d=None):
        if t == "document":
            return {"document_id": "d"}
        if p.get("name") == "fail":
            raise ValueError("rejected")
        entered.set()
        await resume.wait()
        return {"token": "ok"}

    service.bridge.call = bridge
    args = {
        "action": "run",
        "params": {
            "background": True,
            "steps": [
                {"operation": "sketch.create", "name": "ok"},
                {"operation": "sketch.create", "name": "fail"},
            ],
        },
    }
    _, job = await service.invoke("batch", args, "a")
    await asyncio.wait_for(entered.wait(), 1)
    service.task("cancel", job, "a")
    resume.set()
    await asyncio.gather(*service.jobs)
    assert service.task("get", job)["state"] == "cancelled"
    args["params"]["background"] = False
    _, second = await service.invoke("batch", args, "b")
    assert second["done"] == ["step1"] and second["state"] == "partial"
    assert service.task("get", second)["step"] == "step2"
    with pytest.raises(ValueError):
        service.task("get", {"task_id": "../x"})


async def test_no_replay(service):
    service.cfg.backend = "auto"
    seen = []

    async def bridge(t, a, p, d=None):
        seen.append(t)
        return {"document_id": "bridge:one"}

    service.bridge.call = bridge

    async def discover(*args, **kwargs):
        return {}

    service.native.discover = discover
    service.native.info = {"name": "fake"}
    service.native.tools = {
        "create": mt.Tool(
            name="MCP.Create",
            inputSchema={
                "type": "object",
                "properties": {"featureType": {}, "object": {}},
            },
        )
    }

    async def write(*args):
        raise UnknownOutcome("interrupted")

    service.native.call = write
    with pytest.raises(UnknownOutcome):
        await service.invoke(
            "sketch", {"action": "create", "document_id": "bridge:one"}, "x"
        )
    assert "sketch" not in seen
    with pytest.raises(ValueError, match="changed"):
        await service.invoke(
            "sketch", {"action": "create", "document_id": "bridge:two"}, "x"
        )
