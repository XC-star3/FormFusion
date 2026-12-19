import math

import adsk.core as c
import adsk.fusion as f

from ..services.references import col, ref, require, result, xyz


def occurrence_info(o, *, versions=True):
    external = o.isReferencedComponent
    stale = None
    if external and versions:
        try:
            stale = o.documentReference.isOutOfDate
        except (RuntimeError, AttributeError):
            pass  # Unresolved references must not break a whole-design inspection.
    return {
        "path": o.fullPathName,
        "component": o.component.name,
        "token": o.entityToken,
        "grounded": o.isGrounded,
        "ground_to_parent": getattr(o, "isGroundToParent", None),
        "external": external,
        "version_requested": bool(external and versions),
        "out_of_date": stale,
        "part_number": o.component.partNumber,
        "body_count": o.component.bRepBodies.count,
        "translation_mm": xyz(o.transform2.translation),
    }


def component(ctx, a, p):
    if a == "list":
        return [
            occurrence_info(x, versions=p.get("versions", False))
            for x in ctx.root.allOccurrences
        ]
    if a == "rename":
        o = ctx.occ(p["occurrence"])
        o.component.name = p["name"]
    else:
        m = c.Matrix3D.create()
        m.translation = ctx.point(p.get("offset", [0, 0, 0])).asVector()
        if a == "create":
            o = ctx.comp.occurrences.addNewComponent(m)
            o.component.name = p["name"]
        else:
            o = ctx.comp.occurrences.addExistingComponent(
                ctx.occ(p["source"]).component, m
            )
        if p.get("component"):
            o = require(
                o.createForAssemblyContext(ctx.occ(p["component"])),
                "Inspect the newly created child occurrence in its parent context",
            )
    return occurrence_info(o)


def occurrence(ctx, a, p):
    o = ctx.occ(p["occurrence"])
    if a == "ground":
        o.isGrounded = p["grounded"]
    if a == "ground_to_parent":
        require(hasattr(o, "isGroundToParent"), "Ground to Parent unavailable")
        o.isGroundToParent = p["grounded"]
    if a == "position":
        m = o.transform2
        m.translation = ctx.point(p["offset"]).asVector()
        o.transform2 = m
        if ctx.d.snapshots.hasPendingSnapshot:
            ctx.d.snapshots.add()
    return occurrence_info(o)


def joint(ctx, a, p):
    if a == "list":
        return [
            dict(**ref(j), joint_type=j.jointMotion.jointType)
            for g in (ctx.root.joints, ctx.root.asBuiltJoints)
            for j in g
        ]
    kind = p["kind"]
    if a == "create":
        first = ctx.occ(p["first"])
        geometry = None
        if kind != "rigid":
            pt = p.get("point", "origin")
            geometry = f.JointGeometry.createByPoint(
                first.component.originConstructionPoint.createForAssemblyContext(first)
                if pt == "first_origin"
                else ctx.resolve(pt)
            )
        group = ctx.root.asBuiltJoints
        j = group.createInput(first, ctx.occ(p["second"]), geometry)
    else:
        j = ctx.resolve(p["joint"])

    def axis(k, default):
        return getattr(
            f.JointDirections,
            {"X": "X", "Y": "Y", "Z": "Z"}[p.get(k, default)] + "AxisJointDirection",
        )

    args = [] if kind == "rigid" else [axis("axis", "Z")]
    if kind in ("pin_slot", "ball"):
        args.append(axis("secondary", "X"))
    fn = {
        "rigid": "Rigid",
        "revolute": "Revolute",
        "cylindrical": "Cylindrical",
        "slider": "Slider",
        "planar": "Planar",
        "pin_slot": "PinSlot",
        "ball": "Ball",
    }[kind]
    require(getattr(j, "setAs" + fn + "JointMotion")(*args), "Joint rejected")
    return result(group.add(j) if a == "create" else j, p)


def motion(ctx, a, p):
    m = ctx.resolve(p["joint"]).jointMotion
    angular = p.get("channel", "rotation") == "rotation"
    key = "rotation" if angular else "slide"
    scale = math.pi / 180 if angular else 0.1
    limits = getattr(m, key + "Limits")
    if a == "limits":
        require(p["min"] < p["max"], "Invalid limits")
        limits.minimumValue = p["min"] * scale
        limits.maximumValue = p["max"] * scale
        limits.isMinimumValueEnabled = limits.isMaximumValueEnabled = True
    if a == "set":
        setattr(m, key + "Value", p["value"] * scale)
    return {
        "value": getattr(m, key + "Value") / scale,
        "unit": "deg" if angular else "mm",
        "min": limits.minimumValue / scale if limits.isMinimumValueEnabled else None,
        "max": limits.maximumValue / scale if limits.isMaximumValueEnabled else None,
    }


def interference(ctx, a, p):
    items = [ctx.occ(x) for x in p["occurrences"]]
    require(len(items) > 1, "Need two or more occurrences")
    i = ctx.d.createInterferenceInput(col(items))
    i.areCoincidentFacesIncluded = p.get("coincident", False)

    def describe(x):
        context = getattr(x, "assemblyContext", None)
        return dict(ref(x), path=context.fullPathName if context else None)

    return [
        {
            "first": describe(x.entityOne),
            "second": describe(x.entityTwo),
            "volume_mm3": x.interferenceBody.volume * 1000
            if x.interferenceBody
            else None,
        }
        for x in ctx.d.analyzeInterference(i)
    ]
