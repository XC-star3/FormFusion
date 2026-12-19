"""Bounded native operations. Always run inside the document-checked dispatcher."""

import math

import adsk.core as c
import adsk.fusion as f

from ..services.references import col, expr, ref, require, val, xyz
from . import design, inspection, output, sketch


def assembly_place(ctx, a, p):
    if a == "clearance":
        first, second = ctx.occ(p["first"]), ctx.occ(p["second"])
        require(first != second, "Select distinct occurrences")
        require(
            not first.component.occurrences.count
            and not second.component.occurrences.count,
            "Select two leaf occurrences for minimum distance",
        )
        distance = ctx.app.measureManager.measureMinimumDistance(first, second)
        return {"distance_mm": distance.value * 10}
    if a == "get":
        rows = []
        for key in p["occurrences"]:
            o = ctx.occ(key)
            box = o.preciseBoundingBox
            item = dict(
                path=o.fullPathName,
                origin_mm=xyz(o.transform2.translation),
                transform=o.transform2.asArray(),
                bounds_mm=[xyz(box.minPoint), xyz(box.maxPoint)] if box else None,
            )
            if p.get("mass"):
                props = o.physicalProperties
                item.update(mass_kg=props.mass, center_mm=xyz(props.centerOfMass))
            rows.append(item)
        return rows
    file = design.library_file(ctx, p["file_id"])
    matrix = c.Matrix3D.create()
    for axis, angle in zip(
        ((1, 0, 0), (0, 1, 0), (0, 0, 1)), p.get("rotation_deg", [0, 0, 0]), strict=True
    ):
        if angle:
            rotation = c.Matrix3D.create()
            require(
                rotation.setToRotation(
                    math.radians(angle),
                    c.Vector3D.create(*axis),
                    c.Point3D.create(0, 0, 0),
                ),
                "Rotation failed",
            )
            require(matrix.transformBy(rotation), "Composition failed")
    matrix.translation = ctx.point(p["offset"]).asVector()
    o = require(
        ctx.root.occurrences.addByInsert(file, matrix, True), "Linked placement failed"
    )
    if "ground_to_parent" in p:
        o.isGroundToParent = p["ground_to_parent"]
    return design.reference(o)


def timeline_audit(ctx, a, p):
    timeline = ctx.d.timeline
    if a == "group":
        start, end = p["start"], p["end"]
        require(
            0 <= start < end < timeline.count, "Select consecutive timeline entries"
        )
        for i in range(start, end + 1):
            item = timeline.item(i)
            require(
                not item.isGroup
                and not item.parentGroup
                and item.healthState not in (1, 2, 5),
                "Check grouping and timeline health first",
            )
        group = require(timeline.timelineGroups.add(start, end), "Group rejected")
        group.name = p["name"]
        return {"name": group.name, "range": [start, end]}
    rows = inspection.history(ctx, "list", {})
    issues = [x for x in rows if x["health"] in (1, 2, 5)]
    groups = [x for x in rows if x.get("group")]
    return dict(
        count=timeline.count,
        groups=groups,
        issues=issues,
        first_issue=issues[0] if issues else None,
    )


def sketch_solver(ctx, a, p):
    s = ctx.resolve(p["sketch"])
    require(s.parentComponent == ctx.comp, "Select the owning component")
    if a == "constrain":
        entities = ctx.entities(p["entities"])
        require(
            all(x.parentSketch == s for x in entities),
            "Resolve all geometry in one sketch",
        )
        sketch.constraint(ctx, p["kind"], p)
    loose = []
    fixed = 0
    for group in (s.sketchCurves, s.sketchPoints):
        for x in group:
            fixed += int(x.isFixed)
            if not x.isFullyConstrained:
                item = ref(x)
                if (
                    hasattr(x, "startSketchPoint")
                    and hasattr(x, "endSketchPoint")
                    and item["type"] == "SketchLine"
                ):
                    u, v = x.startSketchPoint.geometry, x.endSketchPoint.geometry
                    if abs(u.x - v.x) < 1e-6:
                        item["candidate"] = "vertical"
                    elif abs(u.y - v.y) < 1e-6:
                        item["candidate"] = "horizontal"
                loose.append(item)
    return dict(
        name=s.name,
        constrained=s.isFullyConstrained,
        fixed_entities=fixed,
        loose_count=len(loose),
        loose=loose[:100],
        dimensions=s.sketchDimensions.count,
        constraints=s.geometricConstraints.count,
    )


