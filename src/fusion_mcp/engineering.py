"""Work planning, request contracts and live engineering evidence."""

import math
from collections import Counter, deque
from graphlib import TopologicalSorter
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, TypeAdapter

from . import acceptance, design
from .backends import UnknownOutcome
from .workflows import ordered_parameters

Label = Annotated[str, Field(min_length=1, max_length=512, pattern=r"\S")]
Length = FiniteFloat | Label
Vector = Annotated[list[FiniteFloat], Field(min_length=3, max_length=3)]
Refs = Annotated[list[Label], Field(min_length=1, max_length=100)]


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Part(Item):
    id: Label
    kind: Literal["assembly", "make", "buy", "fastener", "skeleton"]
    parent: Label | None = None
    quantity: int = Field(ge=1, le=10000, default=1)
    part_number: Label | None = None
    file_id: Label | None = None


class Joint(Item):
    name: Label
    first: Label
    second: Label
    kind: Literal[
        "rigid", "revolute", "slider", "cylindrical", "pin_slot", "planar", "ball"
    ]


class Parameter(Item):
    value: Length
    unit: str = "mm"
    comment: str = ""
    favorite: bool = False


class Observer(Item):
    joint: Label
    channel: Literal["rotation", "slide"] = "rotation"


FIELDS = {
    "acceptance": Annotated[
        list[acceptance.Evidence], Field(max_length=len(acceptance.ALL))
    ],
    "parts": Annotated[list[Part], Field(min_length=1, max_length=500)],
    "joints": Annotated[list[Joint], Field(max_length=500)],
    "parameters": dict[str, object],
    "concept": bool,
    "production": bool,
    "ground_to_parent": bool,
    "mass": bool,
    "favorite": bool,
    "rotation_deg": Vector,
    "offset": Vector,
    "occurrences": Refs,
    "names": Refs,
    "entities": Refs,
    "hide": Refs,
    "fade": Refs,
    "start": Annotated[int, Field(ge=0)],
    "end": Annotated[int, Field(ge=1)],
    "kind": Literal[
        "horizontal",
        "vertical",
        "parallel",
        "perpendicular",
        "concentric",
        "coincident",
        "equal",
        "collinear",
        "midpoint",
        "symmetric",
        "tangent",
    ],
    "views": Annotated[
        list[Literal["iso", "front", "left", "right", "top", "bottom", "back"]],
        Field(min_length=1, max_length=4),
    ],
    "focus": Label,
    "height": Annotated[int, Field(ge=64, le=1920)],
    "width": Annotated[int, Field(ge=64, le=1920)],
    "plane": Literal["XY", "YZ", "XZ"],
    "offset_mm": FiniteFloat,
    "count": Annotated[int, Field(ge=2, le=100)],
    "minimum": FiniteFloat,
    "maximum": FiniteFloat,
    "stop_on_collision": bool,
    "channel": Literal["rotation", "slide"],
    "watch": Annotated[list[Observer], Field(max_length=12)],
    "gap": Annotated[list[Label], Field(min_length=2, max_length=2)],
    "expected_gap_mm": Annotated[
        list[Annotated[FiniteFloat, Field(ge=0)]], Field(min_length=1, max_length=40)
    ],
    "values": Annotated[list[FiniteFloat], Field(min_length=1, max_length=40)],
    **{
        k: Length
        for k in ("value", "diameter", "length", "bore", "pcd", "hole_diameter")
    },
}
ADAPTERS = {k: TypeAdapter(v) for k, v in FIELDS.items()}
ADAPTERS["parameter_values"] = TypeAdapter(
    Annotated[dict[str, Parameter], Field(min_length=1, max_length=100)]
)
ADAPTERS["label"] = TypeAdapter(Label)
SCHEMAS = {k: a.json_schema() for k, a in ADAPTERS.items()}
OFFLINE = {
    ("design_plan", "check"),
    ("dependency_graph", "check"),
    ("motion_sweep", "check"),
}
LIVE = {
    "assembly_overview": {"inspect", "analyze"},
    "component_audit": {"bom", "inspect", "validate"},
    "dependency_graph": {"parameters"},
    "motion_sweep": {"motion", "interference", "validate"},
}


