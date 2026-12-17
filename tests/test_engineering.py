import math
from unittest.mock import AsyncMock

import jsonschema
import pytest

from fusion_mcp import engine
from fusion_mcp.config import Settings
from fusion_mcp.dfm import evaluate, parameters_mm
from fusion_mcp.plate import plan_plate, verify_plate
from fusion_mcp.server import definitions
from fusion_mcp.workflows import compile_batch, literal_lengths, ordered_parameters


def check(process, feature, **options):
    data = dict(process=process, features=[dict(id="a", **feature)], **options)
    return evaluate(data)["features"]["a"]


def codes(row):
    return {f["code"] for f in row["findings"]}


@pytest.mark.parametrize(
    "depth,code",
    [
        (9.9, None),
        (10, "supplier_depth_conflict"),
        (16, "supplier_depth_conflict"),
        (16.1, "supplier_depth"),
    ],
)
def test_supplier_is_opt_in(depth, code):
    spec = dict(kind="hole", diameter=2, depth=depth, edge_distance=3)
    assert not codes(check("cnc", spec))
    row = check("cnc", spec, profile="quanzhou-2026-08")
    assert codes(row) == ({code} if code else set())


def test_cnc_design_decisions():
    hole = check(
        "cnc",
        dict(
            kind="hole",
            diameter="0.4 cm",
            edge_distance=2,
            depth=6,
            blind=True,
            side=True,
            stock_thickness=6,
            thread_depth=6,
        ),
    )
    assert codes(hole) == {
        "edge_breakout",
        "blind_breakthrough",
        "thread_runout",
        "side_access",
    }
    assert hole["metrics"]["depth_over_diameter"] == 1.5
    p = dict(
        kind="pocket",
        inside_radius=2,
        depth=12,
        cutter_diameter=5,
        reach=9,
        width=4,
        floor_radius=1,
    )
    assert codes(check("cnc", p)) == {
        "tool_radius",
        "short_reach",
        "tool_width",
        "floor_radius",
    }
    assert codes(
        check("cnc", dict(p, inside_radius=2.5, width=10, reach=20, floor_radius=0))
    ) == {"corner_engagement"}


def test_print_and_fit():
    feature = dict(
        kind="wall",
        thickness=1.2,
        line_width=0.45,
        perimeters=3,
        load="across_layers",
        support_access=False,
    )
    row = check("fdm", feature)
    assert codes(row) == {"path_budget", "layer_load", "trapped_support"}
    assert row["metrics"]["margin_mm"] == -0.15
    fit = check(
        "fdm",
        dict(
            kind="fit", bore=10.2, shaft=10, bore_tolerance=0.12, shaft_tolerance=0.10
        ),
    )
    assert fit["metrics"] == {"min_clearance_mm": -0.02, "max_clearance_mm": 0.42}
    assert codes(fit) == {"clearance"}
    trial = check(
        "fdm",
        dict(
            kind="coupon", nominal=10, measured=9.8, target=15, surface="bore", axis="X"
        ),
    )
    assert trial["metrics"]["offset_candidate_mm"] == 15.2
    assert trial["metrics"]["scale_candidate_mm"] == pytest.approx(15 * 10 / 9.8)
    assert codes(trial) == {"coupon_repeat"}


@pytest.mark.parametrize(
    "bad", [True, 0, -2, "-3 mm", "10 kg", None, "$missing", float("inf"), {}]
)
def test_bad_dimension(bad):
    with pytest.raises(ValueError):
        check("cnc", dict(kind="hole", depth=2, diameter=bad))


def test_mismatched_profile_and_feature():
    x = dict(kind="hole", depth=2, diameter=1)
    with pytest.raises(ValueError):
        check("fdm", x)
    with pytest.raises(ValueError):
        check("fdm", x, profile="quanzhou-2026-08")
    with pytest.raises(ValueError):
        check("cnc", dict(x, surprise="1"))
    with pytest.raises(ValueError):
        evaluate(dict(process="cnc", features=[dict(id="same", **x)] * 2))


def test_independent_order_and_cycle():
    assert ordered_parameters(
        {"pitch": "length - 2 * margin", "margin": 10, "length": "2 * margin"}
    ) == ["margin", "length", "pitch"]
    with pytest.raises(ValueError, match="Circular"):
        ordered_parameters({"a": "b - 2 mm", "b": "a + 3 mm"})
    with pytest.raises(ValueError, match="Circular"):
        ordered_parameters({"a": "a + 1 mm"})
    p = {
        "units": "cm",
        "parameters": {
            "x": 2,
            "y": {"value": 3},
            "z": "1 in",
            "a": {"value": 6, "unit": ""},
            "b": "x + 1 mm",
        },
    }
    assert literal_lengths(p) == {"x": 20, "y": 30, "z": 25.4}
    assert parameters_mm(
        [
            dict(name="x", internal_value=1, unit="in"),
            dict(name="a", internal_value=3, unit="deg"),
        ]
    ) == {"x": 10}


