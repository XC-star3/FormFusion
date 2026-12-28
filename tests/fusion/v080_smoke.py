"""Opt-in current-version acceptance on a fresh, unsaved Fusion mounting plate."""

import argparse
import asyncio
import base64
import json
import math
import struct
import uuid
from pathlib import Path

from fusion_mcp import __version__
from fusion_mcp.config import ROOT
from fusion_mcp.feedback import stable

if __package__:
    from .live import client, invoke
else:
    from live import client, invoke


BRIDGE_VERSION = __version__
FEATURES = ("assembly_overview", "plate_recipe", "snapshot_summary")
ORIGINAL = {"plate_length": 120, "plate_thickness": 8, "hole_diameter": 6}
EDITED = {"plate_length": 160, "plate_thickness": 10, "hole_diameter": 8}
WIDTH = 80
MARGIN = 10
CORNER_RADIUS = 5
IMAGE_SIZE = (960, 600)


class UnconfirmedParameterWrite(RuntimeError):
    pass


async def expect_error(session, tool, action, expected, document_id=None):
    args = {"action": action, "params": {}}
    if document_id is not None:
        args["document_id"] = document_id
    reply = await session.call_tool("fusion_" + tool, args)
    message = (reply.structuredContent or {}).get("error", "")
    if not reply.isError or expected not in message:
        raise RuntimeError(f"{tool}.{action} did not report {expected!r}: {message!r}")


def require_bridge(status, expected_bridge=BRIDGE_VERSION):
    if status.get("server_version") != BRIDGE_VERSION:
        raise RuntimeError(
            f"Expected MCP server {BRIDGE_VERSION}, reconnect the client"
        )
    bridge = status.get("bridge")
    if not bridge:
        raise RuntimeError("FusionDesignBridge is not connected")
    version = bridge.get("bridge_version")
    if version != expected_bridge:
        raise RuntimeError(f"Expected Bridge {expected_bridge}, got {version!r}")
    missing = [key for key in FEATURES if bridge.get(key) != 1]
    if "visual_review" not in bridge.get("handlers", []):
        missing.append("visual_review")
    if missing:
        raise RuntimeError("Missing Bridge capabilities: " + ", ".join(missing))
    return bridge


def require_healthy(report, stage):
    if not report.get("healthy") or not report.get("fully_constrained"):
        raise RuntimeError(f"{stage}: plate is unhealthy or underconstrained")


def close(actual, expected):
    return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-5)


def verify_geometry(body, faces, parameters, stage):
    length = parameters["plate_length"]
    thickness = parameters["plate_thickness"]
    radius = parameters["hole_diameter"] / 2
    expected_volume = (
        length * WIDTH - (4 - math.pi) * CORNER_RADIUS**2 - 4 * math.pi * radius**2
    ) * thickness
    if not close(body["volume_mm3"], expected_volume):
        raise RuntimeError(
            f"{stage}: expected {expected_volume} mm³, got {body['volume_mm3']}"
        )

    # R5 corner cylinders are larger than either mounting hole.
    holes = [
        face
        for face in faces
        if face["geometry"] == "Cylinder" and close(face["radius_mm"], radius)
    ]
    expected_centers = [
        (x, y) for x in (MARGIN, length - MARGIN) for y in (MARGIN, WIDTH - MARGIN)
    ]
    centers = [tuple(face["origin_mm"][:2]) for face in holes]
    # Match inside the coordinate tolerance without relying on face order or
    # sorting points whose X coordinates should be identical to one another.
    for x, y in expected_centers:
        matches = [p for p in centers if close(p[0], x) and close(p[1], y)]
        if len(matches) != 1 or len(holes) != 4:
            raise RuntimeError(
                f"{stage}: expected hole centers {expected_centers}, got {centers}"
            )
    for face in holes:
        x, y, z = face["axis"]
        if not (close(x, 0) and close(y, 0) and close(abs(z), 1)):
            raise RuntimeError(f"{stage}: mounting hole axis is not vertical")
        if not close(face["area_mm2"], 2 * math.pi * radius * thickness):
            raise RuntimeError(
                f"{stage}: mounting hole does not span the plate thickness"
            )
    return {
        "volume_mm3": body["volume_mm3"],
        "hole_centers_mm": sorted(centers),
    }


async def inspect_plate(session, doc, expected, stage):
    summary = await invoke(
        session, "inspect", "summary", doc, sections=["bodies", "parameters"]
    )
    if summary["document_id"] != doc or len(summary["bodies"]) != 1:
        raise RuntimeError(f"{stage}: expected one body in the new plate document")
    rows = {p["name"]: p["internal_value"] for p in summary["parameters"]}
    # Fusion returns internal length values in centimeters.
    for name, value in expected.items():
        if name not in rows or not close(rows[name] * 10, value):
            raise RuntimeError(f"{stage}: expected parameter {name} to be {value} mm")
    body = summary["bodies"][0]
    faces = await invoke(session, "geometry", "faces", doc, body=body["token"])
    measured = verify_geometry(body, faces, expected, stage)
    require_healthy(await invoke(session, "validate", "check", doc), stage)
    return body["token"], measured


