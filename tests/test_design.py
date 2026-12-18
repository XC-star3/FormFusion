from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from fusion_mcp import design, robustness
from fusion_mcp.backends import UnknownOutcome
from fusion_mcp.catalog import validate, writes
from fusion_mcp.config import Settings
from fusion_mcp.engine import Engine

PLATE = dict(
    parameters={"length_mm": 120},
    steps=[dict(operation="create_plate", length="$length_mm", width=80, thickness=8)],
)
TRIAL = dict(parameter="length_mm", value_mm=160, expected_size_mm=[160, 80, 8])
SPAN = dict(name="Pitch", parameter="pitch")


@pytest.mark.parametrize(
    "args,expected",
    [
        (dict(parts=1, reuse=True), "part"),
        (dict(parts=5), "hybrid"),
        (dict(parts=6), "assembly"),
        (dict(parts=25, concept=True), "hybrid"),
        (dict(parts=2, bom=True, concept=True), "assembly"),
    ],
)
async def test_choose_architecture(args, expected):
    service = Engine(Settings())
    service.bridge.call = AsyncMock(side_effect=AssertionError)
    via, report = await service.invoke(
        "design_intent", dict(action="plan", params=args), "test"
    )
    assert via == "core" and report["recommended"] == expected
    assert report["review_distribution"] == (args["parts"] > 5)
    assert not writes("design_intent", "plan")


def test_ownership_and_features():
    job = dict(
        intent="hybrid",
        steps=[
            dict(operation="component.create", id="arm", name="Arm"),
            dict(operation="sketch.create", id="profile", component="@arm.path"),
            dict(operation="feature.extrude", sketch="@profile.token", distance=10),
            dict(operation="modify.fillet", entities=["corner"], radius=1),
            dict(operation="sketch.create", name="Late"),
            dict(
                operation="occurrence.position",
                occurrence="@arm.path",
                offset=[1, 2, 3],
            ),
        ],
    )
    report = design.check_job(job)
    assert report["owners"]["profile"] == "@arm.path" and report["compatible"]
    assert {x["code"] for x in report["findings"]} == {
        "root_geometry",
        "cross_component_reference",
        "after_finishing",
        "review_captured_position",
    }
    assert not design.check_job(dict(job, intent="part"))["compatible"]
    assert not design.check_job(dict(PLATE, intent="assembly"))["compatible"]
    assert not design.check_job(PLATE)["findings"]
    multi = design.check_job(dict(PLATE, steps=PLATE["steps"] * 2))
    assert (
        multi["compatible"] and multi["findings"][0]["code"] == "review_multiple_solids"
    )


async def test_new_job_rejected_before_document_write():
    service = Engine(Settings(backend="bridge"))
    service.bridge.call = AsyncMock(side_effect=AssertionError)
    job = dict(steps=[dict(operation="component.create", name="Link")])
    _, data = await service.invoke("batch", dict(action="check", params=job), "test")
    assert not data["valid"]
    with pytest.raises(ValueError, match="intent"):
        await service.invoke("batch", dict(action="run", params=job), "test")
    service.bridge.call.assert_not_awaited()


@pytest.mark.parametrize(
    "t,a,p",
    [
        ("design_intent", "plan", dict(parts=True)),
        ("skeleton", "plan", dict(parameters={}, spans=[SPAN])),
        ("skeleton", "plan", dict(parameters={"pitch": 10}, spans=[SPAN, SPAN])),
        (
            "skeleton",
            "plan",
            dict(parameters={"pitch": 10}, spans=[dict(SPAN, plane="XY2")]),
        ),
        ("rigid_group", "create", dict(occurrences=["a", "a"])),
        (
            "motion_link",
            "create",
            dict(first="a", second="a", value_one=2, value_two=1),
        ),
        (
            "motion_link",
            "create",
            dict(first="a", second="b", value_one=-1, value_two=1),
        ),
        ("projection", "create", dict(sketch="Base", entities=[1])),
        ("external_component", "insert", dict(file_id="id", offset=[0, 1, True])),
        (
            "external_component",
            "replace",
            dict(file_id="id", occurrence="a", replace_all="yes"),
        ),
        ("fastener", "insert", dict(file_id="id", offsets=[[1, 2, 3]] * 2)),
        ("assembly_constraint", "plan", dict(first="A", second="B", constraints=[{}])),
        ("bom", "list", dict(materials=1)),
        ("robustness_test", "run", dict(job=PLATE, cases=[TRIAL] * 13)),
    ],
)
def test_strict_design_inputs(t, a, p):
    with pytest.raises(ValueError):
        validate(t, a, p)