def parameter_group(ctx, a, p):
    users = ctx.d.userParameters
    if a == "favorites":
        items = [
            require(users.itemByName(n), "Missing user parameter") for n in p["names"]
        ]
        for x in items:
            x.isFavorite = p["favorite"]
        return [{"name": x.name, "favorite": x.isFavorite} for x in items]
    # Create only. Never replace an existing parameter or hide a partially created prefix.
    values = p["values"]
    require(
        all(not ctx.d.allParameters.itemByName(n) for n in values),
        "Parameter already exists",
    )
    completed = []
    try:
        for name, v in values.items():
            unit = v.get("unit", "mm")
            param = require(
                users.add(name, val(v["value"], unit), unit, v.get("comment", "")),
                "Parameter creation failed",
            )
            completed.append(name)
            if v.get("favorite"):
                param.isFavorite = True
        require(ctx.d.computeAll(), "Parameter recompute failed")
    except Exception as exc:
        return {"state": "partial", "created": completed, "error": str(exc)[:500]}
    return {"state": "completed", "created": completed}


def repair(ctx, a, p):
    param = require(
        ctx.d.userParameters.itemByName(p["name"]), "Expected a user parameter"
    )
    original = param.expression
    require(
        original == p["expected_expression"], "Parameter changed. Refresh and review."
    )
    before = inspection.validate(ctx, "check", {})
    replacement = expr(p["value"], param.unit)
    require(
        ctx.d.unitsManager.isValidExpression(replacement, param.unit),
        "Invalid replacement expression",
    )
    try:
        param.expression = replacement
        require(ctx.d.computeAll(), "Recompute failed")
        after = inspection.validate(ctx, "check", {})
        require(
            after["healthy"] and after["fully_constrained"],
            "Check timeline and constraints",
        )
        return dict(
            state="completed", before=before, after=after, expression=param.expression
        )
    except Exception as error:
        report = dict(
            state="partial", restored=False, error=str(error)[:500], before=before
        )
        try:
            param.expression = original
            computed = ctx.d.computeAll()
            report["after"] = inspection.validate(ctx, "check", {})
            report["restored"] = bool(
                computed and param.expression == original and report["after"] == before
            )
        except Exception as exc:
            report.update(state="unknown", restore_error=str(exc)[:500])
        return report


def visual_review(ctx, a, p):
    viewport = ctx.app.activeViewport
    saved = viewport.camera
    saved.isSmoothTransition = False
    section = None
    changed = []
    frames = []
    errors = []
    failure = None
    try:
        for key in p.get("hide", []):
            o = ctx.occ(key)
            changed.append((o, "isLightBulbOn", o.isLightBulbOn))
            o.isLightBulbOn = False
        for key in p.get("fade", []):
            b = ctx.resolve(key)
            require(f.BRepBody.cast(b), "Only local BRep bodies can be faded")
            changed.append((b, "opacity", b.opacity))
            b.opacity = 0.25
        if "plane" in p:
            group = ctx.d.analyses.sectionAnalyses
            spec = group.createInput(
                ctx.resolve(p["plane"]), p.get("offset_mm", 0) / 10
            )
            section = require(group.add(spec), "Unable to section this design")
            section.isLightBulbOn = True
            require(section.isVisible, "Section hidden. Check analysis visibility.")
        for name in p["views"]:
            output.view(ctx, name, {})
            if "focus" in p:
                output.view(ctx, "focus", {"target": p["focus"]})
            frame = output.capture(
                ctx,
                "get",
                {"width": p.get("width", 900), "height": p.get("height", 680)},
            )
            frames.append(dict(view=name, **frame))
    except Exception as exc:
        failure = str(exc)[:500]
    finally:
        if section:
            try:
                require(section.deleteMe(), "Temporary section remains")
            except Exception as exc:
                errors.append(str(exc))
        for obj, key, value in reversed(changed):
            try:
                setattr(obj, key, value)
                require(getattr(obj, key) == value, "View property not restored")
            except Exception as exc:
                errors.append(str(exc))
        try:
            viewport.camera = saved
            viewport.refresh()
        except Exception as exc:
            errors.append(str(exc))
    return dict(
        state="partial" if failure or errors else "completed",
        error=failure,
        restore_errors=errors,
        views=[x["view"] for x in frames],
        _images=[x["png"] for x in frames],
    )


