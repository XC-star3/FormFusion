import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import jsonschema
import pytest

from fusion_mcp import engineering as eng
from fusion_mcp.backends import UnknownOutcome
from fusion_mcp.catalog import ENGINEERING_SPECS, validate
from fusion_mcp.config import Settings
from fusion_mcp.engine import Engine
from fusion_mcp.server import definitions
from fusion_mcp.workflows import compile_batch


async def test_strict_ownership_and_explicit_exception():
    e = Engine(Settings(backend="bridge"))
    e.bridge.call = AsyncMock(side_effect=AssertionError("unexpected write"))
    steps = [
        dict(operation="component.create", name="Mount", id="mount"),
        dict(operation="sketch.create", component="@mount.path", id="base"),
        dict(operation="feature.extrude", sketch="@base.token", distance=4, id="wall"),
    ]
    job = dict(steps=steps, strict=True, intent="hybrid")
    _, report = await e.invoke("batch", dict(action="check", params=job), "s")
    assert not report["valid"] and len(report["architecture"]["blockers"]) == 2
    with pytest.raises(ValueError, match="strict"):
        await e.invoke("batch", dict(action="run", params=job, document_id="d"), "s")
    e.bridge.call.assert_not_awaited()
    job["exceptions"] = {"wall": "Reviewed shared tool body"}
    _, report = await e.invoke("batch", dict(action="check", params=job), "s")
    assert report["valid"] and all(
        x["reason"] for x in report["architecture"]["findings"]
    )
    job["exceptions"] = {"mount": "Wrong step"}
    with pytest.raises(ValueError, match="advisory"):
        await e.invoke("batch", dict(action="check", params=job), "s")


PARTS = [
    dict(id="Frame", kind="assembly"),
    dict(id="Bearing", kind="buy", parent="Frame", quantity=2, file_id="bearing"),
    dict(id="Bracket", kind="make", parent="Frame"),
]
PLAN = dict(
    parts=PARTS, production=True, parameters={"pitch": "width / 2", "width": 60}
)


async def test_overview_fallback_and_freshness():
    check = dict(healthy=True, fully_constrained=True, issues=[], underconstrained=[])
    summary = dict(
        document_id="d",
        components=[dict(grounded=True, external=False)],
        joints=[dict(name="J1")],
        bodies=[],
    )
    bridge = NS(
        call=AsyncMock(side_effect=[summary, dict(validation=check, timeline=[{}])])
    )
    result = await eng.assembly_overview(bridge, "d")
    assert result["joint_names"] == ["J1"] and result["timeline_count"] == 1
    assert bridge.call.await_count == 2
    bridge.call = AsyncMock(
        side_effect=[
            result,
            dict(result, component_count=2),
            dict(result, document_id="other"),
        ]
    )
    assert (await eng.assembly_overview(bridge, "d"))["component_count"] == 1
    assert (await eng.assembly_overview(bridge, "d"))["component_count"] == 2
    with pytest.raises(ValueError, match="target changed"):
        await eng.assembly_overview(bridge, "d")
    assert bridge.call.await_count == 3


def test_plan_orders_definitions_and_propagates_instance_counts():
    data = eng.plan(dict(PLAN, parts=[dict(PARTS[0], quantity=3), *PARTS[1:]]))
    assert data["architecture"]["recommended"] == "assembly"
    assert data["build_order"][-1] == "Frame" and data["bom"] == {
        "Bearing": 6,
        "Bracket": 3,
    }
    assert data["parameters"]["order"] == ["width", "pitch"]
    for invalid in [
        [*PARTS, PARTS[0]],
        [dict(PARTS[0], parent="Frame"), *PARTS[1:]],
        [dict(PARTS[1], parent="Nope")],
    ]:
        with pytest.raises(ValueError):
            eng.plan(dict(parts=invalid))


