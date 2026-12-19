"""Document-scoped observations and token-independent incremental responses."""

import json
from collections import Counter

from .backends import Unavailable
from .catalog import SECTIONS
from .workflows import diff


def scoped(data, sections):
    if not sections:
        return data
    return {k: data[k] for k in ("document_id", *sections) if k in data}


def stable(value):
    if isinstance(value, list):
        return [stable(v) for v in value]
    if isinstance(value, dict):
        return {k: stable(v) for k, v in value.items() if k != "token"}
    return value


def indexed(rows, section):
    field = {"timeline": "index", "components": "path"}.get(section, "name")
    counts = Counter(x.get(field) for x in rows)
    return {
        (field, x[field])
        if x.get(field) is not None and counts[x[field]] == 1
        else ("position", i): stable(x)
        for i, x in enumerate(rows)
    }


def residual(rows, others):
    """Multiset subtraction preserves coincident faces and ignores enumeration order."""

    def key(x):
        return json.dumps(x, sort_keys=True)

    available = Counter(key(x) for x in others)
    out = []
    for item in rows:
        k = key(item)
        if available[k]:
            available[k] -= 1
        else:
            out.append(item)
    return out


def recipe_links(steps):
    """Retain only declared links. These are hints, never live ownership evidence."""
    links = {}

    def bind(value, name):
        if isinstance(value, str) and value.isidentifier() and name:
            bucket = links.setdefault(value, [])
            if name not in bucket:
                bucket.append(name)

    for _, tool, _, p in steps:
        if tool == "plate":
            for field, feature in (
                ("length", "Sketch_Base"),
                ("width", "Sketch_Base"),
                ("thickness", "Extrude_Base"),
                ("hole_diameter", "Hole_Mounting"),
                ("hole_margin", "Sketch_HolePositions"),
                ("corner_radius", "Fillet_Corners"),
            ):
                bind(p.get(field), feature)
        elif tool in {"feature", "modify", "hole", "pattern", "construction"}:
            for field in (
                "distance",
                "angle",
                "thickness",
                "diameter",
                "radius",
                "count",
                "spacing",
            ):
                bind(p.get(field), p.get("name"))
    return links


def delta(before, after, sections=None):
    if before["document_id"] != after["document_id"]:
        raise ValueError("Cannot compare unrelated documents")
    changes = {}
    missing = []
    owners = []
    affected = set()
    for section in (*SECTIONS, "model_parameters", "measurements", "validation"):
        if section not in before or section not in after:
            if section in before or section in after or section in (sections or []):
                missing.append(section)
            continue
        old, new = before[section], after[section]
        if not isinstance(old, list):
            if old != new:
                changes[section] = {"before": old, "after": new}
            continue
        left = indexed(old, section)
        right = indexed(new, section)
        edits = []
        for key in dict.fromkeys([*left, *right]):
            a, b = left.get(key), right.get(key)
            if a == b:
                continue
            if section == "measurements" and a and b:
                old_faces, new_faces = a["cylinders"], b["cylinders"]
                a = dict(a, cylinders=residual(old_faces, new_faces))
                b = dict(b, cylinders=residual(new_faces, old_faces))
                if a == b:
                    continue
            changed = {
                k
                for k in set(a or {}) | set(b or {})
                if k not in (a or {}) or k not in (b or {}) or a[k] != b[k]
            }
            row = {
                "key": {key[0]: key[1]},
                "change": "added"
                if a is None
                else "removed"
                if b is None
                else "modified",
            }
            for label, item in (("before", a), ("after", b)):
                if item is not None:
                    row[label] = {
                        k: v
                        for k, v in item.items()
                        if k in changed or k in ("name", "unit", "path")
                    }
                    if section == "parameters":
                        affected.update(item.get("dependents", []))
                    if section == "model_parameters":
                        affected.add(item["name"])
                        if item.get("owner") and item["owner"] not in owners:
                            owners.append(item["owner"])
            edits.append(row)
        if edits:
            changes[section] = edits
    names = Counter(x["name"] for x in after.get("timeline", []))
    hints = {
        feature
        for row in changes.get("parameters", [])
        for feature in before.get("recipe_links", {}).get(row["key"].get("name"), [])
        if names[feature] == 1
    }
    return {
        "document_id": before["document_id"],
        "workflow_feature_hints": sorted(hints),
        "changed_sections": list(changes),
        "changes": {
            k: v for k, v in changes.items() if sections is None or k in sections
        },
        "affected_parameters": sorted(affected),
        "affected_features": owners,
        "uncompared": missing,
        "health": after.get("validation"),
        "owner_mapping": "unavailable"
        if not any(x.get("owner") for x in after.get("model_parameters", []))
        else "partial"
        if any(not x.get("owner") for x in after.get("model_parameters", []))
        else "available",
    }


