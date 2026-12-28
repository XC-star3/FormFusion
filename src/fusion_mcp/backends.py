"""Loopback only. Native calls are scoped to the MCP client session."""

import asyncio
import json
import re
import time
from datetime import timedelta

import httpx
import jsonschema
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .config import secret
from .project_ids import desktop_alias


class Unavailable(Exception):
    pass


class NotStarted(Unavailable):
    """The requested operation did not enter Fusion's event handler."""


class UnknownOutcome(Exception):
    pass


class Bridge:
    def __init__(self, cfg):
        self.cfg = cfg

        self.client = None
        self.observe = None

    async def close(self):
        if self.client is not None:
            await self.client.aclose()
            self.client = None

    async def call(self, t, a, p, doc=None):
        try:
            key = secret("bridge")
        except FileNotFoundError:
            raise Unavailable("Install FusionDesignBridge") from None
        if self.client is None:
            self.client = httpx.AsyncClient(
                trust_env=False,
                timeout=httpx.Timeout(self.cfg.timeout, connect=1),
                limits=httpx.Limits(
                    max_connections=4, max_keepalive_connections=2, keepalive_expiry=5
                ),
            )
        stats = {}

        async def trace(event, info):
            if event == "connection.connect_tcp.started":
                stats["started"] = time.perf_counter()
            if event == "connection.connect_tcp.complete":
                stats["connect_ms"] = (
                    time.perf_counter() - stats.pop("started")
                ) * 1000

        try:
            r = await self.client.post(
                f"http://127.0.0.1:{self.cfg.bridge_port}/invoke",
                json=dict(tool=t, action=a, params=p, document_id=doc),
                headers={"Authorization": "Bearer " + key},
                extensions={"trace": trace} if self.observe else {},
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise Unavailable("Start Fusion and FusionDesignBridge") from None
        except httpx.TransportError:
            raise UnknownOutcome("Bridge disconnected. Inspect before retry.") from None
        if r.status_code != 200:
            raise Unavailable(
                f"Bridge HTTP {r.status_code}. Check local credentials and port."
            )
        try:
            data = r.json()
            if self.observe:
                self.observe(
                    dict(stats, bytes=len(r.content), **data.get("timing", {}))
                )
            if not data["ok"]:
                if data.get("type") == "Timeout":
                    if data["error"] == "Not started":
                        raise NotStarted(data["error"])
                    raise UnknownOutcome(data["error"])
                raise ValueError(data["error"])
            return data["result"]
        except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
            raise UnknownOutcome(
                "Invalid Bridge reply. Inspect before retry."
            ) from None


READS = {
    ("document", "list"): ("document", {"operation": "open"}),
    ("inspect", "bodies"): ("bodies", {}),
    ("inspect", "licensing"): ("licensing", {}),
    ("inspect", "selection"): ("selection", {}),
    ("inspect", "timeline"): ("timeline", {}),
    ("history", "list"): ("timeline", {}),
    ("parameters", "list"): ("userParameters", {}),
    ("sketch", "list"): ("sketches", {}),
    ("api_search", "search"): ("apiDocumentation", {}),
    ("capture", "get"): ("screenshot", {}),
}


def native_value(v, unit="mm"):
    return f"{v} {unit}" if isinstance(v, (int, float)) else str(v)


def translate(t, a, p):
    if t == "projects" and a in ("list", "search") and "hub_id" not in p:
        return "read", {"queryType": "projects"}
    if t == "files" and a == "search" and "folder_id" not in p:
        args = {"queryType": "document", "operation": "search", "name": p["query"]}
        if "project_id" in p:
            args["project"] = desktop_alias(p["project_id"])
        return "read", args
    if t == "native":
        if a == "read":
            args = p.get("arguments", {})
            if "queryType" in args:
                raise ValueError("Duplicate queryType")
            return "read", dict(queryType=p["queryType"], **args)
        if a in ("create", "update") and p["featureType"] not in {
            "appearance",
            "box",
            "circularPattern",
            "coil",
            "cylinder",
            "chamfer",
            "constructionPlane",
            "extrude",
            "fillet",
            "hole",
            "material",
            "projectToSketch",
            "revolve",
            "shell",
            "sketch",
            "sketchEntity",
            "sphere",
            "rectangularPattern",
            "sketchCircularPattern",
            "sketchRectangularPattern",
            "split",
            "selectionSet",
            "torus",
            "userParameter",
            "modelParameter",
            "materialAppearance",
            "visibility",
            "highlight",
            "activeSelection",
        }:
            raise ValueError("Unsupported native feature type")
        return a, p
    if "component" in p or p.get("all") or p.get("view"):
        return None
    if t == "sketch" and a == "create" and p.get("plane", "XY") in ("XY", "XZ", "YZ"):
        obj = {"basePlaneType": "constructionPlane", "planeName": p.get("plane", "XY")}
        if "name" in p:
            obj["sketchName"] = p["name"]
        return "create", {"featureType": "sketch", "object": obj}
    if (
        t == "modify"
        and a == "delete"
        and p["target"] == p["confirm_name"]
        and isinstance(p["target"], str)
        and p["target"].strip()
    ):
        return "delete", {"featureNames": [p["target"]], "deleteAll": False}
    if (
        t == "modify"
        and isinstance(p.get("entities"), list)
        and all(type(x) is int for x in p["entities"])
        and "name" not in p
    ):
        tokens = p["entities"]
        if a == "fillet":
            obj = {
                "filletType": "constantRadius",
                "edgeRadiusMap": {native_value(p["radius"]): tokens},
            }
        elif a == "chamfer":
            obj = {
                "edgeTokens": tokens,
                "offset": native_value(p["distance"]),
                "tangentChain": False,
            }
        elif a == "shell":
            obj = {
                "targetFaceEntityTokens": tokens,
                "thickness": native_value(p["thickness"]),
                "isClosedShell": False,
            }
        else:
            return None
        return "create", {"featureType": a, "object": obj}
    if (
        t == "feature"
        and a in ("revolve", "extrude")
        and type(p.get("sketch")) is int
        and not set(p).intersection({"index", "name", "negative", "participants"})
    ):
        obj = {
            "profileTokens": [p["sketch"]],
            "operation": {
                "new": "NewBody",
                "cut": "Cut",
                "join": "Join",
                "intersect": "Intersect",
            }[p.get("operation_type", "new")],
        }
        if a == "extrude":
            obj.update(direction="oneSide", distance=native_value(p["distance"]))
        else:
            obj.update(
                axisToken=p["axis"].lower()
                if isinstance(p["axis"], str)
                else p["axis"],
                extentType="angle",
                angle=native_value(p.get("angle", 360), "deg"),
                extentDirection="oneSide",
            )
        return "create", {"featureType": a, "object": obj}
    if (t, a) in READS:
        q, extra = READS[t, a]
        return "read", {
            "queryType": q,
            **extra,
            **{k: v for k, v in p.items() if k != "all"},
        }
    if t == "history" and a in ("undo", "redo"):
        return "update", {"featureType": a}
    if t in ("files", "document") and a == "open":
        return "execute", {
            "featureType": "document",
            "object": {"operation": "open", "fileId": p["file_id"]},
        }
    if t == "document" and a == "save" and not p:
        return "execute", {"featureType": "document", "object": {"operation": "save"}}
    if t == "parameters" and a in ("create", "update"):
        item = {"name": p["name"], "expression": str(p["value"])}
        if isinstance(p["value"], (int, float)):
            item["expression"] += " " + p.get("unit", "mm")
        if "comment" in p:
            item["comment"] = p["comment"]
        if a == "create":
            item["unit"] = p.get("unit", "mm")
        return a, {
            "featureType": "userParameter",
            ("object" if a == "create" else "modifications"): {"parameters": [item]},
        }
    return None


def native_page(t, p, value):
    projects = t == "projects"
    key = "projects" if projects else "results"
    if not isinstance(value, dict) or not isinstance(value.get(key), list):
        raise ValueError("Unexpected desktop data response. Check fusion_capabilities.")
    rows = []
    for item in value[key]:
        if projects:
            if p.get("query", "").casefold() not in item["name"].casefold():
                continue
            rows.append({"project_id": item["id"], "name": item["name"]})
        else:
            if "project_id" in p and item.get("parentProjectId") not in (
                p["project_id"],
                desktop_alias(p["project_id"]),
            ):
                continue
            rows.append(
                {
                    "file_id": item["id"],
                    "name": item["name"],
                    "project_id": item.get("parentProjectId"),
                    "project": item.get("parentProject"),
                    "folder": item.get("parentFolder"),
                }
            )
    start = p.get("page_start", 0)
    stop = start + p.get("limit", 25)
    page = {
        "items": rows[start:stop],
        "total": len(rows),
        "next_start": stop if stop < len(rows) else None,
        "scope": "active_hub" if projects else "desktop_search",
    }
    if not projects:
        page["exhaustive"] = False
    return page


def operation(name):
    name = re.sub("[^a-z]", "", name.lower())
    for op in ("create", "read", "update", "execute", "delete"):
        if name in {op, "mcp" + op, "fusion" + op, "fusionmcp" + op}:
            return op


def supports(tool, args):
    if not tool:
        return False
    schema = tool.inputSchema
    if not set(args) <= schema.get("properties", {}).keys():
        return False
    try:
        jsonschema.validate(args, schema)
    except (jsonschema.ValidationError, jsonschema.SchemaError):
        return False
    return True


def unpack(reply):
    data = reply.structuredContent
    texts = [x.text for x in reply.content if x.type == "text"]
    if data is None:
        try:
            data = json.loads(texts[0]) if len(texts) == 1 else texts
        except ValueError:
            data = texts[0]
    if (
        reply.isError
        or isinstance(data, dict)
        and (
            data.get("success") is False
            or data.get("errorCount")
            or data.get("skippedParameters")
        )
    ):
        raise ValueError(str(data)[:1400])
    for block in reply.content:
        if block.type == "image" and block.mimeType == "image/png":
            return {"png": block.data}
    if isinstance(data, dict):
        for key in ("imageBase64", "base64", "image", "data", "screenshot"):
            if isinstance(data.get(key), str) and data[key].startswith(
                ("iVBOR", "data:image/png;base64,")
            ):
                return {"png": data[key].split(",")[-1]}
    return data


class Native:
    def __init__(self, cfg):
        self.cfg = cfg
        self.worker = None
        self.queue = asyncio.Queue()
        self.tools = {}
        self.found = {}
        self.session_id = None

    async def _listen(self, ready):
        try:
            async with httpx.AsyncClient(
                trust_env=False, timeout=httpx.Timeout(self.cfg.timeout, connect=0.8)
            ) as client:
                async with streamable_http_client(
                    f"http://127.0.0.1:{self.cfg.native_port}/mcp", http_client=client
                ) as (r, w, _):
                    async with ClientSession(
                        r, w, read_timeout_seconds=timedelta(seconds=self.cfg.timeout)
                    ) as session:
                        info = await session.initialize()
                        self.info = info.serverInfo.model_dump(exclude_none=True)
                        ready.set_result(True)
                        while True:
                            op, args, fut = await self.queue.get()
                            try:
                                if op == "list":
                                    items = []
                                    cursor = None
                                    while True:
                                        page = await session.list_tools(cursor=cursor)
                                        items.extend(page.tools)
                                        cursor = page.nextCursor
                                        if not cursor:
                                            break
                                    result = items
                                else:
                                    result = await session.call_tool(op, args)
                                if not fut.done():
                                    fut.set_result(result)
                            except Exception:
                                if not fut.done():
                                    fut.set_exception(
                                        UnknownOutcome(
                                            "Native connection lost. Re-inspect before retry."
                                        )
                                    )
                                return
        except Exception:
            if not ready.done():
                ready.set_exception(
                    Unavailable(
                        "Enable Fusion MCP Server in Preferences > General > API"
                    )
                )
        finally:
            self.tools = {}
            self.found = {}

    async def connect(self):
        if not self.worker or self.worker.done():
            self.queue = asyncio.Queue()
            ready = asyncio.get_running_loop().create_future()
            self.worker = asyncio.create_task(self._listen(ready))
            try:
                await asyncio.wait_for(ready, 4)
            except TimeoutError:
                self.worker.cancel()
                raise Unavailable("Native handshake timed out") from None

    async def request(self, name, args):
        f = asyncio.get_running_loop().create_future()
        await self.queue.put((name, args, f))
        try:
            return await asyncio.wait_for(f, self.cfg.timeout)
        except TimeoutError:
            self.worker.cancel()
            raise UnknownOutcome(
                "Native timed out. Check document before retry."
            ) from None

    async def discover(self, refresh=False):
        await self.connect()
        if refresh or not self.found:
            items = await self.request("list", {})
            self.found = {x.name: x for x in items}
            self.tools = {operation(x.name): x for x in items if operation(x.name)}
        return self.found

    async def call(self, op, args):
        tool = self.tools.get(op)
        if not supports(tool, args):
            raise Unavailable("No compatible native schema. Read fusion_capabilities.")
        return unpack(await self.request(tool.name, args))

    async def active(self):
        data = await self.call("read", {"queryType": "document", "operation": "open"})
        docs = data.get("results", []) if isinstance(data, dict) else data
        ids = [
            str(x["id"])
            for x in docs
            if isinstance(x, dict) and x.get("isActive") and x.get("id")
        ]
        return "native:" + ids[0] if len(ids) == 1 else None

    async def close(self):
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