def key_for(t, k):
    if t == "parameter_group" and k == "values":
        return "parameter_values"
    return k if k in ADAPTERS else "label"


def schema(t, fields):
    hints, defs = {}, {}
    for k in sorted(fields):
        field = dict(SCHEMAS[key_for(t, k)])
        defs.update(field.pop("$defs", {}))
        hints[k] = field
    return hints, defs


def check_input(t, a, p):
    for k, v in p.items():
        ADAPTERS[key_for(t, k)].validate_python(v, strict=True)
        if k in (
            "views",
            "occurrences",
            "names",
            "entities",
            "hide",
            "fade",
            "gap",
        ) and len(v) != len(set(v)):
            raise ValueError("Duplicate " + k)
    if t == "sketch_solver" and a == "constrain":
        count = {"horizontal": 1, "vertical": 1, "symmetric": 3, "midpoint": 2}.get(
            p["kind"], 2
        )
        if len(p["entities"]) != count:
            raise ValueError("Wrong number of entities for this constraint")
    if t == "timeline_audit" and a == "group" and p["start"] >= p["end"]:
        raise ValueError("Select at least two consecutive timeline entries")
    if t == "round_stock":
        bolt = set(p) & {"pcd", "hole_diameter", "count"}
        if bolt and len(bolt) != 3:
            raise ValueError("Provide pcd, hole_diameter and count together")
        for k in ("diameter", "length", "bore", "pcd", "hole_diameter"):
            if k in p and not isinstance(p[k], str) and p[k] <= 0:
                raise ValueError("Positive stock dimensions required")
    if t == "visual_review" and "offset_mm" in p and "plane" not in p:
        raise ValueError("Provide a section plane")
    if t == "parameter_group" and a == "create":
        ordered_parameters(p["values"])
    if t == "motion_sweep" and len(p.get("occurrences", [])) == 1:
        raise ValueError("Select at least two occurrences for interference")
    if "expected_gap_mm" in p:
        if (
            "gap" not in p
            or "values" not in p
            or len(p["values"]) != len(p["expected_gap_mm"])
        ):
            raise ValueError("Supply a gap pair and one expected gap per sample")
    if t == "project_asset" and a == "new_folder":
        name = p["name"]
        if (
            name.strip() != name
            or name in (".", "..")
            or any(c in name for c in '/\\:*?"<>|')
        ):
            raise ValueError("Invalid folder name")


def plan(p):
    parts = {x["id"]: x for x in p["parts"]}
    if len(parts) != len(p["parts"]):
        raise ValueError("Duplicate part id")
    graph = TopologicalSorter()
    for k, x in parts.items():
        parent = x.get("parent")
        if parent is not None and (
            parent not in parts or parts[parent]["kind"] != "assembly"
        ):
            raise ValueError("Invalid assembly parent for " + k)
        graph.add(k, *([parent] if parent is not None else []))
    order = list(graph.static_order())
    depths, qty = {}, {}
    expected = Counter()
    notes = []
    for k in order:
        x = parts[k]
        parent = x.get("parent")
        depths[k] = depths.get(parent, 0) + 1
        qty[k] = qty.get(parent, 1) * x.get("quantity", 1)
        if depths[k] > 12 or qty[k] > 10**7:
            raise ValueError("Excessive assembly depth or occurrence count")
        if x["kind"] in ("buy", "fastener") and not x.get("file_id"):
            notes.append(dict(code="resolve_library_source", part=k))
        if x["kind"] not in ("assembly", "skeleton"):
            expected[x.get("part_number") or k] += qty[k]
    if not expected:
        raise ValueError("At least one physical part is required")
    names = set()
    for joint in p.get("joints", []):
        u, v = joint["first"], joint["second"]
        if (
            joint["name"] in names
            or u == v
            or {u, v} - parts.keys()
            or any(parts[x]["kind"] == "skeleton" for x in (u, v))
        ):
            raise ValueError(
                "Joint needs a unique name and two distinct physical nodes"
            )
        names.add(joint["name"])
    architecture = design.intent_plan(
        dict(
            parts=sum(expected.values()),
            concept=p.get("concept", False),
            production=p.get("production", False),
            reuse=any(n > 1 for n in expected.values()),
            collaboration=any(x["kind"] == "assembly" for x in parts.values()),
        )
    )
    if max(depths.values()) > 4:
        notes.append({"code": "review_depth"})
    result = dict(
        architecture=architecture,
        parameters=design.graph(p.get("parameters", {})),
        build_order=sorted(
            order,
            key=lambda k: (0 if parts[k]["kind"] == "skeleton" else 1, -depths[k]),
        ),
        depth=max(depths.values()),
        quantities=qty,
        bom=dict(expected),
        joints=p.get("joints", []),
        findings=notes,
    )
    if p.get("production") or "acceptance" in p:
        result["acceptance"] = acceptance.evaluate(p.get("acceptance", []))
    return result


