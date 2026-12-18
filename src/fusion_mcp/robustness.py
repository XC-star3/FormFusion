"""Rebuild a recipe in a new unsaved design. Never edit the source document."""

import math
from time import perf_counter

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from . import dfm
from .backends import UnknownOutcome
from .catalog import Request
from .design import check_job
from .plate import preflight
from .workflows import compile_batch, literal_lengths


class Trial(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    parameter: str = Field(min_length=1)
    value_mm: FiniteFloat
    # Optional independent measurement of a single body in local component space.
    expected_size_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat] | None = Field(
        default=None, strict=False
    )
    component: str | None = Field(default=None, min_length=1)


def prepare(p):
    job = p["job"]
    audit = check_job(job)
    steps = compile_batch(job)
    if job.get("background") or any(t == "export" for _, t, _, _ in steps):
        raise ValueError("Test jobs must be synchronous and cannot export")
    if job.get("intent") == "assembly" or not audit["compatible"]:
        raise ValueError("Use a self-contained part or hybrid recipe")
    values = literal_lengths(job)
    preflight(steps, values)
    if "review" in job:
        dfm.evaluate(job["review"], values)
    trials = [Trial.model_validate(item) for item in p["cases"]]
    plans = []
    for trial in trials:
        if trial.expected_size_mm and min(trial.expected_size_mm) <= 0:
            raise ValueError("Expected positive body dimensions")
        if trial.parameter not in values or math.isclose(
            trial.value_mm, values[trial.parameter], abs_tol=1e-6
        ):
            raise ValueError("Change a declared, independent literal length parameter")
        if any(
            t == "parameters"
            and not key.startswith("$")
            and a in ("set", "create", "update")
            and args["name"] == trial.parameter
            for key, t, a, args in steps
        ):
            raise ValueError("Test parameter is reassigned by the recipe")
        dims = dict(values, **{trial.parameter: trial.value_mm})
        plan = {
            "parameter": trial.parameter,
            "value_mm": trial.value_mm,
            "plates": preflight(steps, dims),
        }
        if job.get("review") is not None:
            plan["review"] = dfm.evaluate(job["review"], dims)
        plans.append(plan)
    return {
        "audit": audit,
        "cases": plans,
        "scope": "Preflight only. Run creates one new unsaved design.",
    }


async def measure(bridge, doc, trial):
    params = {"component": trial.component} if trial.component else {}
    bodies = await bridge.call("inspect", "bodies", params, doc)
    state = await bridge.call("validate", "check", {}, doc)
    out = {"body_count": len(bodies), "validation": state}
    if len(bodies) == 1:
        b = bodies[0]
        out["volume_mm3"] = b["volume_mm3"]
        out["size_mm"] = [hi - lo for lo, hi in zip(*b["bounds_mm"], strict=True)]
    return out


async def run(service, p, session):
    prepare(p)
    job = p["job"]
    initial = await service.batch(Request(action="run", params=job), session)
    doc = initial.get("document_id")
    report = {
        "document_id": doc,
        "task_id": initial["task_id"],
        "state": initial["state"],
        "cases": [],
        "scope": "New unsaved test design only. No motion sweep or load validation.",
    }
    if initial["state"] != "completed":
        report["error"] = initial.get("error", "Test build incomplete")
        return report
    bridge = service.bridge
    async with service.exclusive():
        for raw in p["cases"]:
            trial = Trial.model_validate(raw)
            key = trial.parameter
            try:
                (before,) = await bridge.call("parameters", "get", {"name": key}, doc)
                baseline = await measure(bridge, doc, trial)
            except Exception as exc:
                report.update(state="partial", error=str(exc)[:500])
                break
            item = {
                "parameter": key,
                "original": before["expression"],
                "value_mm": trial.value_mm,
                "baseline": baseline,
                "restored": False,
                "passed": False,
            }
            report["cases"].append(item)
            original = before["expression"]
            applied = None
            if not math.isclose(
                10 * before["internal_value"], literal_lengths(job)[key], abs_tol=1e-6
            ):
                report.update(state="partial", error="Baseline changed before test")
                break
            try:
                start = perf_counter()
                (applied,) = await bridge.call(
                    "parameters",
                    "update",
                    {"name": key, "value": f"{trial.value_mm} mm"},
                    doc,
                )
                item["update_ms"] = round((perf_counter() - start) * 1000, 2)
                changed = await measure(bridge, doc, trial)
                item["changed"] = changed
                lengths = dfm.parameters_mm(
                    await bridge.call("parameters", "list", {}, doc)
                )
                if "review" in job:
                    item["review"] = dfm.evaluate(job["review"], lengths)
                checks = {
                    "value": math.isclose(lengths[key], trial.value_mm, abs_tol=1e-6),
                    "dependent_parameters": bool(before["dependents"]),
                    "healthy": changed["validation"]["healthy"],
                    "constrained": changed["validation"]["fully_constrained"],
                    "body_count": changed["body_count"] == baseline["body_count"],
                }
                if trial.expected_size_mm is not None:
                    checks["size"] = "size_mm" in changed and all(
                        math.isclose(a, b, abs_tol=1e-5, rel_tol=1e-6)
                        for a, b in zip(
                            changed["size_mm"], trial.expected_size_mm, strict=True
                        )
                    )
                item["checks"] = checks
                item["passed"] = all(checks.values())
            except UnknownOutcome as exc:
                report.update(state="unknown", error=str(exc))
                break
            except Exception as exc:
                item["error"] = str(exc)[:500]
            try:
                (current,) = await bridge.call("parameters", "get", {"name": key}, doc)
                if current["expression"] != original:
                    if (
                        applied is not None
                        and current["expression"] != applied["expression"]
                    ) or not math.isclose(
                        current["internal_value"] * 10, trial.value_mm, abs_tol=1e-6
                    ):
                        raise ValueError(
                            "Unexpected parameter edit. Inspect the test design."
                        )
                    await bridge.call(
                        "parameters", "update", {"name": key, "value": original}, doc
                    )
                (restored,) = await bridge.call("parameters", "get", {"name": key}, doc)
                final = await measure(bridge, doc, trial)
                item["restored"] = (
                    restored["expression"] == original and final == baseline
                )
            except Exception as exc:
                report.update(
                    state="unknown" if isinstance(exc, UnknownOutcome) else "partial",
                    error=str(exc)[:500],
                )
                break
            if not item["restored"]:
                report.update(
                    state="partial", error="Restored baseline could not be verified"
                )
                break
            if not item["passed"]:
                report["state"] = "partial"
    return report
