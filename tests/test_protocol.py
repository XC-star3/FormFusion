import asyncio
import json
import os
import socket
import sys
from contextlib import asynccontextmanager

import httpx
import pytest
import uvicorn
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP

from fusion_mcp import __version__, config, engine
from fusion_mcp.__main__ import http_app
from fusion_mcp.backends import Native, Unavailable
from fusion_mcp.server import create


async def contract(r, w):
    async with ClientSession(r, w) as s:
        init = await s.initialize()
        assert init.serverInfo.version == __version__
        names = {t.name for t in (await s.list_tools()).tools}
        assert {"fusion_batch", "fusion_knowledge", "fusion_status"} <= names
        plan = await s.call_tool(
            "fusion_design_plan",
            {
                "action": "check",
                "params": {"parts": [{"id": "Link", "kind": "make", "quantity": 2}]},
            },
        )
        assert plan.structuredContent["result"]["bom"] == {"Link": 2}
        assert plan.content[0].text == json.dumps(
            plan.structuredContent, ensure_ascii=False, separators=(",", ":")
        )
        evidence = await s.call_tool(
            "fusion_design_plan",
            {
                "action": "check",
                "params": {
                    "parts": [{"id": "Link", "kind": "make"}],
                    "production": True,
                    "acceptance": [
                        dict(
                            check="drive_capacity",
                            status="pass",
                            measured=41.37,
                            maximum=20,
                            unit="Nm",
                            source="static calculation",
                            detail="horizontal reach",
                        )
                    ],
                },
            },
        )
        assert not evidence.isError
        assert evidence.structuredContent["result"]["acceptance"]["failed"] == [
            "performance"
        ]
        assert (
            await s.call_tool(
                "fusion_motion_sweep",
                {"action": "check", "params": {"values": [0, 100], "maximum": 90}},
            )
        ).isError
        assert {
            "fusion_" + x
            for x in (
                "hubs",
                "projects",
                "folders",
                "files",
                "versions",
                "import",
                "save",
            )
        } <= names
        assert (await s.call_tool("fusion_save", {"action": "save"})).isError
        dimensions = {
            "process": "fdm",
            "features": [
                dict(
                    kind="wall",
                    id="case",
                    thickness="1 mm",
                    line_width=0.45,
                    perimeters=3,
                )
            ],
        }
        reply = await s.call_tool(
            "fusion_dfm", {"action": "check", "params": dimensions}
        )
        assert not reply.isError
        assert (
            reply.structuredContent["result"]["features"]["case"]["metrics"][
                "margin_mm"
            ]
            == -0.35
        )
        assert (
            await s.call_tool("fusion_dfm", {"action": "inspect", "params": dimensions})
        ).isError
        reply = await s.call_tool(
            "fusion_capabilities",
            {"action": "list", "params": {"tool": "dfm", "detail": True}},
        )
        ops = reply.structuredContent["result"]["operations"]
        assert list(ops) == ["dfm"] and ops["dfm"]["actions"] == [
            {"action": "check", "via": ["core"]},
            {"action": "inspect", "via": []},
        ]
        assert "Pocket" in ops["dfm"]["schema"]["$defs"]
        reply = await s.call_tool(
            "fusion_capabilities",
            {"action": "list", "params": {"tool": "mechanics", "detail": True}},
        )
        capability = reply.structuredContent["result"]["operations"]["mechanics"]
        assert capability["actions"] == [{"action": "check", "via": ["core"]}]
        assert "SpurPair" in capability["schema"]["$defs"]
        item = dict(id="feed", kind="screw", pitch_mm=2, starts=3, turns=0.5)
        reply = await s.call_tool(
            "fusion_mechanics", {"action": "check", "params": {"items": [item]}}
        )
        assert not reply.isError and reply.structuredContent["backend"] == "core"
        assert (
            reply.structuredContent["result"]["items"]["feed"]["metrics"]["travel_mm"]
            == 3
        )
        assert (
            await s.call_tool(
                "fusion_files", {"action": "list", "params": {"limit": 101}}
            )
        ).isError
        note = await s.call_tool(
            "fusion_knowledge",
            {"action": "read", "params": {"topic": "references/desktop-data.md"}},
        )
        assert "fusion_versions" in note.structuredContent["result"]
        ls = await s.list_resources()
        assert len(ls.resources) >= 22
        data = await s.read_resource(
            next(x.uri for x in ls.resources if x.name == "SKILL.md")
        )
        assert "fusion_status" in data.contents[0].text
        topic = "references/interoperability.md"
        assert topic in data.contents[0].text
        guide = await s.read_resource(
            next(x.uri for x in ls.resources if x.name == topic)
        )
        result = await s.call_tool(
            "fusion_knowledge", {"action": "read", "params": {"topic": topic}}
        )
        assert guide.contents[0].text == result.structuredContent["result"]
        assert "fusion_export.step" in guide.contents[0].text
        prompt = await s.get_prompt("fusion_design", {"request": "draw test"})
        assert "draw test" in prompt.messages[0].content.text
        for name in (
            "structural-design",
            "transmission",
            "lightweighting",
            "design-architecture",
            "skeleton-modeling",
            "distributed-assembly",
            "resilient-modeling",
            "assembly-relationships",
            "design-robustness",
        ):
            topic = f"references/{name}.md"
            assert topic in prompt.messages[0].content.text
            resource = await s.read_resource(
                next(x.uri for x in ls.resources if x.name == topic)
            )
            note = await s.call_tool(
                "fusion_knowledge", {"action": "read", "params": {"topic": topic}}
            )
            assert resource.contents[0].text == note.structuredContent["result"]
        for tool, action, params in [
            ("design_intent", "plan", dict(parts=2, bom=True)),
            (
                "skeleton",
                "plan",
                dict(
                    parameters={"pitch": 80},
                    spans=[dict(name="Axis", parameter="pitch")],
                ),
            ),
            (
                "robustness_test",
                "check",
                dict(
                    job={
                        "parameters": {"edge": 10},
                        "steps": [
                            dict(
                                operation="create_plate",
                                length="$edge",
                                width=10,
                                thickness=2,
                            )
                        ],
                    },
                    cases=[
                        dict(
                            parameter="edge", value_mm=20, expected_size_mm=[20, 10, 2]
                        )
                    ],
                ),
            ),
        ]:
            reply = await s.call_tool(
                "fusion_" + tool, {"action": action, "params": params}
            )
            assert not reply.isError and reply.structuredContent["backend"] == "core"
        res = await s.call_tool(
            "fusion_knowledge",
            {"action": "read", "params": {"topic": "examples/mounting-plate.json"}},
        )
        assert (
            json.loads(res.structuredContent["result"])["parameters"]["plate_length"]
            == 120
        )
        assert (
            await s.call_tool(
                "fusion_knowledge", {"action": "read", "params": {"topic": "../secret"}}
            )
        ).isError
        status = (await s.call_tool("fusion_status", {})).structuredContent["result"]
        assert status["bridge"] is None
        assert status["server_version"] == init.serverInfo.version


