"""Compose verified Bridge primitives. Always hold the engine lease for this workflow."""

import math

from .dfm import parameters_mm
from .workflows import mm


def plan_plate(p, bindings):
    def length(k):
        v = p[k]
        if isinstance(v, str) and v in bindings:
            return bindings[v]
        return mm(v)

    L, W, T = [length(k) for k in ("length", "width", "thickness")]
    if min(L, W, T) <= 0:
        raise ValueError("Plate dimensions must be positive")
    R = length("corner_radius") if "corner_radius" in p else 0
    if "corner_radius" in p and not 0 < R < min(L, W) / 2:
        raise ValueError("Invalid corner radius")
    hole = margin = 0
    centers = []
    web = None
    if "hole_diameter" in p:
        margin, hole = length("hole_margin"), length("hole_diameter")
        # Signed distance to a rounded rectangle at a symmetric hole center.
        clearance = margin if margin >= R else R - math.sqrt(2) * (R - margin)
        web = clearance - hole / 2
        if hole <= 0 or web <= 1e-7 or hole >= min(L, W) - 2 * margin:
            raise ValueError(
                "Hole breaks through the rounded edge or overlaps another hole"
            )
        centers = [[x, y] for x in (margin, L - margin) for y in (margin, W - margin)]
    return {
        "size_mm": [L, W, T],
        "radius_mm": R,
        "hole_diameter_mm": hole,
        "hole_centers_mm": centers,
        "edge_web_mm": web,
        "volume_mm3": (L * W - (4 - math.pi) * R**2 - math.pi * hole**2) * T,
    }


def preflight(steps, bindings):
    expected = {}
    bindings = dict(bindings)
    for key, t, a, p in steps:
        if (
            t == "parameters"
            and not key.startswith("$")
            and a in ("create", "set", "update")
        ):
            bindings.pop(p["name"], None)
        if t != "plate":
            continue
        fields = (
            "length",
            "width",
            "thickness",
            "corner_radius",
            "hole_margin",
            "hole_diameter",
        )
        if any(
            isinstance(p.get(k), str)
            and (p[k].isidentifier() or p[k].startswith("@"))
            and p[k] not in bindings
            for k in fields
        ):
            expected[key] = {
                "deferred": "Resolve expressions or existing parameters in Fusion"
            }
        else:
            expected[key] = plan_plate(p, bindings)
    return expected


def verify_plate(plan, body, faces):
    lo, hi = body["bounds_mm"]
    size = [b - a for a, b in zip(lo, hi, strict=True)]

    def close(a, b):
        return math.isclose(a, b, abs_tol=1e-5, rel_tol=1e-6)

    centers = plan["hole_centers_mm"]
    holes = []
    lengths = []
    corners = []
    L, W, T = plan["size_mm"]
    R = plan["radius_mm"]
    expected_corners = [[x, y] for x in (R, L - R) for y in (R, W - R)] if R else []
    for face in faces:
        if face["geometry"] != "Cylinder":
            continue
        if "axis" in face and not close(abs(face["axis"][2]), 1):
            continue
        x, y = face["origin_mm"][:2]
        if close(face["radius_mm"], R) and any(
            close(x, u) and close(y, v) for u, v in expected_corners
        ):
            corners.append([x, y])
        if close(face["radius_mm"] * 2, plan["hole_diameter_mm"]) and any(
            close(x, u) and close(y, v) for u, v in centers
        ):
            holes.append([x, y])
            lengths.append(face["area_mm2"] / (2 * math.pi * face["radius_mm"]))

    def matches(measured, expected):
        return len(measured) == len(expected) and all(
            close(x, y)
            for p, q in zip(sorted(measured), expected, strict=True)
            for x, y in zip(p, q, strict=True)
        )

    holes.sort()
    checks = {
        "size": all(close(x, y) for x, y in zip(size, plan["size_mm"], strict=True)),
        "origin": all(close(x, 0) for x in lo),
        "volume": close(body["volume_mm3"], plan["volume_mm3"]),
        "holes": matches(holes, centers) and all(close(h, T) for h in lengths),
        "corners": matches(corners, expected_corners),
    }
    return {
        "matches": all(checks.values()),
        "checks": checks,
        "expected": plan,
        "measured": {
            "size_mm": size,
            "hole_centers_mm": holes,
            "hole_wall_heights_mm": sorted(lengths),
            "corner_centers_mm": sorted(corners),
            "volume_mm3": body["volume_mm3"],
        },
    }