async def test_purchase_boundary_and_bom_mismatch():
    def row(name, paths, assembly=False, n=1):
        return dict(
            part_number=name,
            component=name,
            paths=paths,
            quantity=len(paths),
            assembly=assembly,
            body_count=n,
        )

    bom = dict(
        items=[
            row("Bearing", ["A+L", "A+R"], True, 0),
            row("Ball", ["A+L+B", "A+R+B"]),
            row("Bracket", ["A+Bracket"]),
        ],
        root_bodies=0,
        skipped_assemblies_with_bodies=[],
    )
    bridge = NS(
        call=AsyncMock(
            side_effect=[
                bom,
                dict(joints=[], components=[]),
                dict(healthy=True, fully_constrained=True),
            ]
            * 2
        )
    )
    assert (await eng.audit(bridge, "d", PLAN))["matched"]
    assert bridge.call.await_args_list[0].args[2]["purchase_boundaries"] == ["Bearing"]
    bom["items"][0]["paths"].pop()
    result = await eng.audit(bridge, "d", PLAN)
    assert not result["matched"] and result["actual"] == {
        "Bearing": 1,
        "Bracket": 1,
        "Ball": 1,
    }


def test_dependency_walk_deduplicates_cycles_and_marks_gaps():
    rows = [
        dict(name="pitch", dependents=["d1", "offset"]),
        dict(name="offset", dependents=["d1", "pitch"]),
    ]
    result = eng.dependencies(rows, "pitch")
    assert result["count"] == 3 and result["affected"]["d1"]["unresolved"]
    with pytest.raises(ValueError):
        eng.dependencies(rows, "unrelated")


@pytest.mark.parametrize(
    "tool,action,params",
    [
        ("project_asset", "new_folder", dict(folder_id="root", name="../bad")),
        ("sketch_solver", "constrain", dict(sketch="s", kind="equal", entities=["x"])),
        ("assembly_place", "insert", dict(file_id="id", offset=[0, 1, False])),
        ("motion_sweep", "run", dict(joint="J", values=[True])),
        ("motion_sweep", "run", dict(joint="J", values=[1], occurrences=["x"])),
        ("motion_sweep", "run", dict(joint="J", values=[1], gap=["x", "x"])),
        (
            "motion_sweep",
            "run",
            dict(joint="J", gap=["x", "y"], expected_gap_mm=[2]),
        ),
        ("motion_sweep", "run", dict(joint="J", values=[1], expected_gap_mm=[2])),
        (
            "motion_sweep",
            "run",
            dict(joint="J", values=[1, 2], gap=["x", "y"], expected_gap_mm=[2]),
        ),
        ("parameter_group", "create", dict(values={"a": dict(value="a * 2")})),
        ("repair", "parameter", dict(name="x", expected_expression="1 mm", value=True)),
        ("visual_review", "capture", dict(views=["iso", "iso"])),
        ("visual_review", "capture", dict(views=["front"], offset_mm=2)),
        ("round_stock", "create", dict(name="Stock", diameter=10, length=12, pcd=5)),
        ("timeline_audit", "group", dict(name="Base", start=4, end=4)),
        ("design_plan", "check", dict(parts=[dict(id="one", kind="make", quantity=0)])),
    ],
)
def test_invalid_engineering_inputs(tool, action, params):
    with pytest.raises(ValueError):
        validate(tool, action, params)


def test_schema_and_batch_barriers():
    tools = {t.name: t.inputSchema for t in definitions("standard")}
    for k, spec in ENGINEERING_SPECS.items():
        schema = tools["fusion_" + k]
        jsonschema.Draft202012Validator.check_schema(schema)
        for action in spec.split("|"):
            with pytest.raises(ValueError, match="Not a batch"):
                compile_batch(dict(steps=[dict(operation=k + "." + action.split()[0])]))
    jsonschema.validate(dict(action="check", params=PLAN), tools["fusion_design_plan"])
    jsonschema.validate(
        dict(action="create", params=dict(values={"L": {"value": 2}})),
        tools["fusion_parameter_group"],
    )
    jsonschema.validate(
        dict(
            action="capture",
            params=dict(views=["iso"], focus="gripper"),
        ),
        tools["fusion_visual_review"],
    )
    assert len(json.dumps(tools)) > 0