def test_rounded_web_and_plate_verification():
    p = {
        "length": 100,
        "width": 60,
        "thickness": 6,
        "hole_margin": 5,
        "hole_diameter": 8,
        "corner_radius": 10,
    }
    with pytest.raises(ValueError, match="rounded edge"):
        plan_plate(p, {})
    plan = plan_plate(dict(p, hole_margin=10), {})
    assert plan["edge_web_mm"] == 6
    body = dict(bounds_mm=[[0, 0, 0], [100, 60, 6]], volume_mm3=plan["volume_mm3"])
    faces = [
        dict(
            geometry="Cylinder",
            radius_mm=r,
            origin_mm=[x, y, 0],
            area_mm2=2 * math.pi * r * 6,
            axis=[0, 0, 1],
        )
        for x, y in plan["hole_centers_mm"]
        for r in (4, 10)
    ]
    assert verify_plate(plan, body, faces)["matches"]
    faces[0]["area_mm2"] /= 2
    assert not verify_plate(plan, body, faces)["checks"]["holes"]
    faces[1]["radius_mm"] = 8
    assert not verify_plate(plan, body, faces)["checks"]["corners"]


async def test_reject_before_document(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "HOME", tmp_path)
    e = engine.Engine(Settings(backend="bridge"))
    e.bridge.call = AsyncMock(side_effect=AssertionError("Must not call Fusion"))
    item = dict(
        operation="plate.create",
        length=50,
        width=40,
        thickness=10,
        corner_radius=10,
        hole_margin=5,
        hole_diameter=8,
    )
    for params in (
        {"steps": [item]},
        {"steps": [dict(item, corner_radius=1)], "parameters": {"m": "m"}},
        {
            "steps": [dict(item, corner_radius=1)],
            "review": {"process": "cnc", "features": []},
        },
    ):
        with pytest.raises(ValueError):
            await e.invoke("batch", dict(action="run", params=params), "a")
    assert not e.bridge.call.called
    with pytest.raises(ValueError):
        compile_batch({"steps": [{"operation": "dfm.check"}]})


async def test_parametric_preflight_and_recheck(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "HOME", tmp_path)
    e = engine.Engine(Settings(backend="bridge"))
    review = {
        "process": "cnc",
        "features": [
            dict(
                id="a",
                kind="hole",
                depth="$depth",
                diameter="$diameter",
                edge_distance=4,
            )
        ],
    }
    job = dict(
        parameters={"depth": 10, "diameter": 2},
        steps=[dict(operation="validate.check")],
        review=review,
    )
    _, result = await e.invoke("batch", {"action": "check", "params": job}, "s")
    assert result["review"]["features"]["a"]["metrics"]["depth_over_diameter"] == 5
    e.bridge.call = AsyncMock(
        return_value=[
            dict(name="depth", unit="mm", internal_value=1.2),
            dict(name="diameter", unit="mm", internal_value=0.3),
        ]
    )
    _, r = await e.invoke(
        "dfm", {"action": "inspect", "document_id": "bridge:d", "params": review}, "s"
    )
    e.bridge.call.assert_awaited_once_with("parameters", "list", {}, "bridge:d")
    assert r["features"]["a"]["metrics"]["depth_over_diameter"] == 4
    for t, args in (("fusion_batch", job), ("fusion_dfm", review)):
        schema = next(x.inputSchema for x in definitions("full") if x.name == t)
        jsonschema.validate({"action": "check", "params": args}, schema)


def test_documented_dfm_inputs():
    import json
    import re

    from fusion_mcp.catalog import validate
    from fusion_mcp.config import ROOT, SKILL

    schemas = {t.name: t.inputSchema for t in definitions("standard")}
    for topic in ("manufacturing", "3d-printing"):
        md = (SKILL / "references" / (topic + ".md")).read_text("utf8")
        (fixture,) = re.findall(r"```json\n(.*?)\n```", md, re.S)
        data = json.loads(fixture)
        jsonschema.validate({"action": "check", "params": data}, schemas["fusion_dfm"])
        result = evaluate(data)
        assert result["review_count"] >= 2
    md = (ROOT / "docs/tools.md").read_text("utf8")
    for fixture in re.findall(r"```json\n(.*?)\n```", md, re.S):
        command = json.loads(fixture)
        if "arguments" in command:
            args = command["arguments"]
            jsonschema.validate(args, schemas[command["name"]])
            validate(
                command["name"].removeprefix("fusion_"),
                args.get("action", "get"),
                args.get("params", {}),
            )


async def test_explicit_unit_on_existing_parameter(monkeypatch, tmp_path):
    from fusion_mcp.batching import resolved_group
    from fusion_mcp.workflows import parameter_units

    monkeypatch.setattr(engine, "HOME", tmp_path)
    service = engine.Engine(Settings(backend="bridge"))
    service.bridge.call = AsyncMock(return_value=[])
    p = {"name": "width", "value": 2, "unit": "cm"}
    await service.route("parameters", "set", p, "bridge:d")
    service.bridge.call.assert_awaited_once_with(
        "parameters", "set", dict(p, value="2 cm"), "bridge:d"
    )
    rows = resolved_group([("w", "parameters", "set", p)], {}, 1)
    assert rows[0][-1]["value"] == "2 cm" and p["value"] == 2
    for value in ("width + 2 mm", "1 in"):
        assert (
            parameter_units("parameters", "update", dict(p, value=value))["value"]
            == value
        )
