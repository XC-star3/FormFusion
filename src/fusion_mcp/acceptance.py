"""Evaluate engineering evidence separately from geometric and BOM checks."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

Text = Annotated[str, Field(min_length=1, max_length=512, pattern=r"\S")]
# Individual requirements stay visible even if a different check already failed.
REQUIREMENTS = {
    "function": ("input", "transmission", "output"),
    "structure": ("load_path", "location", "retention", "locking"),
    "dfm": ("process", "machining_access", "wall_and_depth", "fits"),
    "dfa": ("sequence", "tool_access", "service_access"),
    "motion": ("physical_coupling", "travel", "clearance"),
    "performance": (
        "self_weight",
        "payload",
        "drive_capacity",
        "stiffness",
        "strength",
    ),
    "cad": ("ownership", "timeline", "constraints", "rebuild"),
}
ALL = {item for group in REQUIREMENTS.values() for item in group}


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    check: Text = Field(json_schema_extra={"enum": sorted(ALL)})
    status: Literal["pass", "fail", "unverified", "not_applicable"]
    source: Text
    detail: Text
    # Optional numeric bounds are inclusive and must use the same unit.
    measured: FiniteFloat | None = None
    minimum: FiniteFloat | None = None
    maximum: FiniteFloat | None = None
    unit: Text | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.check not in ALL:
            raise ValueError(f"Unknown engineering check: {self.check}")
        lo, hi = self.minimum, self.maximum
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("Inverted acceptance limits")
        numeric = any(v is not None for v in (self.measured, lo, hi, self.unit))
        if numeric and (
            self.measured is None
            or not self.unit
            or (lo is None and hi is None)
            or self.status == "not_applicable"
        ):
            raise ValueError("Provide a measurement, unit and at least one limit")
        return self


def evaluate(rows, *, bom_matched=None):
    """Summarize supplied evidence. Missing evidence never passes a review."""
    by_check = {}
    for raw in rows:
        item = Evidence.model_validate(raw)
        if item.check in by_check:
            raise ValueError(f"Duplicate engineering check: {item.check}")
        status = item.status
        if item.measured is not None and (
            (item.minimum is not None and item.measured < item.minimum)
            or (item.maximum is not None and item.measured > item.maximum)
        ):
            status = "fail"
        by_check[item.check] = status
    groups = {}
    for name, requirements in REQUIREMENTS.items():
        checks = {key: by_check.get(key, "unverified") for key in requirements}
        if name == "cad" and bom_matched is not None:
            checks["live_audit"] = "pass" if bom_matched else "fail"
        states = set(checks.values())
        status = next(
            (k for k in ("fail", "unverified", "pass") if k in states), "not_applicable"
        )
        groups[name] = dict(status=status, checks=checks)
    failed = [k for k, v in groups.items() if v["status"] == "fail"]
    pending = [k for k, v in groups.items() if "unverified" in v["checks"].values()]
    return dict(
        status="fail"
        if failed
        else "unverified"
        if pending or "pass" not in by_check.values()
        else "pass",
        failed=failed,
        incomplete=pending,
        groups=groups,
        scope="Review of supplied evidence and limits only. No manufacturing or safety certification.",
    )
