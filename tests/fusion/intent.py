"""Opt-in desktop acceptance. Audit active design, create two unsaved tests, restore tab."""

import asyncio
import json
from collections import Counter

from live import client, invoke

from fusion_mcp.config import ROOT


async def main():
    async with client() as c:
        status = await invoke(c, "status", "get")
        original = status["document_id"]
        print("Bridge", status["bridge"]["bridge_version"], flush=True)
        if original:
            audit = await invoke(c, "design_audit", "inspect", original)
            print(
                audit["intent"],
                audit["counts"],
                Counter(x["code"] for x in audit["findings"]),
                flush=True,
            )
        known = {d["document_id"] for d in await invoke(c, "document", "list")}
        try:
            args = dict(
                parameters={"joint_pitch": 120, "brace": "joint_pitch / 2"},
                spans=[
                    dict(name="Pitch", parameter="joint_pitch"),
                    dict(name="Brace", parameter="brace", axis="y", plane="XZ"),
                ],
            )
            plan = await invoke(c, "skeleton", "plan", **args)
            assert plan["parameters"]["dependencies"]["brace"] == ["joint_pitch"]
            result = await invoke(c, "skeleton", "create", **args)
            doc = result["document_id"]
            assert doc not in known
            print("skeleton", result["validation"], flush=True)
            assert result["validation"]["fully_constrained"]
            summary = await invoke(c, "inspect", "summary", doc)
            assert len(summary["sketches"]) == 2 and not summary["bodies"]
            job = json.loads(
                (ROOT / "skills/fusion-design/examples/mounting-plate.json").read_text()
            )
            trials = dict(
                job=job,
                cases=[
                    dict(
                        parameter="plate_length",
                        value_mm=160,
                        expected_size_mm=[160, 80, 8],
                    ),
                    dict(
                        parameter="plate_thickness",
                        value_mm=10,
                        expected_size_mm=[120, 80, 10],
                    ),
                ],
            )
            await invoke(c, "robustness_test", "check", **trials)
            data = await invoke(c, "robustness_test", "run", **trials)
            assert data["document_id"] not in known | {doc}
            for item in data["cases"]:
                print(
                    item["parameter"],
                    item["changed"]["size_mm"],
                    item["checks"],
                    item["restored"],
                    flush=True,
                )
                assert item["passed"] and item["restored"]
            assert len(data["cases"]) == 2
        finally:
            active = (await invoke(c, "status", "get"))["document_id"]
            if original and active and active not in known:
                await invoke(c, "document", "activate", target=original)
                assert (await invoke(c, "status", "get"))["document_id"] == original


if __name__ == "__main__":
    asyncio.run(main())