async def build_plate(runner, p, prefix="plate"):
    seq = 0

    def row(tool, action, **args):
        nonlocal seq
        seq += 1
        if "component" in p:
            args["component"] = p["component"]
        return (f"{prefix}.{seq}.{tool}.{action}", tool, action, args)

    async def call(tool, action, **args):
        return (await runner.run([row(tool, action, **args)]))[0]

    plan = plan_plate(p, parameters_mm(await call("parameters", "list")))
    L, W, T = plan["size_mm"]
    if plan["hole_centers_mm"]:
        margin = plan["hole_centers_mm"][0][0]

    async def sketch(name, plane):
        created = await call("sketch", "create", plane=plane, name=name)
        token = created["token"]
        origin = (await call("sketch", "describe", sketch=token))["points"][0]["token"]
        return token, origin

    def dim(sketch, origin, pt, axis, value, text):
        return row(
            "dimensions",
            "distance",
            sketch=sketch,
            entities=[origin, pt],
            orientation=axis,
            value=value,
            text=text,
        )

    base, o = await sketch("Sketch_Base", "XY")
    ls = (await call("sketch_geometry", "rectangle", sketch=base, start=o, end=[L, W]))[
        "entities"
    ]
    for j, line in enumerate(ls):
        try:
            await call(
                "constraints",
                "horizontal" if j % 2 == 0 else "vertical",
                sketch=base,
                entities=[line["token"]],
            )
        except ValueError as exc:
            if "OVER_CONSTRAINT" not in str(exc):
                raise
    await runner.run(
        [
            dim(base, o, ls[1]["endSketchPoint"], axis, p[k], [L + 2, W + 2])
            for axis, k in (("x", "length"), ("y", "width"))
        ]
    )
    ext = await call(
        "feature", "extrude", sketch=base, distance=p["thickness"], name="Extrude_Base"
    )
    body = ext["bodies"][0]["token"]
    if "hole_diameter" in p:
        plane = await call("construction", "plane", plane="XY", distance=p["thickness"])
        hs, o = await sketch("Sketch_HolePositions", plane["token"])
        coords = []

        def expr(v):
            return f"{v} mm" if isinstance(v, (int, float)) else v

        for rx, ry in ((0, 0), (1, 0), (1, 1), (0, 1)):
            x, y = L - margin if rx else margin, W - margin if ry else margin
            coords.append((x, y, rx, ry))
        points = await runner.run(
            [
                row(
                    "sketch_geometry",
                    "point",
                    sketch=hs,
                    point=[x + idx * 0.21, y + idx * 0.37],
                )
                for idx, (x, y, _, _) in enumerate(coords, 1)
            ]
        )
        pts = [point["entities"][0]["token"] for point in points]
        dimensions = []
        for pt, (x, y, rx, ry) in zip(pts, coords, strict=True):
            for axis, k, far in (("x", "length", rx), ("y", "width", ry)):
                value = expr(p["hole_margin"])
                if far:
                    value = f"({expr(p[k])}) - ({value})"
                dimensions.append(dim(hs, o, pt, axis, value, [x + 2, y + 2]))
        await runner.run(dimensions)
        # Fusion HoleFeature's positive direction cuts into the part from this datum.
        await call(
            "hole",
            "through",
            points=pts,
            diameter=p["hole_diameter"],
            participants=[body],
            name="Hole_Mounting",
        )
    if "corner_radius" in p:
        edges = await call("geometry", "edges", body=body)
        selection = [
            e["token"]
            for e in edges
            if e["geometry"] == "Line3D"
            and abs(e["length_mm"] - T) < 1e-5
            and abs(e["point_mm"][2] - T / 2) < 1e-5
        ]
        if len(selection) != 4:
            raise ValueError("Expected four straight outer vertical edges")
        await call(
            "modify",
            "fillet",
            entities=selection,
            radius=p["corner_radius"],
            name="Fillet_Corners",
        )
    return await call("properties", "get", body=body)