async def read_parameters(session, doc):
    summary = await invoke(session, "inspect", "summary", doc, sections=["parameters"])
    if summary["document_id"] != doc:
        raise RuntimeError(f"Active document changed while checking {doc}")
    return {row["name"]: row for row in summary["parameters"]}


async def set_parameter(session, doc, name, value):
    try:
        reply = await session.call_tool(
            "fusion_parameters",
            {
                "action": "set",
                "document_id": doc,
                "params": {"name": name, "value": value},
            },
        )
    except Exception as exc:
        raise UnconfirmedParameterWrite(
            f"Unconfirmed write to {name} in {doc}: {exc}"
        ) from exc
    payload = reply.structuredContent or {}
    if payload.get("outcome") == "unknown" or not payload:
        raise UnconfirmedParameterWrite(
            f"Unconfirmed write to {name} in {doc}: {payload.get('error', 'Missing response')}"
        )
    if reply.isError or payload.get("ok") is not True:
        raise RuntimeError(payload.get("error", f"Failed to set {name}"))


def confirm_parameter_state(rows, baseline, expected, pending=None):
    if rows.keys() != baseline.keys():
        raise RuntimeError("User parameters were added or removed")
    for name, row in rows.items():
        original = baseline[name]
        if row["unit"] != original["unit"]:
            raise RuntimeError(f"Unit changed for {name}")
        if name not in expected:
            # Dependent parameters are expected to recalculate while their
            # expressions stay the same.
            if row["expression"] != original["expression"]:
                raise RuntimeError(f"Expression changed for {name}")
            continue
        values = (
            (expected[name], EDITED[name]) if name == pending else (expected[name],)
        )
        expressions = {
            value: original["expression"] if value == ORIGINAL[name] else f"{value} mm"
            for value in values
        }
        if not any(
            close(row["internal_value"] * 10, value)
            and row["expression"].split() == expression.split()
            for value, expression in expressions.items()
        ):
            raise RuntimeError(f"Unexpected value or expression for {name}")


async def exercise_parameters(primary, secondary, doc):
    baseline = await read_parameters(secondary, doc)
    expected = ORIGINAL.copy()
    confirm_parameter_state(baseline, baseline, expected)
    attempted = []
    pending = None
    unconfirmed = False
    try:
        for name, value in EDITED.items():
            attempted.append(name)
            pending = name
            await set_parameter(secondary, doc, name, value)
            expected[name] = value
            pending = None
        _, edited = await inspect_plate(primary, doc, EDITED, "edited")
    except UnconfirmedParameterWrite:
        unconfirmed = True
        raise
    except asyncio.CancelledError:
        attempted.clear()
        raise
    finally:
        for name in reversed(attempted):
            try:
                rows = await read_parameters(secondary, doc)
                confirm_parameter_state(rows, baseline, expected, pending)
            except Exception as exc:
                raise RuntimeError(f"Stopped restoring {doc}: {exc}") from exc
            unchanged = close(rows[name]["internal_value"] * 10, ORIGINAL[name])
            if unconfirmed and unchanged:
                raise RuntimeError(
                    f"Stopped restoring {doc}: unconfirmed write to {name} may still complete"
                )
            if not unchanged:
                await set_parameter(secondary, doc, name, ORIGINAL[name])
            expected[name] = ORIGINAL[name]
            pending = None
            unconfirmed = False
    token, restored = await inspect_plate(primary, doc, ORIGINAL, "restored")
    return token, edited, restored


def write_png(path, png):
    if (
        len(png) < 24
        or png[:8] != b"\x89PNG\r\n\x1a\n"
        or png[12:16] != b"IHDR"
        or struct.unpack(">II", png[16:24]) != IMAGE_SIZE
    ):
        raise RuntimeError(
            f"{path.name}: expected a {IMAGE_SIZE[0]} × {IMAGE_SIZE[1]} PNG"
        )
    path.write_bytes(png)


async def capture_focus(session, doc, token, output_dir):
    reply = await session.call_tool(
        "fusion_visual_review",
        {
            "action": "capture",
            "document_id": doc,
            "params": dict(
                views=["iso"], focus=token, width=IMAGE_SIZE[0], height=IMAGE_SIZE[1]
            ),
        },
    )
    payload = reply.structuredContent or {}
    result = payload.get("result") or {}
    if (
        reply.isError
        or result.get("state") != "completed"
        or result.get("error") is not None
        or result.get("restore_errors") != []
        or result.get("views") != ["iso"]
    ):
        raise RuntimeError(f"Focused visual review failed: {payload}")
    images = [item for item in reply.content if item.type == "image"]
    if len(images) != 1 or images[0].mimeType != "image/png":
        raise RuntimeError("Focused visual review did not return one PNG image")
    write_png(output_dir / "plate-focused.png", base64.b64decode(images[0].data))


