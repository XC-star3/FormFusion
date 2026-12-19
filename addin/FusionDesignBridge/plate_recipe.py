"""Bounded plate recipe shared by the MCP fallback and the Fusion Bridge."""


def plate_steps(p, plan):
    def call(tool, action, **args):
        if "component" in p:
            args["component"] = p["component"]
        return tool, action, args

    L, W, T = plan["size_mm"]
    if plan["hole_centers_mm"]:
        margin = plan["hole_centers_mm"][0][0]

    def sketch(name, plane):
        created = yield call("sketch", "create", plane=plane, name=name)
        token = created["token"]
        origin = (yield call("sketch", "describe", sketch=token))["points"][0]["token"]
        return token, origin

    def dim(sketch, origin, pt, axis, value, text):
        return call(
            "dimensions",
            "distance",
            sketch=sketch,
            entities=[origin, pt],
            orientation=axis,
            value=value,
            text=text,
        )

    base, o = yield from sketch("Sketch_Base", "XY")
    ls = (yield call("sketch_geometry", "rectangle", sketch=base, start=o, end=[L, W]))[
        "entities"
    ]
    for j, line in enumerate(ls):
        try:
            yield call(
                "constraints",
                "horizontal" if j % 2 == 0 else "vertical",
                sketch=base,
                entities=[line["token"]],
            )
        except ValueError as exc:
            if "OVER_CONSTRAINT" not in str(exc):
                raise
    yield [
        dim(base, o, ls[1]["endSketchPoint"], axis, p[k], [L + 2, W + 2])
        for axis, k in (("x", "length"), ("y", "width"))
    ]
    ext = yield call(
        "feature", "extrude", sketch=base, distance=p["thickness"], name="Extrude_Base"
    )
    body = ext["bodies"][0]["token"]
    if "hole_diameter" in p:
        plane = yield call("construction", "plane", plane="XY", distance=p["thickness"])
        hs, o = yield from sketch("Sketch_HolePositions", plane["token"])
        coords = []

        def expr(v):
            return f"{v} mm" if isinstance(v, (int, float)) else v

        for rx, ry in ((0, 0), (1, 0), (1, 1), (0, 1)):
            x, y = L - margin if rx else margin, W - margin if ry else margin
            coords.append((x, y, rx, ry))
        points = yield [
            call(
                "sketch_geometry",
                "point",
                sketch=hs,
                point=[x + idx * 0.21, y + idx * 0.37],
            )
            for idx, (x, y, _, _) in enumerate(coords, 1)
        ]
        pts = [point["entities"][0]["token"] for point in points]
        dimensions = []
        for pt, (x, y, rx, ry) in zip(pts, coords, strict=True):
            for axis, k, far in (("x", "length", rx), ("y", "width", ry)):
                value = expr(p["hole_margin"])
                if far:
                    value = f"({expr(p[k])}) - ({value})"
                dimensions.append(dim(hs, o, pt, axis, value, [x + 2, y + 2]))
        yield dimensions
        # Fusion HoleFeature's positive direction cuts into the part from this datum.
        yield call(
            "hole",
            "through",
            points=pts,
            diameter=p["hole_diameter"],
            participants=[body],
            name="Hole_Mounting",
        )
    if "corner_radius" in p:
        edges = yield call("geometry", "edges", body=body)
        selection = [
            e["token"]
            for e in edges
            if e["geometry"] == "Line3D"
            and abs(e["length_mm"] - T) < 1e-5
            and abs(e["point_mm"][2] - T / 2) < 1e-5
        ]
        if len(selection) != 4:
            raise ValueError("Expected four straight outer vertical edges")
        yield call(
            "modify",
            "fillet",
            entities=selection,
            radius=p["corner_radius"],
            name="Fillet_Corners",
        )
    return (yield call("properties", "get", body=body))
