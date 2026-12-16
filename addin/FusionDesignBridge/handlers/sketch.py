import adsk.fusion as f

from ..services.references import col, expr, ref, require, result, val


def sketch(ctx, a, p):
    if a == "list":
        return [ref(s) for s in ctx.comp.sketches]
    if a == "describe":
        s = ctx.resolve(p["sketch"])
        return dict(
            **ref(s),
            constrained=s.isFullyConstrained,
            curves=[ref(x) for x in s.sketchCurves],
            points=[ref(x) for x in s.sketchPoints],
            profiles=[
                {"index": i, "area_mm2": r.areaProperties().area * 100}
                for i, r in enumerate(s.profiles)
            ],
        )
    return result(ctx.comp.sketches.add(ctx.resolve(p.get("plane", "XY"))), p)


def geometry(ctx, a, p):
    s = ctx.resolve(p["sketch"])
    cr = s.sketchCurves

    def pt(k):
        return ctx.point(p[k]) if isinstance(p[k], list) else ctx.resolve(p[k])

    if a == "point":
        items = [s.sketchPoints.add(pt("point"))]
    elif a == "line":
        items = [cr.sketchLines.addByTwoPoints(pt("start"), pt("end"))]
    elif a == "rectangle":
        items = cr.sketchLines.addTwoPointRectangle(pt("start"), pt("end"))
    elif a == "circle":
        items = [cr.sketchCircles.addByCenterRadius(pt("center"), ctx.cm(p["radius"]))]
    elif a == "arc":
        items = [cr.sketchArcs.addByThreePoints(pt("start"), pt("through"), pt("end"))]
    elif a == "spline":
        items = [cr.sketchFittedSplines.add(col(ctx.point(x) for x in p["points"]))]
    elif a == "slot":
        items = s.addCenterToCenterSlot(pt("start"), pt("end"), val(p["width"]), True)
    elif a == "polygon":
        items = cr.sketchLines.addScribedPolygon(
            pt("center"), int(p["sides"]), 0, ctx.cm(p["radius"]), True
        )
    else:
        raise ValueError(a)
    out = []
    for x in items:
        if p.get("construction") and hasattr(x, "isConstruction"):
            x.isConstruction = True
        info = ref(x)
        for k in ("startSketchPoint", "endSketchPoint", "centerSketchPoint"):
            if hasattr(x, k):
                info[k] = ref(getattr(x, k))["token"]
        out.append(info)
    return {"entities": out, "constrained": s.isFullyConstrained}


def constraint(ctx, a, p):
    s = ctx.resolve(p["sketch"])
    xs = ctx.entities(p["entities"])
    if a == "fixed":
        for x in xs:
            x.isFixed = True
    else:
        fn = {
            "coincident": "Coincident",
            "horizontal": "Horizontal",
            "vertical": "Vertical",
            "parallel": "Parallel",
            "perpendicular": "Perpendicular",
            "tangent": "Tangent",
            "concentric": "Concentric",
            "equal": "Equal",
            "midpoint": "MidPoint",
            "symmetric": "Symmetry",
            "collinear": "Collinear",
            "smooth": "Smooth",
        }[a]
        require(getattr(s.geometricConstraints, "add" + fn)(*xs), "Constraint rejected")
    return {"constrained": s.isFullyConstrained}


def dimension(ctx, a, p):
    s = ctx.resolve(p["sketch"])
    xs = ctx.entities(p["entities"])
    text = ctx.point(p["text"])
    driving = p.get("driving", True)
    dims = s.sketchDimensions
    if a == "distance":
        o = getattr(
            f.DimensionOrientations,
            {"x": "Horizontal", "y": "Vertical", "aligned": "Aligned"}[
                p.get("orientation", "aligned")
            ]
            + "DimensionOrientation",
        )
        d = dims.addDistanceDimension(*xs, o, text, driving)
    else:
        d = getattr(
            dims,
            {
                "angle": "addAngularDimension",
                "diameter": "addDiameterDimension",
                "radius": "addRadialDimension",
            }[a],
        )(*xs, text, driving)
    if driving and "value" in p:
        d.parameter.expression = expr(p["value"], "deg" if a == "angle" else "mm")
    return {
        "parameter": d.parameter.name,
        "expression": d.parameter.expression,
        "constrained": s.isFullyConstrained,
    }


def construction(ctx, a, p):
    group = getattr(
        ctx.comp,
        {
            "plane": "constructionPlanes",
            "axis": "constructionAxes",
            "point": "constructionPoints",
        }[a],
    )
    i = group.createInput()
    if a == "plane":
        ok = i.setByOffset(ctx.resolve(p["plane"]), val(p["distance"]))
    elif a == "axis":
        ok = i.setByTwoPoints(ctx.resolve(p["start"]), ctx.resolve(p["end"]))
    else:
        ok = i.setByPoint(ctx.resolve(p["point"]))
    require(ok, "Construction definition rejected")
    return result(group.add(i), p)
