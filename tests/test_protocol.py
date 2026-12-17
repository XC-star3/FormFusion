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

from fusion_mcp import config, engine
from fusion_mcp.__main__ import http_app
from fusion_mcp.backends import Native, Unavailable
from fusion_mcp.server import create


async def contract(r, w):
    async with ClientSession(r, w) as s:
        await s.initialize()
        names = {t.name for t in (await s.list_tools()).tools}
        assert {"fusion_batch", "fusion_knowledge", "fusion_status"} <= names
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
        assert (await s.call_tool("fusion_status", {})).structuredContent["result"][
            "bridge"
        ] is None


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