def dependencies(rows, key=None):
    by_name = {x["name"]: x for x in rows}
    if key is not None and key not in by_name:
        raise ValueError("Unknown parameter")
    pending = deque([key] if key else by_name)
    affected = {}
    while pending:
        name = pending.popleft()
        if name in affected:
            continue
        row = by_name.get(name)
        affected[name] = row or {"name": name, "unresolved": True}
        if row:
            pending.extend(row["dependents"])
    return dict(parameter=key, count=len(affected), affected=affected)


async def assembly_overview(bridge, doc):
    # Older add-ins ignore "overview" and return the requested sections.
    parts = await bridge.call(
        "inspect",
        "summary",
        {"overview": True, "sections": ["components", "bodies", "joints"]},
        doc,
    )
    if parts["document_id"] != doc:
        raise ValueError("Inspection target changed")
    if "component_count" in parts:
        return parts
    analysis = await bridge.call("analyze", "summary", {}, doc)
    components = parts["components"]
    return {
        "document_id": doc,
        "component_count": len(components),
        "root_body_count": len(parts["bodies"]),
        "joint_count": len(parts["joints"]),
        "joint_names": sorted(x["name"] for x in parts["joints"]),
        "grounded_count": sum(bool(x["grounded"]) for x in components),
        "external_count": sum(bool(x["external"]) for x in components),
        "timeline_count": len(analysis["timeline"]),
        "validation": analysis["validation"],
    }


async def audit(bridge, doc, p):
    target = plan(p)
    purchased = {
        x.get("part_number") or x["id"]
        for x in p["parts"]
        if x["kind"] in ("buy", "fastener")
    }
    actual = await bridge.call(
        "bom",
        "list",
        {"include_assemblies": True, "purchase_boundaries": sorted(purchased)},
        doc,
    )
    data = await bridge.call("inspect", "summary", {"sections": ["joints"]}, doc)
    validation = await bridge.call("validate", "check", {}, doc)
    counts = Counter()
    notes = []
    # Older Bridges return all descendants. Keep the same accounting there.
    packaged = {
        path
        for row in actual["items"]
        if (row["part_number"] or row["component"]) in purchased
        for path in row["paths"]
    }

    def inside(path):
        while "+" in path:
            path = path.rsplit("+", 1)[0]
            if path in packaged:
                return True
        return False

    for item in actual["items"]:
        key = item["part_number"] or item["component"]
        paths = [path for path in item["paths"] if not inside(path)]
        if not paths:
            continue
        if item["assembly"] and key not in purchased:
            if item["body_count"]:
                notes.append(dict(code="assembly_bodies", part=key, paths=paths))
            continue
        if key in counts:
            notes.append(dict(code="duplicate_definition", part=key))
        counts[key] += len(paths)
        if item["body_count"] != 1 and key not in purchased:
            notes.append(
                dict(code="review_body_count", part=key, count=item["body_count"])
            )
    for k in sorted(set(counts) | set(target["bom"])):
        if counts[k] != target["bom"].get(k, 0):
            notes.append(
                dict(
                    code="quantity",
                    part=k,
                    expected=target["bom"].get(k, 0),
                    actual=counts[k],
                )
            )
    if actual["root_bodies"] or actual["skipped_assemblies_with_bodies"]:
        notes.append(
            dict(
                code="unassigned_bodies",
                root=actual["root_bodies"],
                paths=actual["skipped_assemblies_with_bodies"],
            )
        )
    existing = {j["name"] for j in data["joints"]}
    for j in target["joints"]:
        if j["name"] not in existing:
            notes.append(dict(code="missing_root_joint", joint=j["name"]))
    result = dict(
        document_id=doc,
        actual=dict(counts),
        expected=target["bom"],
        findings=notes,
        validation=validation,
        matched=not notes and validation["healthy"] and validation["fully_constrained"],
        scope="Part numbers at declared purchase boundaries and root joint names. Verify geometry and joint axes separately.",
    )
    if "acceptance" in target:
        result["acceptance"] = acceptance.evaluate(
            p.get("acceptance", []), bom_matched=result["matched"]
        )
    return result