def round_stock(ctx, a, p):
    """One origin-based shaft, tube or flange with optional patterned bolt holes."""
    comp = ctx.comp
    require(not comp.bRepBodies.count, "Use an empty part or component")
    od, length = ctx.cm(p["diameter"]), ctx.cm(p["length"])
    bore = ctx.cm(p.get("bore", 0))
    require(0 <= bore < od and length > 0, "Check stock dimensions")
    if "pcd" in p:
        pitch, hole, n = ctx.cm(p["pcd"]), ctx.cm(p["hole_diameter"]), p["count"]
        require(
            2 <= n <= 100
            and hole > 0
            and bore + hole < pitch < od - hole
            and pitch * math.sin(math.pi / n) > hole,
            "Bolt circle breaks the wall or overlaps",
        )
    name = p["name"]
    s = comp.sketches.add(comp.xYConstructionPlane)
    s.name = name + " · Section"
    for i, (key, d) in enumerate((("diameter", od), ("bore", bore))):
        if d:
            circle = s.sketchCurves.sketchCircles.addByCenterRadius(
                s.originPoint, d / 2
            )
            dim = s.sketchDimensions.addDiameterDimension(
                circle, c.Point3D.create(od, od * (0.5 - i), 0)
            )
            dim.parameter.expression = expr(p[key])
    profile = next(q for q in s.profiles if q.profileLoops.count == (2 if bore else 1))
    ex = comp.features.extrudeFeatures
    seed = ex.createInput(profile, f.FeatureOperations.NewBodyFeatureOperation)
    require(
        seed.setOneSideExtent(
            f.DistanceExtentDefinition.create(val(p["length"])),
            f.ExtentDirections.PositiveExtentDirection,
        ),
        "Invalid stock length",
    )
    base = ex.add(seed)
    base.name = name + " · Extrude"
    body = base.bodies.item(0)
    body.name = name
    s.isVisible = False
    if "pcd" in p:
        planes = comp.constructionPlanes
        plane = planes.createInput()
        require(
            plane.setByOffset(comp.xYConstructionPlane, val(p["length"])),
            "Invalid bolt datum",
        )
        datum = planes.add(plane)
        datum.name = name + " · End"
        datum.isLightBulbOn = False
        hs = comp.sketches.add(datum)
        hs.name = name + " · Bolt radius"
        line = hs.sketchCurves.sketchLines.addByTwoPoints(
            hs.originPoint, c.Point3D.create(pitch / 2, pitch / 20, 0)
        )
        line.isConstruction = True
        hs.geometricConstraints.addHorizontal(line)
        dim = hs.sketchDimensions.addDistanceDimension(
            hs.originPoint,
            line.endSketchPoint,
            f.DimensionOrientations.HorizontalDimensionOrientation,
            c.Point3D.create(pitch / 4, pitch / 3, 0),
        )
        dim.parameter.expression = "(" + expr(p["pcd"]) + ") / 2"
        holes = comp.features.holeFeatures
        spec = holes.createSimpleInput(val(p["hole_diameter"]))
        require(
            spec.setPositionBySketchPoints(col([line.endSketchPoint])),
            "Hole position rejected",
        )
        require(
            spec.setAllExtent(f.ExtentDirections.PositiveExtentDirection),
            "Hole extent rejected",
        )
        cut = holes.add(spec)
        cut.name = name + " · Hole"
        hs.isVisible = False
        group = comp.features.circularPatternFeatures
        pattern = group.createInput(col([cut]), comp.zConstructionAxis)
        pattern.quantity = val(n, "")
        pattern.totalAngle = val(360, "deg")
        group.add(pattern).name = name + " · Bolt circle"
    require(ctx.d.computeAll(), "Stock rebuild failed")
    return dict(
        body=inspection.describe(body), validation=inspection.validate(ctx, "check", {})
    )