async def smoke(*, use_http=False, expected_bridge=BRIDGE_VERSION):
    plate = json.loads(
        (ROOT / "skills/fusion-design/examples/mounting-plate.json").read_text(
            encoding="utf8"
        )
    )
    run_id = uuid.uuid4().hex
    output_dir = ROOT / ".local" / f"v080-smoke-{run_id[:8]}"
    async with client() as primary, client(use_http) as secondary:
        bridge = require_bridge(await invoke(primary, "status", "get"), expected_bridge)
        require_bridge(await invoke(secondary, "status", "get"), expected_bridge)
        documents = await invoke(primary, "document", "list")
        if isinstance(documents, dict):
            documents = documents["documents"]
        existing = {row["document_id"].split(":", 2)[1] for row in documents}

        await expect_error(primary, "batch", "check", "Missing: steps")
        checked = await invoke(primary, "batch", "check", strict=True, **plate)
        if checked.get("valid") is not True:
            raise RuntimeError("Strict plate preflight failed")
        extra_solid = dict(plate["steps"][0], id="extra_solid")
        rejected = await invoke(
            primary,
            "batch",
            "check",
            strict=True,
            **dict(plate, steps=[*plate["steps"], extra_solid]),
        )
        if rejected.get("valid") is not False or not any(
            blocker["code"] == "review_multiple_solids"
            and blocker["step"] == "extra_solid"
            for blocker in rejected["architecture"]["blockers"]
        ):
            raise RuntimeError(
                "Strict plate preflight did not reject a second root solid"
            )

        task = await invoke(primary, "batch", "run", strict=True, **plate)
        if task.get("state") != "completed":
            raise RuntimeError(
                f"Plate build failed: {task.get('error', task.get('state'))}"
            )
        doc = task.get("document_id")
        active = (await invoke(primary, "status", "get"))["document_id"]
        if (
            not doc
            or not doc.startswith("bridge:")
            or doc.split(":", 2)[1] in existing
            or active != doc
        ):
            raise RuntimeError("Batch did not return a new active Bridge document")
        require_healthy(task["validation"], "batch")

        overview = await invoke(primary, "assembly_overview", "get", doc)
        if overview["document_id"] != doc or overview["root_body_count"] != 1:
            raise RuntimeError("Compact overview does not match the new plate")
        await expect_error(
            primary, "validate", "check", "Target changed", f"bridge:{run_id}"
        )
        before_id = (await invoke(primary, "snapshot", "take", doc))["snapshot_id"]
        before = await invoke(primary, "snapshot", "get", doc, snapshot_id=before_id)
        second_before = await invoke(
            secondary, "snapshot", "get", doc, snapshot_id=before_id
        )
        if before.get("document_id") != doc or stable(before) != stable(second_before):
            raise RuntimeError("Cross-session snapshot mismatch")

        _, original = await inspect_plate(primary, doc, ORIGINAL, "original")
        token, edited, restored = await exercise_parameters(primary, secondary, doc)

        output_dir.mkdir(parents=True)
        png = await invoke(
            primary,
            "capture",
            "get",
            doc,
            view="iso",
            width=IMAGE_SIZE[0],
            height=IMAGE_SIZE[1],
        )
        write_png(output_dir / "plate.png", png)
        await capture_focus(primary, doc, token, output_dir)
        exports = {}
        for fmt in ("step", "stl", "3mf", "f3d", "dxf"):
            path = output_dir / f"plate.{fmt}"
            params = {"sketch": "Sketch_Base"} if fmt == "dxf" else {}
            result = await invoke(primary, "export", fmt, doc, path=str(path), **params)
            if (
                not path.is_file()
                or not result.get("bytes")
                or path.stat().st_size != result["bytes"]
            ):
                raise RuntimeError(f"Missing or invalid {fmt} export")
            exports[fmt] = result["bytes"]

        return {
            "server_version": BRIDGE_VERSION,
            "bridge_version": bridge["bridge_version"],
            "fusion_version": bridge["version"],
            "document_id": doc,
            "healthy": True,
            "fully_constrained": True,
            "volume_mm3": restored["volume_mm3"],
            "geometry": {"original": original, "edited": edited, "restored": restored},
            "focused_capture": "plate-focused.png",
            "exports": exports,
            "output_dir": str(output_dir),
            "http_secondary": use_http,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--http",
        action="store_true",
        help="Use the local HTTP server for the second session",
    )
    parser.add_argument(
        "--output", type=Path, help="Write the JSON report to a new file"
    )
    parser.add_argument(
        "--bridge-version", choices=(BRIDGE_VERSION, "0.8.0"), default=BRIDGE_VERSION
    )
    args = parser.parse_args()
    if args.output is None:
        report = json.dumps(
            asyncio.run(smoke(use_http=args.http, expected_bridge=args.bridge_version)),
            indent=2,
        )
    else:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            output = args.output.open("x", encoding="utf8")
        except OSError as exc:
            parser.exit(2, f"Cannot create report file {args.output}: {exc}\n")
        try:
            with output:
                report = json.dumps(
                    asyncio.run(
                        smoke(use_http=args.http, expected_bridge=args.bridge_version)
                    ),
                    indent=2,
                )
                output.write(report + "\n")
        except BaseException:
            args.output.unlink(missing_ok=True)
            raise
    print(report, flush=True)


if __name__ == "__main__":
    main()
