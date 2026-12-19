"""Design intent, dependency and ownership checks. No Fusion SDK imports."""

import re
from collections import Counter
from time import perf_counter

from .workflows import compile_batch, literal_lengths, ordered_parameters

INTENTS = {0: "part", 1: "assembly", 2: "hybrid"}
REQUIRES = {
    ("design_intent", "get"): {"inspect"},
    ("design_audit", "inspect"): {"inspect", "validate"},
    ("skeleton", "create"): {
        "document",
        "sketch",
        "sketch_geometry",
        "constraints",
        "dimensions",
        "parameters",
        "validate",
    },
    ("robustness_test", "run"): {"document", "parameters", "inspect", "validate"},
}
OFFLINE = {
    ("design_intent", "plan"),
    ("design_audit", "check"),
    ("skeleton", "plan"),
    ("robustness_test", "check"),
    ("assembly_constraint", "plan"),
}


def intent_plan(p):
    n = p["parts"]
    drivers = [
        key for key in ("reuse", "collaboration", "bom", "production") if p.get(key)
    ]
    if n == 1:
        kind = "part"
    elif drivers or (n > 5 and not p.get("concept")):
        kind = "assembly"
    else:
        kind = "hybrid"
    return {
        "recommended": kind,
        "parts": n,
        "drivers": drivers,
        "reason": {
            "part": "One independently managed part.",
            "assembly": "Use part files and functional subassemblies. Reuse definitions.",
            "hybrid": "Explore with named internal components and shared layout geometry.",
        }[kind],
        "review_distribution": n > 5,
        "advisory": True,
    }


def graph(values):
    order = ordered_parameters(values)
    dependencies = {}
    for name in order:
        value = values[name]
        if isinstance(value, dict):
            value = value["value"]
        dependencies[name] = sorted(
            set(re.findall(r"\b[A-Za-z_]\w*\b(?!\s*\()", str(value))) & values.keys()
        )
    return {"order": order, "dependencies": dependencies}


def step_sources(value):
    if isinstance(value, str) and value.startswith("@"):
        yield value[1:].split(".")[0]
    elif isinstance(value, (dict, list)):
        for child in value.values() if isinstance(value, dict) else value:
            yield from step_sources(child)


def review_steps(steps, intent, *, strict=False, exceptions=None):
    """Use only known step references. An omitted owner means the root."""
    findings, owners, finish, first_solid = [], {}, {}, {}

    def flag(code, step, **details):
        findings.append(dict(code=code, step=step, **details))

    geometry = {
        "sketch",
        "sketch_geometry",
        "dimensions",
        "constraints",
        "construction",
        "feature",
        "modify",
        "pattern",
        "hole",
        "thread",
        "plate",
        "split",
        "boolean",
        "transform",
    }
    components = any(
        t == "component" and a in ("create", "instance") for _, t, a, _ in steps
    )
    for key, t, a, p in steps:
        owner = p.get("component")
        if (
            t == "component"
            and a in ("create", "instance")
            and intent in ("part", "assembly")
        ):
            flag("internal_component_requires_hybrid", key)
        if (t, a) == ("occurrence", "position"):
            flag("review_captured_position", key)
        if t not in geometry or a in ("list", "describe", "verify"):
            continue
        owners[key] = owner
        if intent == "assembly":
            flag("model_in_part_design", key)
        if t == "plate" or (t == "feature" and p.get("operation_type", "new") == "new"):
            previous = first_solid.setdefault(str(owner), key)
            if previous != key:
                flag("review_multiple_solids", key, source=previous)
        if (
            components
            and not owner
            and t in ("plate", "feature", "hole", "thread", "modify")
        ):
            flag("root_geometry", key)
        for source in sorted(set(step_sources(p))):
            if source != key and source in owners and owners[source] != owner:
                flag("cross_component_reference", key, source=source)
        if t == "modify" and a in ("fillet", "chamfer"):
            finish[str(owner)] = key
        elif str(owner) in finish and t in ("feature", "hole", "pattern", "sketch"):
            flag("after_finishing", key, source=finish[str(owner)])
        if (t, a) == ("constraints", "fixed"):
            flag("fixed_geometry", key)
    conflicts = {"internal_component_requires_hybrid", "model_in_part_design"}
    exceptions = exceptions or {}
    if set(exceptions) - {x["step"] for x in findings if x["code"] not in conflicts}:
        raise ValueError("Only flagged advisory steps can have exceptions")
    for x in findings:
        if x["code"] not in conflicts and x["step"] in exceptions:
            x["reason"] = exceptions[x["step"]]
    blockers = [
        x for x in findings if x["code"] in conflicts or (strict and "reason" not in x)
    ]
    return {
        "intent": intent,
        "findings": findings,
        "owners": owners,
        "compatible": not blockers,
        "blockers": blockers,
    }


def check_job(job):
    from .catalog import validate

    if not isinstance(job, dict):
        raise ValueError("Expected a batch job")
    validate("batch", "check", job)
    steps = compile_batch(job)
    return dict(
        review_steps(
            steps,
            job.get("intent", "part"),
            strict=job.get("strict", False),
            exceptions=job.get("exceptions"),
        ),
        parameters=graph(job.get("parameters", {})),
    )


