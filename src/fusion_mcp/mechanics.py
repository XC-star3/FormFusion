"""Offline design comparisons from declared dimensions and measurements."""

import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from .dfm import Item

Positive = Annotated[FiniteFloat, Field(gt=0)]


class Pair(Item):
    driver_teeth: int = Field(ge=3)
    driven_teeth: int = Field(ge=3)


class SpurPair(Pair):
    """Standard external spur gears, no profile shift, matching tooth systems."""

    kind: Literal["spur_pair"]
    module_mm: Positive


class Chain(Pair):
    """Roller chain. Speed ratio is an average over complete tooth pitches."""

    kind: Literal["chain"]
    pitch_mm: Positive


class TimingBelt(Pair):
    """Open two-pulley pitch line without idlers, stretch or sag."""

    kind: Literal["timing_belt"]
    pitch_mm: Positive
    center_mm: Positive


class Screw(Item):
    """Relative turns signed positive in the chosen direction of advance."""

    kind: Literal["screw"]
    pitch_mm: Positive
    starts: int = Field(ge=1)
    turns: FiniteFloat


class Rectangle(Item):
    """Solid rectangular section. Height is perpendicular to the centroidal axis."""

    kind: Literal["rectangle"]
    width_mm: Positive
    height_mm: Positive


class State(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mass_kg: Positive
    arm_mm: FiniteFloat | None = Field(
        default=None, description="Signed gravity moment arm about the same axis."
    )
    stiffness_n_per_mm: Positive | None = None


class MassChange(Item):
    """Compare the same assembly boundary, pose and loading conditions."""

    kind: Literal["mass_change"]
    before: State
    after: State


class Mechanics(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    items: list[
        Annotated[
            SpurPair | Chain | TimingBelt | Screw | Rectangle | MassChange,
            Field(discriminator="kind"),
        ]
    ] = Field(min_length=1, max_length=80)


def transmission(pair):
    z1, z2 = pair.driver_teeth, pair.driven_teeth
    metrics = {"speed_ratio_in_over_out_abs": z2 / z1}
    if isinstance(pair, SpurPair):
        d1, d2 = pair.module_mm * z1, pair.module_mm * z2
        metrics["standard_center_mm"] = (d1 + d2) / 2
    elif isinstance(pair, Chain):
        d1 = pair.pitch_mm / math.sin(math.pi / z1)
        d2 = pair.pitch_mm / math.sin(math.pi / z2)
    else:
        d1, d2 = pair.pitch_mm * z1 / math.pi, pair.pitch_mm * z2 / math.pi
        a = pair.center_mm
        if a <= (d1 + d2) / 2:
            raise ValueError(f"{pair.id}: open belt requires separated pitch circles")
        # Two external tangents and the two wrapped arcs, on the pitch line.
        dr = abs(d2 - d1) / 2
        angle = math.asin(dr / a)
        metrics.update(
            small_wrap_deg=180 - 2 * math.degrees(angle),
            pitch_length_mm=2 * a * math.cos(angle)
            + math.pi * (d1 + d2) / 2
            + 2 * dr * angle,
        )
    metrics.update(driver_pitch_diameter_mm=d1, driven_pitch_diameter_mm=d2)
    return metrics


def mass_change(item):
    before, after = item.before, item.after
    saved = before.mass_kg - after.mass_kg
    metrics = {"mass_saved_kg": saved, "mass_saved_pct": 100 * (saved / before.mass_kg)}
    for name in ("arm_mm", "stiffness_n_per_mm"):
        if (getattr(before, name) is None) != (getattr(after, name) is None):
            raise ValueError(f"{item.id}: supply {name} for both states or neither")
    if before.arm_mm is not None:
        for label, state in (("before", before), ("after", after)):
            metrics[f"gravity_moment_{label}_nm"] = (
                state.mass_kg * (state.arm_mm / 1000) * 9.81
            )
    if before.stiffness_n_per_mm is not None:
        k = before.stiffness_n_per_mm
        loss = (k - after.stiffness_n_per_mm) / k
        metrics["stiffness_loss_pct"] = 100 * loss
        if loss > 0 and saved > 0:
            metrics["saving_over_loss"] = (
                metrics["mass_saved_pct"] / metrics["stiffness_loss_pct"]
            )
    return metrics


def evaluate(data):
    rows = {}
    for item in Mechanics.model_validate(data).items:
        if item.id in rows:
            raise ValueError("Duplicate item id: " + item.id)
        if isinstance(item, Pair):
            metrics = transmission(item)
        elif isinstance(item, Screw):
            lead = item.pitch_mm * item.starts
            metrics = {"lead_mm_per_rev": lead, "travel_mm": lead * item.turns}
        elif isinstance(item, Rectangle):
            w, h = item.width_mm, item.height_mm
            metrics = {
                "area_mm2": w * h,
                "second_moment_mm4": w * h * h * h / 12,
                "section_modulus_mm3": w * h * h / 6,
            }
        else:
            metrics = mass_change(item)
        if not all(math.isfinite(v) for v in metrics.values()):
            raise ValueError("Non-finite result for " + item.id)
        rows[item.id] = {
            "kind": item.kind,
            "metrics": {k: float(f"{v:.12g}") for k, v in metrics.items()},
        }
    return {
        "items": rows,
        "scope": "Declared inputs only. No CAD inspection, strength, torque capacity or safety verification.",
    }
