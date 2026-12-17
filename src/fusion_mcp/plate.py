"""Compose verified Bridge primitives. Always hold the engine lease for this workflow."""

from .workflows import mm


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

    params = {x["name"]: x for x in await call("parameters", "list")}

    def length(v):
        if isinstance(v, str) and v in params:
            item = params[v]
            if item["unit"] not in ("mm", "cm", "m", "in", "ft"):
                raise ValueError("Expected length parameter")
            return item["internal_value"] * 10
        return mm(v)

    L, W, T = [length(p[k]) for k in ("length", "width", "thickness")]
    if min(L, W, T) <= 0:
        raise ValueError("Plate dimensions must be positive")
    if "hole_diameter" in p:
        margin, dia = length(p["hole_margin"]), length(p["hole_diameter"])
        if not 0 < dia < min(2 * margin, L - 2 * margin, W - 2 * margin):
            raise ValueError("Check hole spacing and margin")
    if "corner_radius" in p and not 0 < length(p["corner_radius"]) < min(L, W) / 2:
        raise ValueError("Invalid corner radius")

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
