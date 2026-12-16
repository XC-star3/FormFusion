import adsk.fusion as f

from ..services.references import col, require, result, val


def op(p):
    return getattr(
        f.FeatureOperations,
        {"new": "NewBody", "cut": "Cut", "join": "Join", "intersect": "Intersect"}[
            p.get("operation_type", "new")
        ]
        + "FeatureOperation",
    )


def direction(p):
    return (
        f.ExtentDirections.NegativeExtentDirection
        if p.get("negative")
        else f.ExtentDirections.PositiveExtentDirection
    )


def profile(ctx, p):
    if "profile" in p:
        return ctx.resolve(p["profile"])
    s = ctx.resolve(p["sketch"])
    if "index" not in p:
        require(s.profiles.count == 1, "Select a profile index via sketch.describe")
    return s.profiles.item(int(p.get("index", 0)))


def feature(ctx, a, p):
    fs = ctx.comp.features
    g = getattr(fs, a + "Features")
    if a == "extrude":
        i = g.createInput(profile(ctx, p), op(p))
        require(
            i.setOneSideExtent(
                f.DistanceExtentDefinition.create(val(p["distance"])), direction(p)
            ),
            "Invalid extent",
        )
    elif a == "revolve":
        i = g.createInput(profile(ctx, p), ctx.resolve(p["axis"]), op(p))
        require(
            i.setAngleExtent(False, val(p.get("angle", 360), "deg")), "Angle rejected"
        )
    elif a == "loft":
        i = g.createInput(op(p))
        for section in p["sections"]:
            i.loftSections.add(profile(ctx, section))
    elif a == "sweep":
        i = g.createInput(profile(ctx, p), fs.createPath(ctx.resolve(p["path"])), op(p))
    elif a == "pipe":
        i = g.createInput(fs.createPath(ctx.resolve(p["path"])), op(p))
        i.sectionSize = val(p["diameter"])
    else:
        raise ValueError(a)
    if p.get("participants"):
        i.participantBodies = ctx.entities(p["participants"])
    return result(g.add(i), p)


def modify(ctx, a, p):
    if a == "delete":
        x = ctx.resolve(p["target"])
        require(
            isinstance(x, (f.Feature, f.Sketch)) and p.get("confirm_name") == x.name,
            "Confirm exact feature name",
        )
        require(x.deleteMe(), "Delete failed")
        return {"deleted": p["confirm_name"]}
    fs = ctx.comp.features
    g = getattr(fs, a + "Features")
    items = ctx.entities(p["entities"])
    if a == "fillet":
        i = g.createInput()
        i.edgeSetInputs.addConstantRadiusEdgeSet(col(items), val(p["radius"]), False)
    elif a == "chamfer":
        i = g.createInput2()
        i.chamferEdgeSets.addEqualDistanceChamferEdgeSet(
            col(items), val(p["distance"]), False
        )
    elif a == "shell":
        i = g.createInput(col(items), False)
        i.insideThickness = val(p["thickness"])
    elif a == "draft":
        i = g.createInput(items, ctx.resolve(p["plane"]), False)
        require(i.setSingleAngle(False, val(p["angle"], "deg")), "Draft angle rejected")
    elif a == "thicken":
        i = g.createInput(col(items), val(p["thickness"]), False, op(p))
    else:
        raise ValueError(a)
    return result(g.add(i), p)


def hole(ctx, a, p):
    g = ctx.comp.features.holeFeatures
    d = val(p["diameter"])
    if a == "counterbore":
        i = g.createCounterboreInput(d, val(p["outer"]), val(p["recess"]))
    elif a == "countersink":
        i = g.createCountersinkInput(d, val(p["outer"]), val(p["angle"], "deg"))
    else:
        i = g.createSimpleInput(d)
    require(
        i.setPositionBySketchPoints(col(ctx.entities(p["points"]))),
        "Hole points rejected",
    )
    if "depth" in p:
        require(i.setDistanceExtent(val(p["depth"])), "Invalid depth")
    else:
        require(i.setAllExtent(direction(p)), "Through extent rejected")
    if "participants" in p:
        i.participantBodies = ctx.entities(p["participants"])
    return result(g.add(i), p)


def thread(ctx, a, p):
    g = ctx.comp.features.threadFeatures
    info = f.ThreadInfo.create(
        False,
        p["internal"],
        p["standard"],
        p["designation"],
        p["class"],
        p.get("right_handed", True),
    )
    i = g.createInput(ctx.resolve(p["face"]), info)
    i.isModeled = p.get("modeled", False)
    return result(g.add(i), p)


def boolean(ctx, a, p):
    g = ctx.comp.features.combineFeatures
    i = g.createInput(ctx.resolve(p["target"]), col(ctx.entities(p["tools"])))
    i.operation = op({"operation_type": a})
    i.isKeepToolBodies = p.get("keep", True)
    return result(g.add(i), p)


def pattern(ctx, a, p):
    fs = ctx.comp.features
    xs = col(ctx.entities(p["entities"]))
    if a == "mirror":
        g = fs.mirrorFeatures
        i = g.createInput(xs, ctx.resolve(p["plane"]))
    elif a == "circular":
        g = fs.circularPatternFeatures
        i = g.createInput(xs, ctx.resolve(p["axis"]))
        i.quantity = val(p["count"], "")
        i.totalAngle = val(p.get("angle", 360), "deg")
    else:
        g = fs.rectangularPatternFeatures
        i = g.createInput(
            xs,
            ctx.resolve(p["axis"]),
            val(p["count"], ""),
            val(p["spacing"]),
            f.PatternDistanceType.SpacingPatternDistanceType,
        )
        if "second_axis" in p:
            i.setDirectionTwo(
                ctx.resolve(p["second_axis"]),
                val(p["second_count"], ""),
                val(p["second_spacing"]),
            )
    return result(g.add(i), p)


def transform(ctx, a, p):
    fs = ctx.comp.features
    x = ctx.resolve(p["body"])
    if a == "copy":
        return result(
            x.copyToComponent(
                ctx.occ(p["destination"]) if p.get("destination") else ctx.root
            ),
            p,
        )
    if a == "scale":
        g = fs.scaleFeatures
        i = g.createInput(
            col([x]), ctx.resolve(p.get("center", "origin")), val(p["factor"], "")
        )
    else:
        g = fs.moveFeatures
        i = g.createInput2(col([x]))
        if a == "rotate":
            ok = i.defineAsRotate(ctx.resolve(p["axis"]), val(p["angle"], "deg"))
        else:
            ok = i.defineAsTranslateXYZ(*(val(x) for x in p["offset"]), True)
        require(ok, "Move rejected")
    return result(g.add(i), p)


def split(ctx, a, p):
    g = getattr(
        ctx.comp.features, {"body": "splitBodyFeatures", "face": "splitFaceFeatures"}[a]
    )
    t = ctx.resolve(p["target"])
    return result(
        g.add(
            g.createInput(t if a == "body" else col([t]), ctx.resolve(p["tool"]), True)
        ),
        p,
    )