async def observe(bridge, doc, measure=False):
    summary = await bridge.call(
        "inspect",
        "summary",
        {
            "snapshot": True,
            "sections": [
                "parameters",
                "bodies",
                "components",
                "sketches",
                "joints",
                "design_intent",
            ],
        },
        doc,
    )
    if doc and summary["document_id"] != doc:
        raise ValueError("Snapshot target changed")
    doc = summary["document_id"]
    if not {"model_parameters", "validation", "timeline"} <= summary.keys():
        # Older add-ins ignore the snapshot flag and only return the sections.
        details = await bridge.call("analyze", "summary", {}, doc)
        names = {x["name"] for x in summary["parameters"]}
        summary["model_parameters"] = [
            x for x in details["parameters"] if x["name"] not in names
        ]
        summary["validation"] = details["validation"]
        if "timeline" in details:
            summary["timeline"] = details["timeline"]
    if measure:
        measured = []
        for body in summary["bodies"]:
            faces = await bridge.call("geometry", "faces", {"body": body["token"]}, doc)
            cylinders = [
                dict(
                    origin_mm=f["origin_mm"],
                    diameter_mm=round(2 * f["radius_mm"], 8),
                    **({"axis": f["axis"]} if "axis" in f else {}),
                )
                for f in faces
                if f["geometry"] == "Cylinder"
            ]
            cylinders.sort(key=lambda x: (x["origin_mm"], x["diameter_mm"]))
            measured.append({"name": body["name"], "cylinders": cylinders})
        summary["measurements"] = measured
    return summary


async def feedback(engine, request, action, params, load, save, uid):
    doc = request.document_id
    bridge = engine.bridge

    def checked(key):
        data = load("snapshots", key)
        if doc and doc != data["document_id"]:
            raise ValueError("Snapshot belongs to another document")
        return data

    async def current(target, measure):
        if engine.cfg.backend == "native":
            raise Unavailable("Detailed snapshot needs Bridge")
        return await observe(bridge, target, measure)

    async def capture(target, options):
        if not doc or target != doc:
            raise ValueError("Live visual comparison requires matching document_id")
        return (await bridge.call("capture", "get", options, target))["png"]

    if action == "get":
        return scoped(checked(params["snapshot_id"]), params.get("sections"))
    if action == "take":
        key = uid()
        if "view" in params and not doc:
            raise ValueError("Pass document_id to change the view")
        data = await current(doc, params.get("measure", False))
        for task in engine.task("list", {}):
            if (
                task.get("document_id") == data["document_id"]
                and task.get("state") == "completed"
                and task.get("recipe_links")
            ):
                data["recipe_links"] = task["recipe_links"]
                break
        result = {"snapshot_id": key, "document_id": data["document_id"]}
        if "view" in params:
            view = {
                k: params.get(k, v)
                for k, v in (("view", "iso"), ("width", 960), ("height", 720))
            }
            png = await capture(data["document_id"], view)
            save("views", key, png)
            result["view"] = data["view"] = view
        save("snapshots", key, data)
        return result
    before = checked(params["before"])
    after = (
        checked(params["after"])
        if "after" in params
        else await current(before["document_id"], "measurements" in before)
    )
    if action == "diff":
        return diff(before, after)
    result = delta(before, after, params.get("sections"))
    if params.get("images"):
        view = before.get("view")
        if not view or ("after" in params and view != after.get("view")):
            raise ValueError("Take snapshots with matching view, width and height")
        first = load("views", params["before"])
        second = (
            load("views", params["after"])
            if "after" in params
            else await capture(after["document_id"], view)
        )
        result.update(
            view=view, image_order=["before", "after"], _images=[first, second]
        )
    return result
