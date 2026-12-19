"""Opt-in review of the A5 demo. Read-only unless --sweep is explicitly requested."""

import argparse
import asyncio
import math

from live import client, invoke

NAME = "A5-00 Robot Arm · v0.7.0"
R2 = NAME + " R2"
AXES = {"J1", "J2", "J3", "J4", "J5"}
ROCKERS = {"UpperInner", "UpperOuter", "UpperFinger", "LowerOuter", "LowerFinger"}


async def review(doc, sweep):
    async with client() as c:
        status = await invoke(c, "status", "get")
        title = doc.split(":", 2)[-1]
        if status["document_id"] != doc or title not in (NAME, R2):
            raise ValueError(
                "Activate the saved A5 demo and verify its Bridge document ID"
            )
        await invoke(c, "capabilities", "list", tool="assembly_overview")
        if (status.get("bridge") or {}).get("assembly_overview") == 1:
            data = await invoke(c, "assembly_overview", "get", doc)
        else:
            # Avoid fetching metadata for every linked occurrence on older add-ins.
            parts = await invoke(
                c, "inspect", "summary", doc, sections=["joints", "bodies"]
            )
            data = {
                "joint_names": [j["name"] for j in parts["joints"]],
                "joint_count": len(parts["joints"]),
                "root_body_count": len(parts["bodies"]),
                "validation": await invoke(c, "validate", "check", doc),
            }
        r2 = title == R2
        fingers = ROCKERS | {"Grip"} if r2 else {"GripUpper", "GripLower"}
        expected = AXES | fingers
        if (
            set(data["joint_names"]) != expected
            or data["joint_count"] != len(expected)
            or data["root_body_count"]
        ):
            raise ValueError("Unexpected root joints or bodies")
        check = data["validation"]
        if not check["healthy"] or not check["fully_constrained"]:
            raise ValueError("Review timeline and constraints")
        if r2:
            pads = [f"A5-S17 Balanced Jaw:{i}+A5-P27 Grip Liner:1" for i in (1, 2)]
            joint, channel = "Grip", "rotation"
            values = [0, 10.8, 22, 30, 36.9, 48.6]
            watch = [dict(joint=j, channel=channel) for j in sorted(ROCKERS)]
        else:
            pads = [f"A5-S06 Finger:{i}+A5-P10 Pad:1" for i in (1, 2)]
            joint, channel = "GripUpper", "slide"
            values = [0, 30, 60]
            watch = [dict(joint="GripLower", channel=channel)]

        def opening(value):
            return 160 * math.sin(math.radians(value)) if r2 else 2 * value

        driver = await invoke(c, "motion", "get", doc, joint=joint, channel=channel)
        gap = await invoke(
            c, "assembly_place", "clearance", doc, first=pads[0], second=pads[1]
        )
        if not math.isclose(gap["distance_mm"], opening(driver["value"]), abs_tol=1e-5):
            raise ValueError("Unexpected pad clearance")
        print(f"Root joints: {len(expected)}, gap: {gap['distance_mm']:.3f} mm")
        if sweep:
            result = await invoke(
                c,
                "motion_sweep",
                "run",
                doc,
                joint=joint,
                channel=channel,
                values=values,
                watch=watch,
                gap=pads,
                expected_gap_mm=list(map(opening, values)),
                occurrences=pads,
            )
            if (
                not result["restored"]
                or result["collisions"]
                or len(result["samples"]) != len(values)
            ):
                raise RuntimeError("Inspect final pose and pad clearance")
            for row in result["samples"]:
                for observed in row["watch"]:
                    sign = (
                        -1 if observed["joint"] in {"UpperInner", "UpperOuter"} else 1
                    )
                    if not math.isclose(
                        observed["value"], sign * row["actual"], abs_tol=1e-5
                    ):
                        raise RuntimeError("Inspect the parallel linkage")
            print(
                "Restored, measured mm",
                [round(x["gap_mm"], 4) for x in result["samples"]],
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document-id", required=True)
    parser.add_argument(
        "--sweep",
        action="store_true",
        help="Drive and restore the gripper. This can mark the document modified.",
    )
    args = parser.parse_args()
    asyncio.run(review(args.document_id, args.sweep))
