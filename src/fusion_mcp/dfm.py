"""Read-only engineering screening. All lengths in mm after binding."""

import math
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationInfo

from .workflows import mm


def length(value, info: ValidationInfo):
    if isinstance(value, str) and value.startswith("$"):
        bindings = info.context or {}
        if value[1:] not in bindings:
            raise ValueError("Missing length parameter " + value)
        value = bindings[value[1:]]
    return mm(value)


Positive = Annotated[
    float,
    Field(gt=0, allow_inf_nan=False),
    BeforeValidator(length, json_schema_input_type=float | str),
]
Nonnegative = Annotated[
    float,
    Field(ge=0, allow_inf_nan=False),
    BeforeValidator(length, json_schema_input_type=float | str),
]


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")


class Hole(Item):
    kind: Literal["hole"]
    diameter: Positive
    depth: Positive
    edge_distance: Positive | None = None
    blind: bool = False
    thread_depth: Positive | None = None
    stock_thickness: Positive | None = None
    side: bool = False


class Pocket(Item):
    kind: Literal["pocket"]
    depth: Positive
    inside_radius: Nonnegative
    cutter_diameter: Positive
    reach: Positive | None = None
    width: Positive | None = None
    floor_radius: Nonnegative = 0


class Wall(Item):
    kind: Literal["wall"]
    thickness: Positive
    line_width: Positive
    perimeters: int = Field(ge=1, le=100)
    load: Literal["in_plane", "across_layers", "unknown"] = "unknown"
    support_access: bool | None = None


class Fit(Item):
    kind: Literal["fit"]
    bore: Positive
    shaft: Positive
    bore_tolerance: Nonnegative
    shaft_tolerance: Nonnegative
    required_clearance: Nonnegative = 0


class Coupon(Item):
    kind: Literal["coupon"]
    nominal: Positive
    measured: Positive
    target: Positive
    surface: Literal["bore", "outside"]
    axis: Literal["X", "Y", "Z"]


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    process: Literal["cnc", "fdm"]
    profile: Literal["generic", "quanzhou-2026-08"] = "generic"
    features: list[
        Annotated[Hole | Pocket | Wall | Fit | Coupon, Field(discriminator="kind")]
    ] = Field(min_length=1, max_length=80)


def parameters_mm(items):
    return {
        x["name"]: 10 * x["internal_value"]
        for x in items
        if x["unit"] in ("mm", "cm", "m", "in", "ft")
    }


