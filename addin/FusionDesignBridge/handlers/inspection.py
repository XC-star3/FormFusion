import adsk.core as c
import adsk.fusion as f

from ..services.references import expr, ref, require, unique, val, xyz
from ..timing import measure as timed
from . import data
from .assembly import joint, occurrence_info


def doc_id(d):
    return "bridge:" + d.creationId + ":" + d.name


def document(app, a, p):
    if a == "list":
        return [
            {
                "name": x.name,
                "document_id": doc_id(x),
                "active": x == app.activeDocument,
                "modified": x.isModified,
            }
            for x in app.documents
        ]
    if a == "new":
        doc = app.documents.add(c.DocumentTypes.FusionDesignDocumentType)
        d = f.Design.cast(app.activeProduct)
        if hasattr(d, "designIntent"):
            d.designIntent = getattr(
                f.DesignIntentTypes,
                {"part": "Part", "assembly": "Assembly", "hybrid": "Hybrid"}[
                    p.get("intent", "part")
                ]
                + "DesignIntentType",
            )
        d.designType = f.DesignTypes.ParametricDesignType
        d.fusionUnitsManager.distanceDisplayUnits = (
            f.DistanceUnits.MillimeterDistanceUnits
        )
    elif a == "activate":
        doc = unique([x for x in app.documents if doc_id(x) == p["target"]])
        require(doc.activate(), "Activation failed")
    elif a == "open":
        return data.files(app, "open", p)
    elif a == "save":
        if app.activeDocument.isSaved and ("name" in p or "folder_id" in p):
            raise ValueError("Use fusion_save.save_as to change the destination")
        return data.save(app, "save" if app.activeDocument.isSaved else "save_as", p)
    return {"document_id": doc_id(doc), "name": doc.name}


def owner(param):
    """An originating sketch dimension belongs to its parent sketch."""
    try:
        creator = getattr(param, "createdBy", None)
        if not creator:
            return {}
        feature = getattr(creator, "parentSketch", None) or creator
        return {
            "owner": {
                "name": getattr(feature, "name", ""),
                "type": feature.objectType.split("::")[-1],
                "role": getattr(param, "role", ""),
                "component": getattr(
                    getattr(feature, "parentComponent", None), "name", ""
                ),
            }
        }
    except (RuntimeError, AttributeError):
        return {}


def parameters(ctx, a, p):
    if a in ("set", "create", "update"):
        param = ctx.d.allParameters.itemByName(p["name"])
        if a == "create":
            require(not param, "Parameter already exists")
        if a == "update":
            require(param, "Parameter does not exist")
        if param:
            param.expression = expr(p["value"], param.unit)
        else:
            unit = p.get("unit", "mm")
            param = ctx.d.userParameters.add(
                p["name"], val(p["value"], unit), unit, p.get("comment", "")
            )
        require(param, "Parameter rejected")
        with timed("recompute_ms"):
            require(ctx.d.computeAll(), "Recompute failed")
    if a == "list":
        items = ctx.d.allParameters if p.get("all") else ctx.d.userParameters
    else:
        items = [
            require(ctx.d.allParameters.itemByName(p["name"]), "Parameter not found")
        ]
    return [
        {
            **(owner(x) if p.get("all") else {}),
            "name": x.name,
            "expression": x.expression,
            "unit": x.unit,
            "internal_value": x.value,
            "dependents": [d.name for d in x.dependentParameters],
        }
        for x in items
    ]


def history(ctx, a, p):
    if a != "list":
        cmd = ctx.app.userInterface.commandDefinitions.itemById(
            {"undo": "UndoCommand", "redo": "RedoCommand"}[a]
        )
        require(cmd, "History command unavailable")
        cmd.execute()
        return {"submitted": a, "verify": "Re-read timeline after the command runs"}
    return [
        {
            "index": i,
            "name": x.name,
            "health": x.healthState,
            "message": x.errorOrWarningMessage,
        }
        for i, x in enumerate(ctx.d.timeline)
    ]


def describe(b):
    box = b.boundingBox
    return dict(
        **ref(b),
        volume_mm3=b.volume * 1000,
        area_mm2=b.area * 100,
        bounds_mm=[xyz(box.minPoint), xyz(box.maxPoint)],
        faces=b.faces.count,
        edges=b.edges.count,
    )


def inspect(ctx, a, p):
    if a == "bodies":
        return [describe(b) for b in ctx.comp.bRepBodies]
    if a == "selection":
        return [ref(s.entity) for s in ctx.app.userInterface.activeSelections]
    return {
        "document_id": doc_id(ctx.app.activeDocument),
        "design_intent": getattr(ctx.d, "designIntent", None),
        "bodies": inspect(ctx, "bodies", {}),
        "components": [occurrence_info(x) for x in ctx.root.allOccurrences],
        "sketches": [
            dict(**ref(s), constrained=s.isFullyConstrained) for s in ctx.comp.sketches
        ],
        "parameters": parameters(ctx, "list", {}),
        "timeline": history(ctx, "list", {}),
        "joints": joint(ctx, "list", {}),
    }


def validate(ctx, a, p):
    issues = [x for x in history(ctx, "list", {}) if x["health"] in (1, 2, 5)]
    under = [
        {"component": comp.name, "sketch": s.name}
        for comp in ctx.d.allComponents
        for s in comp.sketches
        if not s.isFullyConstrained
    ]
    return {
        "healthy": not issues,
        "issues": issues,
        "underconstrained": under,
        "fully_constrained": not under,
    }


def geometry(ctx, a, p):
    if a == "select":
        items = ctx.select(p)
    else:
        items = list(
            getattr(
                ctx.resolve(p["body"]),
                {"edges": "edges", "faces": "faces", "vertices": "vertices"}[a],
            )
        )
    out = []
    for x in items:
        g = x.geometry
        d = dict(**ref(x), geometry=g.objectType.split("::")[-1])
        if d["geometry"] == "Cylinder":
            d["axis"] = list(g.axis.asArray())
        if hasattr(g, "radius"):
            d["radius_mm"] = 10 * g.radius
        if hasattr(g, "origin"):
            d["origin_mm"] = xyz(g.origin)
        if hasattr(x, "area"):
            d.update(area_mm2=x.area * 100, point_mm=xyz(x.pointOnFace))
        elif hasattr(x, "length"):
            d.update(length_mm=x.length * 10, point_mm=xyz(x.pointOnEdge))
        else:
            d["point_mm"] = xyz(g)
        out.append(d)
    return out


def measure(ctx, a, p):
    xs = ctx.entities(p["entities"])
    if a == "distance":
        return {
            "distance_mm": ctx.app.measureManager.measureMinimumDistance(*xs).value * 10
        }
    if a == "angle":
        import math

        return {
            "angle_deg": math.degrees(ctx.app.measureManager.measureAngle(*xs).value)
        }
    return {
        a + {"area": "_mm2", "volume": "_mm3", "length": "_mm"}[a]: sum(
            getattr(x, a) for x in xs
        )
        * {"area": 100, "volume": 1000, "length": 10}[a]
    }


def properties(ctx, a, p):
    b = ctx.resolve(p["body"])
    props = b.physicalProperties
    return dict(
        **describe(b),
        mass_kg=props.mass,
        centroid_mm=xyz(props.centerOfMass),
        material=b.material.name,
    )


def analyze(ctx, a, p):
    return {
        "parameters": parameters(ctx, "list", {"all": True}),
        "validation": validate(ctx, a, p),
        "timeline": history(ctx, "list", {}),
    }
