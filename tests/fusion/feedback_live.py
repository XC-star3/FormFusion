"""Compare a single hole parameter change on a fresh unsaved test plate."""

import asyncio
import base64
import json
import math
import struct

from live import client, invoke

from fusion_mcp.config import SKILL


async def main():
    async with client() as c:
        group = await invoke(c, "capabilities", "list", group="review", detail=True)
        assert (
            "schema" in group["operations"]["compare"]
            and "feature" not in group["operations"]
        )
        spec = json.loads((SKILL / "examples/mounting-plate.json").read_text("utf8"))
        task = await invoke(c, "batch", "run", **spec)
        doc = task["document_id"]
        assert task["state"] == "completed"
        snap = await invoke(
            c, "snapshot", "take", doc, measure=True, view="top", width=800, height=600
        )
        key = snap["snapshot_id"]
        await invoke(c, "parameters", "set", doc, name="hole_diameter", value=8)
        report = await invoke(c, "compare", "delta", doc, before=key)
        assert report["health"]["healthy"] and report["health"]["fully_constrained"]
        changes = report["changes"]
        assert [r["key"]["name"] for r in changes["parameters"]] == ["hole_diameter"]
        mm = changes["measurements"][0]
        for k, d in [("before", 6), ("after", 8)]:
            cylinders = mm[k]["cylinders"]
            assert [x["diameter_mm"] for x in cylinders] == [d] * 4
            assert [x["origin_mm"][:2] for x in cylinders] == [
                [10, 10],
                [10, 70],
                [110, 10],
                [110, 70],
            ]
        original = await invoke(
            c, "snapshot", "get", doc, snapshot_id=key, sections=["bodies"]
        )
        final = await invoke(c, "inspect", "summary", doc, sections=["bodies"])
        assert set(original) == set(final) == {"bodies", "document_id"}
        decrease = (
            original["bodies"][0]["volume_mm3"] - final["bodies"][0]["volume_mm3"]
        )
        assert math.isclose(decrease, math.pi * 28 * 8, rel_tol=1e-6)
        assert (
            changes["bodies"][0]["after"]["volume_mm3"]
            == final["bodies"][0]["volume_mm3"]
        )
        full = await invoke(c, "compare", "diff", doc, before=key)
        assert set(full) == set(changes) & {
            "bodies",
            "parameters",
            "timeline",
            "components",
            "sketches",
            "joints",
        }
        assert report["workflow_feature_hints"] == ["Hole_Mounting"]
        if (await invoke(c, "status", "get"))["bridge"].get("parameter_owners"):
            assert "Hole_Mounting" in {o["name"] for o in report["affected_features"]}
        res = await c.call_tool(
            "fusion_compare",
            {
                "action": "delta",
                "document_id": doc,
                "params": {"before": key, "images": True},
            },
        )
        assert not res.isError and [item.type for item in res.content] == [
            "text",
            "image",
            "image",
        ]
        images = [base64.b64decode(x.data) for x in res.content[1:]]
        assert images[0] != images[1]
        for img in images:
            assert img.startswith(bytes.fromhex("89504e47")) and struct.unpack(
                ">II", img[16:24]
            ) == (800, 600)
        print(
            "validated",
            report["changed_sections"],
            report["workflow_feature_hints"],
            report["affected_features"],
            report["owner_mapping"],
            "volume decrease",
            round(decrease, 5),
            "mm3, PNG pair OK",
        )


if __name__ == "__main__":
    asyncio.run(main())
