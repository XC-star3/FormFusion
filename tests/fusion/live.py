"""Opt-in desktop acceptance. Only creates new unsaved test designs, no saves/deletes."""

import asyncio
import base64
import json
import math
import os
import sys
import uuid
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from fusion_mcp.config import ROOT, secret, settings


@asynccontextmanager
async def client(http=False):
    if http:
        async with httpx.AsyncClient(
            headers={"Authorization": "Bearer " + secret("http")}, trust_env=False
        ) as h:
            async with streamable_http_client(
                f"http://127.0.0.1:{settings().http_port}/mcp", http_client=h
            ) as (r, w, _):
                async with ClientSession(r, w) as session:
                    await session.initialize()
                    yield session
    else:
        async with stdio_client(
            StdioServerParameters(
                command=sys.executable,
                args=["-m", "fusion_mcp"],
                env={**os.environ, "FUSION_TRANSPORT": "stdio"},
            )
        ) as (r, w):
            async with ClientSession(r, w) as session:
                await session.initialize()
                yield session


async def invoke(c, t, a, doc=None, **params):
    args = {"action": a, "params": params}
    if doc:
        args["document_id"] = doc
    response = await c.call_tool("fusion_" + t, args)
    if response.isError:
        raise RuntimeError(response.content[0].text[:1200])
    if t == "capture":
        return base64.b64decode(response.content[1].data)
    return response.structuredContent["result"]


async def main():
    folder = ROOT / ".local" / str(uuid.uuid4())[:8]
    folder.mkdir(parents=True)
    print(folder, flush=True)
    async with client() as a, client(bool(os.getenv("FUSION_TEST_HTTP"))) as b:
        status = await invoke(a, "status", "get")
        print(status, flush=True)
        assert status["bridge"]
        batch = json.loads(
            (ROOT / "skills/fusion-design/examples/mounting-plate.json").read_text()
        )
        await invoke(a, "batch", "check", **batch)
        result = await invoke(a, "batch", "run", **batch)
        doc = result["document_id"]
        print("plate", doc, result["validation"], flush=True)
        assert result["validation"]["fully_constrained"]
        first = await invoke(b, "inspect", "summary", doc)
        assert len(first["bodies"]) == 1
        before = (await invoke(a, "snapshot", "take", doc))["snapshot_id"]
        for k, v in dict(plate_length=160, plate_thickness=10, hole_diameter=8).items():
            await invoke(b, "parameters", "set", doc, name=k, value=v)
        changes = await invoke(a, "compare", "diff", doc, before=before)
        assert "parameters" in changes and "bodies" in changes
        body = (await invoke(a, "inspect", "summary", doc))["bodies"][0]
        assert math.isclose(
            body["volume_mm3"],
            (160 * 80 - (4 - math.pi) * 25 - 4 * math.pi * 16) * 10,
            rel_tol=1e-6,
        )
        faces = await invoke(a, "geometry", "faces", doc, body=body["token"])
        holes = sorted(
            [x["origin_mm"][:2] for x in faces if abs(x.get("radius_mm", 0) - 4) < 1e-6]
        )
        assert holes == [[10, 10], [10, 70], [150, 10], [150, 70]]
        print("updated", holes, body["volume_mm3"], flush=True)
        img = await invoke(a, "capture", "get", doc, view="iso")
        assert img.startswith(bytes.fromhex("89504e47"))
        (folder / "plate.png").write_bytes(img)
        for fmt in ["step", "stl", "3mf", "f3d", "dxf"]:
            args = {"sketch": "Sketch_Base"} if fmt == "dxf" else {}
            data = await invoke(
                a, "export", fmt, doc, path=str(folder / ("plate." + fmt)), **args
            )
            assert data["bytes"] > 0
            print(fmt, data["bytes"], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
