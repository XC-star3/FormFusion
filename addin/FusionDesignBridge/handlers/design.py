"""Associative references and assembly operations on Fusion's event thread."""

from collections import defaultdict
from time import perf_counter

import adsk.core as c
import adsk.fusion as f

from ..services.references import col, ref, require, result, unique, val
from .assembly import occurrence_info
from .data import file_by_id
from .inspection import doc_id


def projection(ctx, a, p):
    sketch = ctx.resolve(p["sketch"])
    require(sketch.parentComponent == ctx.comp, "Specify the target sketch's component")
    linked = p.get("linked", True)
    created = sketch.project2(ctx.entities(p["entities"]), linked)
    require(created, "Projection returned no entities")
    return {
        "linked": linked,
        "entities": [ref(x) for x in created],
        "constrained": sketch.isFullyConstrained,
    }


def derive(ctx, a, p):
    doc = unique([x for x in ctx.app.documents if doc_id(x) == p["source_document_id"]])
    require(
        doc != ctx.app.activeDocument and doc.isSaved and not doc.isModified,
        "Use a different, saved and unmodified source document",
    )
    source = require(
        f.Design.cast(doc.products.itemByProductType("DesignProductType")),
        "Expected a design source",
    )
    root = source.rootComponent
    allowed = [
        x
        for group in (root.sketches, root.bRepBodies, root.constructionPlanes)
        for x in group
    ]

    def resolve(key):
        matches = [x for x in allowed if x.name == key]
        if not matches:
            matches = list(source.findEntityByToken(key) or [])
        obj = unique(matches)
        require(obj in allowed, "Select a root sketch, body or construction plane")
        return obj

    entities = [resolve(key) for key in p["entities"]]
    require(
        all(x not in entities[:i] for i, x in enumerate(entities)),
        "Duplicate source geometry",
    )
    group = ctx.comp.features.deriveFeatures
    spec = group.createInput(source)
    spec.sourceEntities = entities
    spec.isIncludeFavoriteParameters = p.get("favorites", False)
    return result(group.add(spec), p)


def reference(o):
    require(o, "Fusion did not return an occurrence")
    require(o.isReferencedComponent, "Expected a linked external component")
    link = o.documentReference
    return dict(occurrence_info(o), file_id=link.dataFile.id, version=link.version)


def library_file(ctx, key):
    file = file_by_id(ctx.app.data, key)
    require(
        file.isComplete and file.fileExtension.lower() == "f3d",
        "Use a complete Fusion design file",
    )
    return file


def placement(ctx, point):
    matrix = c.Matrix3D.create()
    matrix.translation = ctx.point(point).asVector()
    return matrix


def external_component(ctx, a, p):
    if a == "list":
        rows = []
        for o in ctx.root.allOccurrences:
            if o.isReferencedComponent:
                try:
                    rows.append(reference(o))
                except (RuntimeError, AttributeError):
                    rows.append({"path": o.fullPathName, "unresolved": True})
        return rows
    if a == "insert":
        file = library_file(ctx, p["file_id"])
        m = placement(ctx, p.get("offset", [0, 0, 0]))
        return reference(ctx.root.occurrences.addByInsert(file, m, True))
    o = ctx.occ(p["occurrence"])
    require(
        o.isReferencedComponent and o.assemblyContext is None,
        "Select a direct external child",
    )
    before = reference(o)
    if a == "update":
        if before["out_of_date"] is False:
            return {"updated": False, "before": before}
        require(
            before["out_of_date"] and o.documentReference.getLatestVersion(),
            "Update unavailable",
        )
    else:
        file = library_file(ctx, p["file_id"])
        require(o.replace(file, p.get("replace_all", False)), "Replace failed")
    # Replacement can invalidate the original occurrence and its path.
    return {
        "updated": True,
        "before": before,
        "verify": "Re-list external components and check joints.",
    }


def fastener(ctx, a, p):
    file = library_file(ctx, p["file_id"])
    transforms = [placement(ctx, x) for x in p["offsets"]]
    placed = []
    for i, m in enumerate(transforms):
        try:
            placed.append(reference(ctx.root.occurrences.addByInsert(file, m, True)))
        except Exception as exc:
            return {
                "state": "partial",
                "placements": placed,
                "inspect_index": i,
                "error": str(exc)[:500],
                "recovery": "Inspect placement before retry. Do not replay the array.",
            }
    return {"state": "completed", "placements": placed}


def edit_in_place(ctx, a, p):
    target = reference(ctx.occ(p["occurrence"]))
    active = ctx.d.activeOccurrence
    return {
        "target": target,
        "active_occurrence": active.fullPathName if active else None,
        "active_component": ctx.d.activeComponent.name,
        "execution": "manual",
        "command": "Edit In Place",
        "verify": "Check active context and synchronize references in Fusion before finishing.",
    }


def rigid_group(ctx, a, p):
    groups = ctx.root.rigidGroups
    if a == "list":
        return [
            dict(
                name=g.name,
                occurrences=[o.fullPathName for o in g.occurrences],
                suppressed=g.isSuppressed,
            )
            for g in groups
        ]
    occurrences = [ctx.occ(x) for x in p["occurrences"]]
    require(
        len({o.fullPathName for o in occurrences}) == len(occurrences) >= 2,
        "Select distinct occurrences",
    )
    return result(groups.add(col(occurrences), p.get("include_children", False)), p)


