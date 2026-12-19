from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import jsonschema
import pytest

from fusion_mcp import acceptance, engineering
from fusion_mcp.catalog import validate
from fusion_mcp.config import Settings
from fusion_mcp.engine import Engine
from fusion_mcp.server import definitions


def evidence(key, status="pass", **kw):
    return dict(
        check=key, status=status, source="review-v2", detail="Observed result", **kw
    )


PLAN = dict(parts=[dict(id="Link", kind="make")], production=True)


async def test_production_plan_requires_all_seven_reviews_without_fusion():
    engine = Engine(Settings(backend="bridge"))
    engine.bridge.call = AsyncMock(side_effect=AssertionError("unexpected CAD access"))
    _, report = await engine.invoke(
        "design_plan", dict(action="check", params=PLAN), "s"
    )
    review = report["acceptance"]
    assert review["status"] == "unverified"
    assert len(review["incomplete"]) == len(acceptance.REQUIREMENTS) == 7
    assert "acceptance" not in engineering.plan(dict(parts=PLAN["parts"]))
    assert (
        acceptance.evaluate([evidence(k) for k in acceptance.ALL])["status"] == "pass"
    )
    assert (
        acceptance.evaluate([evidence(k, "not_applicable") for k in acceptance.ALL])[
            "status"
        ]
        == "unverified"
    )


@pytest.mark.parametrize(
    "row",
    [
        evidence("unknown"),
        evidence("retention", "maybe"),
        evidence("drive_capacity", measured=12, unit="Nm"),
        evidence("strength", measured=3, maximum=1, minimum=2, unit="MPa"),
        evidence("payload", measured=float("nan"), minimum=1, unit="kg"),
        evidence("fits", maximum=0.1, unit="mm"),
        dict(evidence("output"), source=" "),
        dict(evidence("output"), detail=""),
    ],
)
def test_invalid_evidence(row):
    with pytest.raises(ValueError):
        validate("design_plan", "check", dict(PLAN, acceptance=[row]))


def test_evidence_limits_override_claimed_pass_and_preserve_gaps():
    row = evidence("drive_capacity", measured=38, maximum=20, unit="Nm")
    params = dict(PLAN, acceptance=[row])
    schema = next(
        t.inputSchema for t in definitions("standard") if t.name == "fusion_design_plan"
    )
    jsonschema.validate(dict(action="check", params=params), schema)
    result = engineering.plan(params)["acceptance"]
    assert result["status"] == "fail" and result["failed"] == ["performance"]
    assert "performance" in result["incomplete"]
    assert result["groups"]["performance"]["checks"]["drive_capacity"] == "fail"
    with pytest.raises(ValueError, match="Duplicate"):
        engineering.plan(dict(PLAN, acceptance=[row, row]))
    assert (
        acceptance.evaluate([evidence("travel", measured=120, maximum=120, unit="mm")])[
            "groups"
        ]["motion"]["checks"]["travel"]
        == "pass"
    )


@pytest.mark.parametrize("match", [True, False])
async def test_bom_match_is_independent_of_physical_acceptance(match):
    rows = [evidence(k) for k in acceptance.ALL if k != "physical_coupling"]
    rows.append(evidence("physical_coupling", "fail"))
    item = dict(
        component="Link",
        part_number="Link",
        paths=["Link:1"],
        body_count=1,
        assembly=False,
    )
    bridge = NS(
        call=AsyncMock(
            side_effect=[
                dict(
                    items=[item] if match else [],
                    root_bodies=0,
                    skipped_assemblies_with_bodies=[],
                ),
                dict(joints=[]),
                dict(healthy=True, fully_constrained=True),
            ]
        )
    )
    result = await engineering.audit(bridge, "doc", dict(PLAN, acceptance=rows))
    assert result["matched"] is match
    assert result["acceptance"]["status"] == "fail"
    assert ("cad" in result["acceptance"]["failed"]) is not match
    assert "motion" in result["acceptance"]["failed"]