def skeleton_job(p):
    """One independent datum span per plane. Coordinates seed the solver only."""
    steps = []
    ordered_parameters(p["parameters"])
    lengths = literal_lengths(p)
    for i, span in enumerate(p["spans"]):
        key = span["parameter"]
        spec = p["parameters"][key]
        if (
            isinstance(spec, dict)
            and spec.get("unit", "mm") not in ("mm", "cm", "in", "inch")
        ) or lengths.get(key, 1) <= 0:
            raise ValueError("Use positive length parameters for skeleton spans")
        base = f"span{i}"
        ref = "@" + base
        horizontal = span.get("axis", "x") == "x"
        steps.extend(
            [
                dict(
                    id=base,
                    operation="sketch.create",
                    name=span["name"],
                    plane=span.get("plane", "XY"),
                ),
                dict(
                    id=base + "_info",
                    operation="sketch.describe",
                    sketch=ref + ".token",
                ),
                dict(
                    id=base + "_line",
                    operation="sketch_geometry.line",
                    sketch=ref + ".token",
                    start=ref + "_info.points.0.token",
                    end=[10, 1] if horizontal else [1, 10],
                    construction=True,
                ),
                dict(
                    id=base + "_axis",
                    operation="constraints.horizontal"
                    if horizontal
                    else "constraints.vertical",
                    sketch=ref + ".token",
                    entities=[ref + "_line.entities.0.token"],
                ),
                dict(
                    id=base + "_dim",
                    operation="dimensions.distance",
                    sketch=ref + ".token",
                    entities=[
                        ref + "_line.entities.0.startSketchPoint",
                        ref + "_line.entities.0.endSketchPoint",
                    ],
                    value="$" + span["parameter"],
                    orientation="x" if horizontal else "y",
                    text=[8, 8],
                ),
            ]
        )
    job = dict(intent="part", parameters=p["parameters"], steps=steps)
    return {"job": job, "parameters": check_job(job)["parameters"]}


def constraint_plan(p):
    if p["first"] == p["second"]:
        raise ValueError("Use two distinct occurrences")
    kinds = [x["kind"] for x in p["constraints"]]
    return {
        "execution": "manual",
        "command": "Constrain Components",
        "first": p["first"],
        "second": p["second"],
        "constraints": p["constraints"],
        "check_duplicate_types": sorted(k for k, n in Counter(kinds).items() if n > 1),
        "scope": "Plan only. Verify selections and remaining degrees of freedom in Fusion.",
    }


def summarize(data, rows, elapsed):
    warnings = []
    groups = set()
    for row in rows:
        groups.add(row["component"])
        if row["body_count"] > 1:
            warnings.append(
                {
                    "code": "review_multi_body",
                    "path": row["path"],
                    "bodies": row["body_count"],
                }
            )
        if row.get("out_of_date"):
            warnings.append({"code": "stale_reference", "path": row["path"]})
        if (
            row.get("external")
            and row.get("version_requested", True)
            and row.get("out_of_date") is None
        ):
            warnings.append({"code": "unknown_reference_status", "path": row["path"]})
        if row.get("grounded") and row.get("ground_to_parent"):
            warnings.append({"code": "review_grounding", "path": row["path"]})
    depth = max((r["path"].count("+") + 1 for r in rows), default=0)
    intent = INTENTS.get(data.get("design_intent"), "unknown")
    if rows and data["bodies"]:
        warnings.append(
            {"code": "root_bodies_with_children", "count": len(data["bodies"])}
        )
    elif len(data["bodies"]) > 1:
        warnings.append(
            {"code": "review_multi_body", "path": None, "bodies": len(data["bodies"])}
        )
    if depth > 4:
        warnings.append({"code": "review_depth", "depth": depth})
    if intent == "hybrid" and len(groups) > 5:
        warnings.append({"code": "review_distribution", "distinct_names": len(groups)})
    issues = [x for x in data["timeline"] if x["health"] in (1, 2, 5)]
    for issue in issues:
        warnings.append({"code": "timeline_health", **issue})
    return {
        "document_id": data["document_id"],
        "intent": intent,
        "counts": {
            "occurrences": len(rows),
            "depth": depth,
            "body_instances": sum(x["body_count"] for x in rows),
            "root_bodies": len(data["bodies"]),
            "root_joints": len(data["joints"]),
            "timeline": len(data["timeline"]),
        },
        "occurrences": rows,
        "findings": warnings,
        "parameters": {x["name"]: x["dependents"] for x in data["parameters"]},
        "read_ms": round(elapsed * 1000, 2),
        "scope": "Geometry per occurrence, not unique parts. Multiple bodies can be intentional. Read time includes transport, not recompute.",
    }


async def inspect(bridge, doc, *, versions=False):
    start = perf_counter()
    data = await bridge.call(
        "inspect", "summary", {"versions": True} if versions else {}, doc
    )
    if data["document_id"] != doc:
        raise ValueError("Document changed during audit")
    rows = []
    for item in data["components"]:
        row = {
            k: item[k]
            for k in (
                "path",
                "component",
                "grounded",
                "body_count",
                "external",
                "version_requested",
                "out_of_date",
                "ground_to_parent",
                "part_number",
            )
            if k in item
        }
        if "body_count" not in row:
            bodies = await bridge.call(
                "inspect", "bodies", {"component": item["path"]}, doc
            )
            row["body_count"] = len(bodies)
        rows.append(row)
    validation = await bridge.call("validate", "check", {}, doc)
    report = summarize(data, rows, perf_counter() - start)
    report["validation"] = validation
    report["findings"].extend(
        {"code": "underconstrained", **s}
        for s in report["validation"]["underconstrained"]
    )
    return report