def motion_link(ctx, a, p):
    group = ctx.root.motionLinks
    if a == "list":
        return [
            dict(
                name=x.name,
                first=x.jointOne.name,
                second=x.jointTwo.name if x.jointTwo else None,
                value_one=x.valueOne.expression,
                value_two=x.valueTwo.expression,
                reverse=x.isReversed,
            )
            for x in group
        ]
    first, second = ctx.resolve(p["first"]), ctx.resolve(p["second"])
    require(first != second, "Select distinct joints")
    kinds = {
        f.JointTypes.RevoluteJointType: (
            f.JointMotionTypes.RevoluteJointRotateMotionType,
            "deg",
        ),
        f.JointTypes.SliderJointType: (
            f.JointMotionTypes.SliderJointSlideMotionType,
            "mm",
        ),
    }
    spec = group.createInput(first, second)
    for key, joint in (("One", first), ("Two", second)):
        kind = joint.jointMotion.jointType
        require(kind in kinds, "Only revolute and slider joints are supported")
        motion, unit = kinds[kind]
        setattr(spec, "motion" + key, motion)
        setattr(spec, "value" + key, val(p["value_" + key.lower()], unit))
    spec.isReversed = p.get("reverse", False)
    return result(group.add(spec), p)


def _children(root, target, boundaries):
    # Resolve the exact path one level at a time without indexing unrelated trees.
    level = root.occurrences
    while target:
        matches = [
            o
            for o in level
            if o.fullPathName == target or target.startswith(o.fullPathName + "+")
        ]
        parent = unique(matches)
        comp = parent.component
        require(
            (comp.partNumber or comp.name) not in boundaries,
            "Cannot expand a purchase boundary",
        )
        level = list(parent.childOccurrences)
        if parent.fullPathName == target:
            require(level, "Expected a subassembly")
            break
    return level


def bom(ctx, a, p):
    start = perf_counter()
    boundaries = set(p.get("purchase_boundaries", []))
    target = p.get("subassembly")
    depth = p.get("max_depth")
    scoped = bool(boundaries or target or depth)
    if scoped:
        roots = _children(ctx.root, target, boundaries)
    else:
        roots = ctx.root.allOccurrences
    pending = [(o, 1) for o in roots]
    pending.reverse()
    ready = perf_counter()
    buckets = defaultdict(list)
    rows, skipped, truncated = [], [], []
    visited = definitions = purchased_count = 0
    materials_ms = 0.0
    while pending:
        o, level = pending.pop()
        visited += 1
        comp = o.component
        # IDs can be shared by copied external files. Check actual definitions.
        bucket = buckets[comp.id]
        row = next((entry for obj, entry in bucket if obj == comp), None)
        if row is None:
            definitions += 1
            name, number = comp.name, comp.partNumber
            purchased = (number or name) in boundaries
            row = dict(
                component=name,
                part_number=number,
                quantity=0,
                paths=[],
                assembly=not purchased and bool(comp.occurrences.count),
                body_count=None if purchased else comp.bRepBodies.count,
            )
            bucket.append((comp, row))
        if row["body_count"] is None:
            purchased_count += 1
        if row["assembly"]:
            if depth and level >= depth:
                truncated.append(o.fullPathName)
            elif scoped:
                pending.extend(
                    (child, level + 1) for child in reversed(list(o.childOccurrences))
                )
            if not p.get("include_assemblies"):
                if row["body_count"]:
                    skipped.append(o.fullPathName)
                continue
        if not row["quantity"]:
            rows.append((comp, row))
        row["quantity"] += 1
        row["paths"].append(o.fullPathName)

    grouped = perf_counter()
    # Page only after grouping so quantities never depend on the page size.
    first = p.get("page_start", 0)
    paged = "page_start" in p or "limit" in p
    end = first + p.get("limit", 25) if paged else len(rows)
    items = []
    for comp, row in rows[first:end]:
        if p.get("materials") and row["body_count"] is not None:
            before = perf_counter()
            row["bodies"] = [
                dict(
                    name=b.name,
                    material=b.material.name if b.material else None,
                    mass_kg=b.physicalProperties.mass if b.isSolid else None,
                )
                for b in comp.bRepBodies
            ]
            materials_ms += (perf_counter() - before) * 1000
        items.append(row)
    result = {
        "items": items,
        "root_bodies": ctx.root.bRepBodies.count,
        "skipped_assemblies_with_bodies": skipped,
        "scope": "Occurrence counts by definition. Direct BRep bodies per unit only. Review materials, suppressed items and root bodies separately.",
    }
    if scoped:
        result.update(subassembly=target, truncated_assemblies=truncated)
    if paged:
        result.update(total=len(rows), next_start=end if end < len(rows) else None)
    if p.get("diagnostics"):
        result["diagnostics"] = dict(
            visited=visited,
            definitions=definitions,
            purchased=purchased_count,
            enumerate_ms=round((ready - start) * 1000, 3),
            group_ms=round((grouped - ready) * 1000, 3),
            materials_ms=round(materials_ms, 3),
            total_ms=round((perf_counter() - start) * 1000, 3),
        )
    return result