async def test_layout_and_manual_constraints():
    service = Engine(Settings())
    service.bridge.call = AsyncMock(side_effect=AssertionError)
    params = dict(parameters={"pitch": "base / 2", "base": 80}, spans=[SPAN])
    _, plan = await service.invoke("skeleton", dict(action="plan", params=params), "s")
    assert plan["parameters"]["order"] == ["base", "pitch"]
    assert plan["job"]["steps"][-1]["value"] == "$pitch"
    for bad in (0, {"value": 45, "unit": "deg"}, "base + pitch"):
        with pytest.raises(ValueError):
            design.skeleton_job(dict(params, parameters={"pitch": bad}))
    constraint = dict(kind="align", first_geometry="seat", second_geometry="frame")
    _, data = await service.invoke(
        "assembly_constraint",
        dict(
            action="plan",
            params=dict(first="A", second="B", constraints=[constraint] * 2),
        ),
        "s",
    )
    assert data["execution"] == "manual" and data["check_duplicate_types"] == ["align"]
    for tool, action, args in (
        ("skeleton", "create", params),
        ("robustness_test", "run", dict(job=PLATE, cases=[TRIAL])),
    ):
        with pytest.raises(ValueError, match="new"):
            await service.invoke(
                tool, dict(action=action, params=args, document_id="existing"), "s"
            )
    for tool, action, args in (
        ("fastener", "insert", dict(file_id="id", offsets=[[1, 2, 3]])),
        ("design_audit", "inspect", {}),
        ("design_intent", "get", {}),
    ):
        with pytest.raises(ValueError, match="document_id"):
            await service.invoke(tool, dict(action=action, params=args), "s")
    service.bridge.call.assert_not_awaited()


async def test_audit_legacy_fallback_and_ownership():
    summary = dict(
        document_id="d",
        design_intent=2,
        components=[
            dict(
                path="Arm:1",
                component="Arm",
                body_count=4,
                grounded=True,
                ground_to_parent=True,
            ),
            dict(path="Arm:1+Bolt:1", component="Bolt"),
            dict(
                path="Frame:1",
                component="Frame",
                external=True,
                out_of_date=True,
                body_count=1,
            ),
        ],
        parameters=[dict(name="L", dependents=["d1"])],
        bodies=[{}],
        joints=[],
        timeline=[dict(health=1, name="Lost")],
    )
    bridge = NS(
        call=AsyncMock(
            side_effect=[summary, [{}], dict(underconstrained=[dict(sketch="Free")])]
        )
    )
    data = await design.inspect(bridge, "d")
    assert data["counts"]["body_instances"] == 6 and data["counts"]["depth"] == 2
    assert {x["code"] for x in data["findings"]} == {
        "review_multi_body",
        "timeline_health",
        "root_bodies_with_children",
        "underconstrained",
        "stale_reference",
        "review_grounding",
    }
    assert [x.args for x in bridge.call.await_args_list] == [
        ("inspect", "summary", {}, "d"),
        ("inspect", "bodies", {"component": "Arm:1+Bolt:1"}, "d"),
        ("validate", "check", {}, "d"),
    ]
    bridge.call = AsyncMock(return_value=summary)
    with pytest.raises(ValueError, match="changed"):
        await design.inspect(bridge, "other")


@pytest.mark.parametrize(
    "job,trial",
    [
        (dict(PLATE, background=True), TRIAL),
        (dict(PLATE, steps=[dict(operation="export.step", path="x.step")]), TRIAL),
        (dict(PLATE, parameters={"length_mm": "20 mm * 6"}), TRIAL),
        (PLATE, dict(TRIAL, value_mm=120)),
        (PLATE, dict(TRIAL, value_mm=-1)),
        (PLATE, dict(TRIAL, expected_size_mm=[100, 1, -8])),
        (PLATE, dict(TRIAL, value_mm=True)),
        (
            dict(
                PLATE,
                steps=[
                    *PLATE["steps"],
                    dict(operation="parameters.update", name="length_mm", value=150),
                ],
            ),
            TRIAL,
        ),
    ],
)
def test_preflight_rejects_unsafe_or_invalid_trials(job, trial):
    with pytest.raises(ValueError):
        robustness.prepare(dict(job=job, cases=[trial]))


@pytest.mark.parametrize(
    "event",
    [
        "ok",
        "dimension",
        "disconnect",
        "unexpected",
        "failed",
        "switch",
        "restore_failed",
    ],
)
async def test_restore_and_no_replay(event):
    service = Engine(Settings(backend="bridge"))
    service.batch = AsyncMock(
        return_value=dict(state="completed", task_id="t", document_id="new")
    )
    current = "120 mm"
    updates = []

    async def bridge(t, a, p, doc):
        nonlocal current
        assert doc == "new"
        if event == "switch" and updates:
            raise ValueError("target changed")
        if t == "parameters":
            if a == "update":
                updates.append(p["value"])
                if event == "disconnect":
                    raise UnknownOutcome("inspect before retry")
                current = p["value"]
                if event == "failed" and len(updates) == 1:
                    raise ValueError("recompute")
                if event == "restore_failed" and len(updates) == 2:
                    raise ValueError("restore")
            if event == "unexpected" and a == "get" and updates:
                current = "160.00 mm"
            return [
                dict(
                    name="length_mm",
                    internal_value=float(current.split()[0]) / 10,
                    unit="mm",
                    dependents=["d1"],
                    expression=current,
                )
            ]
        if t == "validate":
            return dict(healthy=True, fully_constrained=True)
        length = float(current.split()[0])
        if event == "dimension":
            length = 150
        return [
            dict(volume_mm3=length * 640, bounds_mm=[[-1, 2, 3], [length - 1, 82, 11]])
        ]

    service.bridge.call = bridge
    report = await robustness.run(service, dict(job=PLATE, cases=[TRIAL]), "s")
    assert report["state"] == {"ok": "completed", "disconnect": "unknown"}.get(
        event, "partial"
    )
    assert report["cases"][0]["restored"] == (event in ("ok", "dimension", "failed"))
    assert len(updates) == (1 if event in ("unexpected", "disconnect", "switch") else 2)
    assert service.batch.await_args.args[0].document_id is None
