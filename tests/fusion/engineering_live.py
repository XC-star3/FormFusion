"""On four fresh unsaved designs: edit dimensions, measure, check motion and export."""

import asyncio
import json
import math
import uuid

from live import client, invoke

from fusion_mcp.config import ROOT, SKILL


def close(a, b):
    assert math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-5), (a, b)


async def main():
    folder = ROOT / ".local" / ("engineering-" + uuid.uuid4().hex[:10])
    folder.mkdir(parents=True)
    edits = {
        "mounting-plate": {
            "plate_length": 160,
            "plate_thickness": 10,
            "hole_diameter": 8,
        },
        "flange": {"pitch_diameter": 64, "bolt_count": 8, "flange_thickness": 10},
        "enclosure": {"case_h": 36, "wall": 2.5},
        "assembly": {"rotor_diameter": 12, "rotor_length": 30},
    }
    async with client() as c:
        for name, changes in edits.items():
            job = json.loads((SKILL / f"examples/{name}.json").read_text("utf8"))
            if name == "mounting-plate":
                job["review"] = {
                    "process": "cnc",
                    "features": [
                        {
                            "kind": "hole",
                            "id": "mount",
                            "diameter": "$hole_diameter",
                            "edge_distance": "$hole_margin",
                            "depth": "$plate_thickness",
                        }
                    ],
                }
            plan = await invoke(c, "batch", "check", **job)
            result = await invoke(c, "batch", "run", **job)
            doc = result["document_id"]
            assert (
                result["state"] == "completed"
                and result["validation"]["fully_constrained"]
            )
            snap = await invoke(c, "snapshot", "take", doc, measure=True)
            for key, value in changes.items():
                await invoke(c, "parameters", "set", doc, name=key, value=value)
            delta = await invoke(c, "compare", "delta", doc, before=snap["snapshot_id"])
            assert delta["health"]["healthy"] and delta["health"]["fully_constrained"]
            assert set(changes) <= {
                x["key"]["name"] for x in delta["changes"]["parameters"]
            }
            if name != "assembly":
                (body,) = (
                    await invoke(c, "inspect", "summary", doc, sections=["bodies"])
                )["bodies"]
            if name == "mounting-plate":
                assert plan["review"] == result["review"]
                report = await invoke(c, "dfm", "inspect", doc, **job["review"])
                close(report["features"]["mount"]["metrics"]["radial_web_mm"], 6)
                plate = {
                    k: v[1:] for k, v in job["steps"][0].items() if v.startswith("$")
                }
                verified = await invoke(
                    c, "plate", "verify", doc, body=body["token"], **plate
                )
                assert verified["matches"], verified
                close(
                    verified["measured"]["volume_mm3"],
                    (160 * 80 - (4 - math.pi) * 25 - 64 * math.pi) * 10,
                )
                print(name, "verified", verified["measured"], flush=True)
            if name == "flange":
                faces = await invoke(c, "geometry", "faces", doc, body=body["token"])
                centers = [
                    f["origin_mm"][:2]
                    for f in faces
                    if math.isclose(f.get("radius_mm", 0), 3)
                ]
                assert len(centers) == 8
                for x, y in centers:
                    close(math.hypot(x, y), 32)
                close(body["volume_mm3"], math.pi * (40**2 - 8 * 3**2) * 10)
                print(
                    name,
                    len(centers),
                    "holes, pitch 64",
                    body["volume_mm3"],
                    flush=True,
                )
            if name == "enclosure":
                outside = 100 * 65 - (4 - math.pi) * 16
                inside = 95 * 60 - (4 - math.pi) * 1.5**2
                close(body["volume_mm3"], outside * 36 - inside * 33.5)
                print(name, "wall 2.5", body["volume_mm3"], flush=True)
            if name == "assembly":
                base, rotor = [result["results"][k]["path"] for k in ("base", "shaft")]
                (shaft,) = (
                    await invoke(
                        c,
                        "inspect",
                        "summary",
                        doc,
                        component=rotor,
                        sections=["bodies"],
                    )
                )["bodies"]
                close(shaft["volume_mm3"], math.pi * 36 * 30)
                assert (await invoke(c, "occurrence", "get", doc, occurrence=base))[
                    "grounded"
                ]
                initial = await invoke(c, "motion", "get", doc, joint="Pivot")
                try:
                    for angle in (0, 45, 90):
                        await invoke(
                            c, "motion", "set", doc, joint="Pivot", value=angle
                        )
                        close(
                            (await invoke(c, "motion", "get", doc, joint="Pivot"))[
                                "value"
                            ],
                            angle,
                        )
                        collisions = await invoke(
                            c, "interference", "check", doc, occurrences=[base, rotor]
                        )
                        assert not collisions
                finally:
                    await invoke(
                        c, "motion", "set", doc, joint="Pivot", value=initial["value"]
                    )
                close(
                    (await invoke(c, "motion", "get", doc, joint="Pivot"))["value"],
                    initial["value"],
                )
                print(
                    name,
                    "volume",
                    shaft["volume_mm3"],
                    "0/45/90 deg clear, restored",
                    flush=True,
                )
            check = await invoke(c, "validate", "check", doc)
            assert check["healthy"] and check["fully_constrained"]
            dest = folder / f"{name}.step"
            exported = await invoke(c, "export", "step", doc, path=str(dest))
            assert (
                dest.stat().st_size == exported["bytes"]
                and b"ISO-10303-21" in dest.read_bytes()[:120]
            )
            print(name, "STEP", exported["bytes"], "bytes", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