async def test_stdio(tmp_path):
    env = dict(
        os.environ,
        FUSION_MCP_HOME=str(tmp_path),
        FUSION_BACKEND="bridge",
        FUSION_TRANSPORT="stdio",
    )
    async with stdio_client(
        StdioServerParameters(
            command=sys.executable, args=["-m", "fusion_mcp"], env=env
        )
    ) as streams:
        await contract(*streams)


async def test_compact_mechanics(tmp_path):
    env = dict(
        os.environ,
        FUSION_MCP_HOME=str(tmp_path),
        FUSION_MODE="compact",
        FUSION_TRANSPORT="stdio",
        FUSION_BACKEND="bridge",
    )
    async with (
        stdio_client(
            StdioServerParameters(
                command=sys.executable, args=["-m", "fusion_mcp"], env=env
            )
        ) as streams,
        ClientSession(*streams) as client,
    ):
        await client.initialize()
        response = await client.call_tool(
            "fusion_call",
            {
                "tool": "dependency_graph",
                "action": "check",
                "params": {"parameters": {"pitch": "length / 2", "length": 100}},
            },
        )
        assert response.structuredContent["result"]["order"] == ["length", "pitch"]
        args = {
            "tool": "mechanics",
            "action": "check",
            "params": {
                "items": [dict(id="beam", kind="rectangle", width_mm=30, height_mm=4)]
            },
        }
        reply = await client.call_tool("fusion_call", args)
        row = reply.structuredContent["result"]["items"]["beam"]
        assert row["metrics"]["second_moment_mm4"] == 160
        args["params"]["items"][0]["height_mm"] = -4
        assert (await client.call_tool("fusion_call", args)).isError


def unused():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@asynccontextmanager
async def serve(app, port):
    srv = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    task = asyncio.create_task(srv.serve())
    try:
        async with asyncio.timeout(5):
            while not srv.started:
                if task.done():
                    await task
                await asyncio.sleep(0.03)
        yield
    finally:
        srv.should_exit = True
        await task