def evaluate(data, bindings=None):
    spec = Review.model_validate(data, context=bindings)
    if spec.process != "cnc" and spec.profile != "generic":
        raise ValueError("CNC supplier profile requires process=cnc")
    rows = {}
    for item in spec.features:
        if item.id in rows:
            raise ValueError("Duplicate feature id: " + item.id)
        if (
            isinstance(item, (Hole, Pocket))
            and spec.process != "cnc"
            or isinstance(item, (Wall, Coupon))
            and spec.process != "fdm"
        ):
            raise ValueError("Feature does not match process: " + item.id)
        notes = []
        metrics = {}

        def flag(condition, code, advice, source="engineering", notes=notes):
            if condition:
                notes.append({"code": code, "review": advice, "basis": source})

        if isinstance(item, Hole):
            ratio = item.depth / item.diameter
            metrics["depth_over_diameter"] = ratio
            if item.edge_distance is not None:
                web = item.edge_distance - item.diameter / 2
                metrics["radial_web_mm"] = web
                flag(
                    web <= 0,
                    "edge_breakout",
                    "Check if edge breakout is intentional. Recheck datum and mating function.",
                )
            else:
                flag(
                    True, "edge_unknown", "Measure hole center to the nearest boundary."
                )
            flag(
                item.side,
                "side_access",
                "Check support face, setup direction and clamping clearance.",
            )
            if item.blind:
                if item.stock_thickness is not None:
                    bottom = item.stock_thickness - item.depth
                    metrics["bottom_mm"] = bottom
                    flag(
                        bottom <= 0,
                        "blind_breakthrough",
                        "Check blind depth, drill point and stock thickness.",
                    )
                else:
                    flag(
                        True,
                        "bottom_unknown",
                        "Check remaining stock below the drill point.",
                    )
            if item.thread_depth is not None:
                metrics["thread_allowance_mm"] = item.depth - item.thread_depth
                flag(
                    item.thread_depth > item.depth
                    or item.blind
                    and item.thread_depth >= item.depth,
                    "thread_runout",
                    "Check effective thread length separately from pilot depth and tap lead.",
                )
            if spec.profile == "quanzhou-2026-08":
                flag(
                    item.diameter < 1.2,
                    "supplier_diameter",
                    "Check current quoting window for small holes.",
                    "profile p.1",
                )
                flag(
                    5 <= ratio <= 8,
                    "supplier_depth_conflict",
                    "Published depth limits differ. Confirm hole type and current process window.",
                    "profile pp.1,8",
                )
                flag(
                    ratio > 8,
                    "supplier_depth",
                    "Beyond both published depth ranges. Confirm a different process.",
                    "profile pp.1,8",
                )
                flag(
                    item.blind
                    and item.thread_depth is not None
                    and item.stock_thickness is not None
                    and item.stock_thickness - item.depth < max(1, item.diameter / 2),
                    "supplier_bottom",
                    "Review remaining stock for blind tapping.",
                    "profile p.8",
                )
        elif isinstance(item, Pocket):
            clearance = item.inside_radius - item.cutter_diameter / 2
            metrics.update(
                radial_clearance_mm=clearance,
                depth_over_cutter=item.depth / item.cutter_diameter,
            )
            flag(
                clearance < 0,
                "tool_radius",
                "Selected cutter cannot reproduce the vertical inside corner. Consider a smaller cutter or approved relief.",
            )
            flag(
                clearance == 0,
                "corner_engagement",
                "Check engagement at the matched corner radius.",
            )
            flag(
                item.reach is None,
                "reach_unknown",
                "Verify effective reach and holder clearance.",
            )
            if item.reach is not None:
                metrics["reach_margin_mm"] = item.reach - item.depth
                flag(
                    item.reach < item.depth,
                    "short_reach",
                    "Verify cutting length, shank and holder access.",
                )
            flag(
                item.width is not None and item.width < item.cutter_diameter,
                "tool_width",
                "Review tool diameter against minimum pocket width.",
            )
            flag(
                item.floor_radius > 0,
                "floor_radius",
                "Check the tool nose separately from the wall corner radius.",
            )
        elif isinstance(item, Wall):
            budget = item.line_width * item.perimeters
            metrics.update(
                nominal_path_width_mm=budget, margin_mm=item.thickness - budget
            )
            flag(
                item.thickness < budget - 1e-8,
                "path_budget",
                "Inspect actual perimeter count in the slicer. Overlap and variable width change this estimate.",
            )
            flag(
                item.load != "in_plane",
                "layer_load",
                "Review orientation, root fillets and layer separation under load.",
            )
            flag(
                item.support_access is False,
                "trapped_support",
                "Review orientation, split line or a removable support path.",
            )
        elif isinstance(item, Fit):
            nominal = item.bore - item.shaft
            spread = item.bore_tolerance + item.shaft_tolerance
            minimum = nominal - spread
            metrics.update(min_clearance_mm=minimum, max_clearance_mm=nominal + spread)
            flag(
                minimum < item.required_clearance - 1e-8,
                "clearance",
                "Worst-case diametral clearance is below the requested value. Review tolerances and finish.",
            )
        else:
            error = item.measured - item.nominal
            metrics.update(
                error_mm=error,
                trial_offset_mm=-error,
                trial_scale=item.nominal / item.measured,
                offset_candidate_mm=item.target - error,
                scale_candidate_mm=item.target * item.nominal / item.measured,
            )
            flag(
                True,
                "coupon_repeat",
                f"Test one compensation method on a second {item.axis} {item.surface} coupon with the same settings. Do not stack slicer and CAD offsets.",
            )
        if not all(math.isfinite(x) for x in metrics.values()):
            raise ValueError("Non-finite result")
        rows[item.id] = {
            "kind": item.kind,
            "metrics": {k: round(v, 9) for k, v in metrics.items()},
            "findings": notes,
        }
    referenced = sorted(
        {
            v[1:]
            for item in data["features"]
            for v in item.values()
            if isinstance(v, str) and v.startswith("$")
        }
    )
    return {
        "bindings_mm": {k: round(bindings[k], 9) for k in referenced},
        "process": spec.process,
        "profile": spec.profile,
        "features": rows,
        "review_count": sum(len(x["findings"]) for x in rows.values()),
        "scope": "Declared dimensions only. No CAM, strength, slicer or supplier approval.",
    }
