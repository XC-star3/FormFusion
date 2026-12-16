"""Exercise the example library in one new unsaved hybrid document."""

import asyncio
import json

from live import client, invoke

from fusion_mcp.config import SKILL


async def main():
    async with client() as c:
        doc = (await invoke(c, "document", "new", intent="hybrid"))["document_id"]
        print(doc, flush=True)
        errors = []
        for index, path in enumerate(sorted((SKILL / "examples").glob("*.json"))):
            job = json.loads(path.read_text())
            try:
                if path.stem != "assembly":
                    occ = await invoke(
                        c,
                        "component",
                        "create",
                        doc,
                        name=path.stem.replace("-", "_"),
                        offset=[(index % 4) * 160, (index // 4) * 130, 0],
                    )
                    for step in job["steps"]:
                        step["component"] = occ["path"]
                res = await invoke(c, "batch", "run", doc, **job)
                assert res["state"] == "completed"
                if path.stem == "assembly":
                    print(
                        "rotation", await invoke(c, "motion", "get", doc, joint="Pivot")
                    )
                else:
                    bodies = await invoke(
                        c, "inspect", "bodies", doc, component=occ["path"]
                    )
                    assert len(bodies) == 1 and bodies[0]["volume_mm3"] > 0
                    if path.stem == "cube":
                        assert abs(bodies[0]["volume_mm3"] - 1000) < 1e-5
                    print(path.stem, bodies[0]["volume_mm3"], flush=True)
            except Exception as exc:
                errors.append(path.stem)
                print(path.stem, str(exc)[:590], flush=True)
        if errors:
            raise RuntimeError(errors)


if __name__ == "__main__":
    asyncio.run(main())