def check_limits(values, lo=None, hi=None):
    if lo is not None and hi is not None and lo >= hi:
        raise ValueError("Invalid motion limits")
    if any(
        (lo is not None and x < lo - 1e-7) or (hi is not None and x > hi + 1e-7)
        for x in values
    ):
        raise ValueError("Entire sweep must fit the joint limits")
    return dict(values=values, minimum=lo, maximum=hi, samples=len(values))


async def sweep(bridge, doc, p):
    """Sample one driver. Never replay an ambiguous write or overwrite an intervening manual edit."""
    driver = dict(joint=p["joint"], channel=p.get("channel", "rotation"))

    async def read(m):
        return await bridge.call("motion", "get", m, doc)

    before = await read(driver)
    check_limits(p["values"], before["min"], before["max"])
    observers = [(m, await read(m)) for m in p.get("watch", [])]
    report = dict(
        document_id=doc,
        state="completed",
        initial=before,
        samples=[],
        restored=False,
        interference_checked=False,
        interference_samples=0,
        collisions=None,
    )

    def equal(x, y):
        return math.isclose(x, y, abs_tol=1e-5, rel_tol=1e-7)

    last = before["value"]
    try:
        for index, requested in enumerate(p["values"]):
            if not equal((await read(driver))["value"], last):
                raise ValueError("Joint changed during sweep")
            applied = await bridge.call(
                "motion", "set", dict(driver, value=requested), doc
            )
            last = applied["value"]
            item = dict(requested=requested, actual=last, watch=[])
            report["samples"].append(item)
            if not equal(requested, last):
                raise ValueError("Motion target not reached")
            for m, _ in observers:
                item["watch"].append(dict(m, **await read(m)))
            if "gap" in p:
                first, second = p["gap"]
                measurement = await bridge.call(
                    "assembly_place", "clearance", dict(first=first, second=second), doc
                )
                item["gap_mm"] = measurement["distance_mm"]
                if "expected_gap_mm" in p:
                    item["expected_gap_mm"] = p["expected_gap_mm"][index]
                    item["gap_ok"] = equal(item["gap_mm"], item["expected_gap_mm"])
                    if not item["gap_ok"]:
                        report["state"] = "partial"
            if p.get("occurrences"):
                item["interferences"] = await bridge.call(
                    "interference", "check", {"occurrences": p["occurrences"]}, doc
                )
                report["interference_checked"] = True
                report["interference_samples"] += 1
                report["collisions"] = (report["collisions"] or 0) + len(
                    item["interferences"]
                )
                if item["interferences"]:
                    report["state"] = "partial"
                    if p.get("stop_on_collision", True):
                        break
    except UnknownOutcome as exc:
        return dict(
            report,
            state="unknown",
            error=str(exc),
            recovery="Inspect current pose. Do not replay.",
        )
    except Exception as exc:
        report.update(state="partial", error=str(exc)[:500])
    try:
        if not equal((await read(driver))["value"], last):
            raise ValueError("Pose changed. Inspect before restoring")
        if not equal(last, before["value"]):
            await bridge.call("motion", "set", dict(driver, value=before["value"]), doc)
        recovered = [
            equal((await read(m))["value"], v["value"])
            for m, v in [(driver, before), *observers]
        ]
        report["restored"] = all(recovered)
        report["validation"] = await bridge.call("validate", "check", {}, doc)
        if not report["restored"] or not report["validation"]["healthy"]:
            report["state"] = "partial"
    except Exception as exc:
        report.update(
            state="unknown" if isinstance(exc, UnknownOutcome) else "partial",
            restore_error=str(exc)[:500],
        )
    return report
