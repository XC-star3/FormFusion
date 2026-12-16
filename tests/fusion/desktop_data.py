"""Opt-in read-only desktop smoke test. Print counts only, never project/file IDs."""

import asyncio

from fusion_mcp.config import settings
from fusion_mcp.engine import Engine
from fusion_mcp.project_ids import desktop_alias


async def run():
    service = Engine(settings())

    async def call(tool, action, **params):
        backend, result = await service.invoke(
            tool, {"action": action, "params": params}, "desktop-read-test"
        )
        print(tool, action, backend, result.get("total", "OK"), flush=True)
        return result

    async def all_projects(**params):
        rows = []
        start = 0
        while True:
            page = await call("projects", "list", **params, page_start=start, limit=100)
            rows.extend(page["items"])
            if page["next_start"] is None:
                return rows
            assert page["next_start"] > start
            start = page["next_start"]

    try:
        before = await service.status()
        assert before["native"] and "files" in before["bridge"]["handlers"]
        await call("hubs", "list")
        h = await call("hubs", "get")
        native = await all_projects()
        bridge = await all_projects(hub_id=h["hub_id"])
        assert {r["project_id"] for r in native} == {
            desktop_alias(r["project_id"]) for r in bridge
        }
        print("Matched project IDs:", len(bridge))
        if native:
            await call("projects", "search", query=native[0]["name"])
        results = await call("files", "search", query="*", limit=5)
        assert results["exhaustive"] is False
        if not results["items"]:
            print("No search samples. File checks skipped.")
            return
        sample = results["items"][0]
        pid = sample["project_id"]
        project = await call("projects", "get", project_id=pid)
        root = await call("folders", "list", project_id=pid, limit=3)
        assert root["folder"]["folder_id"] == project["root_folder_id"]
        await call("files", "list", project_id=pid, limit=2)
        details = await call("files", "get", file_id=sample["file_id"])
        assert details["project_id"] == project["project_id"]
        await call("folders", "get", folder_id=details["folder_id"])
        local = await call(
            "files", "search", folder_id=details["folder_id"], query=details["name"]
        )
        assert any(x["file_id"] == sample["file_id"] for x in local["items"])
        scoped = await call(
            "files", "search", project_id=project["project_id"], query=sample["name"]
        )
        assert any(x["file_id"] == sample["file_id"] for x in scoped["items"])
        history = await call("versions", "list", file_id=sample["file_id"])
        assert history["items"][0]["version_id"] == details["version_id"]
        v = await call(
            "versions",
            "get",
            file_id=sample["file_id"],
            version_id=details["version_id"],
        )
        assert v["file_id"] == sample["file_id"]
        assert before["document_id"] == (await service.status())["document_id"]
        print("Desktop read checks passed. Active document unchanged.")
    finally:
        await service.close()


if __name__ == "__main__":
    asyncio.run(run())