async def test_group_orders_parameters_before_dispatch():
    e = Engine(Settings(backend="bridge"))
    e.bridge.call = AsyncMock(return_value={})
    await e.invoke(
        "parameter_group",
        dict(
            action="create",
            document_id="d",
            params=dict(values={"half": {"value": "base / 2"}, "base": {"value": 10}}),
        ),
        "s",
    )
    assert list(e.bridge.call.await_args.args[2]["values"]) == ["base", "half"]
    with pytest.raises(ValueError, match="document_id"):
        await e.invoke(
            "visual_review", dict(action="capture", params={"views": ["iso"]}), "s"
        )


@pytest.mark.parametrize(
    "event",
    [
        "clean",
        "collision",
        "continue",
        "unknown",
        "switched",
        "edited",
        "range",
        "clamped",
    ],
)
async def test_sweep_verifies_pose_and_does_not_replay(event):
    current = 1
    writes = []

    async def call(t, a, p, doc):
        nonlocal current
        assert doc == "d"
        if t == "validate":
            return {"healthy": True}
        if t == "interference":
            if event == "switched":
                raise ValueError("changed tab")
            if event == "edited":
                current = 3
            return (
                [{"first": "A", "second": "B"}]
                if event in ("collision", "continue")
                else []
            )
        if a == "set":
            writes.append(p["value"])
            if event == "unknown":
                raise UnknownOutcome("timeout")
            current = p["value"] if event != "clamped" or p["value"] == 1 else 0
        return {
            "min": 0,
            "max": 10,
            "value": current if p["joint"] == "J" else -current,
        }

    params = dict(
        joint="J",
        values=[2, 8],
        watch=[dict(joint="K")],
        occurrences=["A", "B"],
        stop_on_collision=event != "continue",
    )
    bridge = NS(call=call)
    if event == "range":
        with pytest.raises(ValueError, match="limits"):
            await eng.sweep(bridge, "d", dict(params, values=[2, 11]))
        assert not writes
        return
    result = await eng.sweep(bridge, "d", params)
    assert result["state"] == {"clean": "completed", "unknown": "unknown"}.get(
        event, "partial"
    )
    if event in ("unknown", "edited"):
        assert writes == [2] and not result["restored"]
    else:
        assert result["restored"] and writes[-1] == 1
    if event == "clean":
        assert [x["watch"][0]["value"] for x in result["samples"]] == [-2, -8]
    if event in ("switched", "unknown", "clamped"):
        assert not result["interference_checked"] and result["collisions"] is None
    if event in ("collision", "continue"):
        assert (
            result["interference_samples"]
            == result["collisions"]
            == (2 if event == "continue" else 1)
        )


@pytest.mark.parametrize("distance,ok", [(60.00000001, True), (0, False)])
async def test_sweep_requires_measured_gap_and_restores(distance, ok):
    position = 5

    async def call(t, a, p, doc):
        nonlocal position
        if t == "validate":
            return {"healthy": True}
        if t == "assembly_place":
            assert a == "clearance" and p == dict(first="A", second="B")
            return {"distance_mm": distance}
        if a == "set":
            position = p["value"]
        return dict(value=position, min=0, max=60)

    result = await eng.sweep(
        NS(call=call),
        "d",
        dict(
            joint="Upper",
            channel="slide",
            values=[30],
            gap=["A", "B"],
            expected_gap_mm=[60],
        ),
    )
    assert result["samples"][0]["gap_ok"] is ok
    assert result["state"] == ("completed" if ok else "partial")
    assert result["restored"] and position == 5


async def test_gap_requires_capability_before_any_motion():
    from fusion_mcp.backends import Unavailable

    engine = Engine(Settings(backend="bridge"))
    engine.bridge.call = AsyncMock(return_value={"handlers": ["motion"]})
    with pytest.raises(Unavailable, match="Gap"):
        await engine.invoke(
            "motion_sweep",
            dict(
                document_id="d",
                action="run",
                params=dict(joint="j", values=[2], gap=["a", "b"]),
            ),
            "s",
        )
    engine.bridge.call.assert_awaited_once_with("status", "get", {})