async def test_http(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(engine, "HOME", tmp_path)
    key = "z" * 40
    (tmp_path / "http.json").write_text(json.dumps({"secret": key}))
    cfg = config.Settings(http_port=unused(), backend="bridge")
    async with serve(http_app(cfg, *create(cfg)), cfg.http_port):
        url = f"http://127.0.0.1:{cfg.http_port}/mcp"
        async with httpx.AsyncClient(trust_env=False) as h:
            assert (await h.post(url)).status_code == 403
            h.headers["Authorization"] = "Bearer " + key
            assert (
                await h.post(url, headers={"origin": "https://example.org"})
            ).status_code == 403
            async with streamable_http_client(url, http_client=h) as (r, w, _):
                await contract(r, w)


async def test_native_discovery_reconnect():
    port = unused()
    native = Native(config.Settings(native_port=port, timeout=3))
    for role in ["bodies", "timeline"]:
        mock = FastMCP("mock-fusion", host="127.0.0.1", port=port, json_response=True)

        @mock.tool(name="MCP.Read")
        def read(queryType: str, source: str = role) -> dict:
            return {"queryType": queryType, "source": source}

        async with serve(mock.streamable_http_app(), port):
            try:
                assert "MCP.Read" in await native.discover()
                assert (await native.call("read", {"queryType": "bodies"}))[
                    "source"
                ] == role
                with pytest.raises(Unavailable):
                    await native.call("read", {"bad": True})
            finally:
                await native.close()


async def test_http_task_ownership_and_busy_feedback(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(engine, "HOME", tmp_path)
    secret = "q" * 40
    (tmp_path / "http.json").write_text(json.dumps({"secret": secret}))
    cfg = config.Settings(
        http_port=unused(), backend="bridge", segment_size=1, timeout=0.3
    )
    app, core = create(cfg)
    started, release = asyncio.Event(), asyncio.Event()

    async def handler(t, a, p, doc=None):
        if t == "document":
            return {"document_id": "bridge:test"}
        if t == "sketch":
            started.set()
            await release.wait()
            return {"token": "s"}
        if t == "status":
            return {"document_id": "bridge:test", "handlers": []}
        raise AssertionError(t)

    core.bridge.call = handler
    key = engine.uid()
    engine.save("snapshots", key, dict(document_id="bridge:test", parameters=[]))
    url = f"http://127.0.0.1:{cfg.http_port}/mcp"

    @asynccontextmanager
    async def session():
        async with (
            httpx.AsyncClient(
                trust_env=False, headers={"Authorization": "Bearer " + secret}
            ) as h,
            streamable_http_client(url, http_client=h) as (r, w, _),
            ClientSession(r, w) as client,
        ):
            await client.initialize()
            yield client

    async with (
        serve(http_app(cfg, app, core), cfg.http_port),
        session() as a,
        session() as b,
    ):
        try:
            job = await a.call_tool(
                "fusion_batch",
                dict(
                    action="run",
                    params=dict(
                        background=True,
                        steps=[
                            {"operation": "sketch.create"},
                            {"operation": "sketch.create"},
                        ],
                    ),
                ),
            )
            assert not job.isError, job.structuredContent
            task = job.structuredContent["result"]
            await asyncio.wait_for(started.wait(), 2)
            info = dict(task_id=task["task_id"])
            cancel = dict(action="cancel", params=info)
            blocked = await b.call_tool("fusion_task", cancel)
            assert (
                blocked.isError and blocked.structuredContent["outcome"] == "rejected"
            )
            local = await b.call_tool(
                "fusion_snapshot", dict(action="get", params={"snapshot_id": key})
            )
            assert not local.isError
            busy = await b.call_tool("fusion_validate", dict(action="check"))
            assert busy.isError and busy.structuredContent["outcome"] == "not_started"
            takeover = await b.call_tool(
                "fusion_task",
                dict(
                    action="takeover",
                    params=dict(info, takeover_token=task["takeover_token"]),
                ),
            )
            assert not takeover.isError
            assert (await a.call_tool("fusion_task", cancel)).isError
            cancelled = await b.call_tool("fusion_task", cancel)
            assert cancelled.structuredContent["result"]["cancel_requested"]
            release.set()
            await asyncio.gather(*core.jobs)
            check = await a.call_tool("fusion_task", dict(action="get", params=info))
            assert check.structuredContent["result"]["state"] == "cancelled"
        finally:
            release.set()
