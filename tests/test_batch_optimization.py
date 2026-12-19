import importlib
import sys
from types import ModuleType
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from addin.FusionDesignBridge.handlers import plate as plate_handler
from fusion_mcp.batching import Runner
from fusion_mcp.plate import build_plate, plan_plate

PLATE = {
    "length": 120,
    "width": 80,
    "thickness": 8,
    "hole_diameter": 6,
    "hole_margin": 10,
    "corner_radius": 5,
    "component": "Plate:1",
}


def primitive(log, fail_at=None):
    def execute(tool, action, args, doc):
        assert doc == "design" and args["component"] == "Plate:1"
        log.append((tool, action, args))
        if tool == fail_at:
            return {"health": 2, "message": "Feature rejected"}
        if tool == "parameters":
            return []
        if tool == "sketch":
            return (
                {"token": args["name"]}
                if action == "create"
                else {"points": [{"token": f"{args['sketch']}-origin"}]}
            )
        if action == "rectangle":
            return {
                "entities": [
                    {"token": f"line-{i}", "endSketchPoint": f"end-{i}"}
                    for i in range(4)
                ]
            }
        if tool == "constraints":
            raise ValueError("OVER_CONSTRAINT")
        if tool == "feature":
            return {"bodies": [{"token": "solid"}]}
        if tool == "construction":
            return {"token": "offset-plane"}
        if action == "point":
            return {"entities": [{"token": f"pt-{len(log)}"}]}
        if action == "edges":
            return [
                {
                    "token": f"edge-{i}",
                    "geometry": "Line3D",
                    "length_mm": 8,
                    "point_mm": [0, 0, 4],
                }
                for i in range(4)
            ]
        if tool == "properties":
            return {"token": "solid", "volume_mm3": plan_plate(PLATE, {})["volume_mm3"]}
        return {"health": 0}

    return execute


@pytest.mark.parametrize("capability", [False, True])
async def test_plate_recipe_negotiation_and_feature_sequence(capability):
    commands, calls = [], []
    execute = primitive(commands)

    async def call(tool, action, args, doc=None):
        calls.append(tool)
        if tool == "status":
            status = {"segment_limit": 8}
            if capability:
                status["plate_recipe"] = 1
            return status
        if tool == "plate_recipe":
            return plate_handler.run(args, doc, execute)
        if tool == "segment":
            return {"items": [execute(*row, doc) for row in args["rows"]]}
        return execute(tool, action, args, doc)

    runner = await Runner.create(NS(call=call), "design", 6)
    result = await build_plate(runner, PLATE)
    assert result["volume_mm3"] == plan_plate(PLATE, {})["volume_mm3"]
    if capability:
        assert calls == ["status", "parameters", "plate_recipe"]
    else:
        assert len(calls) == 21 and "plate_recipe" not in calls
    assert [args["name"] for _, _, args in commands if "name" in args] == [
        "Sketch_Base",
        "Extrude_Base",
        "Sketch_HolePositions",
        "Hole_Mounting",
        "Fillet_Corners",
    ]
    dims = [args for tool, _, args in commands if tool == "dimensions"]
    assert len(dims) == 10
    assert [x["value"] for x in dims] == [
        120,
        80,
        "10 mm",
        "10 mm",
        "(120 mm) - (10 mm)",
        "10 mm",
        "(120 mm) - (10 mm)",
        "(80 mm) - (10 mm)",
        "10 mm",
        "(80 mm) - (10 mm)",
    ]


def test_plate_recipe_stops_on_feature_failure():
    commands = []
    with pytest.raises(ValueError, match=r"feature\.extrude: Feature rejected"):
        plate_handler.run(
            {"plate": PLATE, "plan": plan_plate(PLATE, {})},
            "design",
            primitive(commands, "feature"),
        )
    assert commands[-1][:2] == ("feature", "extrude")
    assert sum(row[0] == "feature" for row in commands) == 1


def test_plate_recipe_stops_on_cancellation(tmp_path):
    task = "a" * 32
    cancel_dir = tmp_path / "cancel"
    cancel_dir.mkdir()
    execute = Mock()

    def create_then_cancel(*args):
        (cancel_dir / f"{task}.json").touch()
        return {"token": "sketch"}

    execute.side_effect = create_then_cancel
    reply = plate_handler.run(
        {"plate": PLATE, "plan": plan_plate(PLATE, {}), "task_id": task},
        "design",
        execute,
        tmp_path,
    )
    assert reply == {"cancelled": True}
    execute.assert_called_once()


@pytest.fixture
def mock_inspection(monkeypatch):
    adsk = ModuleType("adsk")
    adsk.core = ModuleType("adsk.core")
    adsk.fusion = ModuleType("adsk.fusion")
    adsk.core.ValueInput = NS(createByString=str)
    for module in (adsk, adsk.core, adsk.fusion):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    from addin import FusionDesignBridge

    monkeypatch.setitem(sys.modules, "_batch_bridge", FusionDesignBridge)
    try:
        yield importlib.import_module("_batch_bridge.handlers.inspection")
    finally:
        for key in tuple(sys.modules):
            if key.startswith("_batch_bridge."):
                sys.modules.pop(key)


@pytest.mark.parametrize(
    "existing, features", [(False, 0), (False, 3), (True, 0), (True, 3)]
)
def test_parameter_recompute_only_skipped_for_new_parameter_in_empty_timeline(
    mock_inspection, existing, features
):
    param = NS(
        name="wall", expression="2 mm", unit="mm", value=0.2, dependentParameters=[]
    )
    lookup = Mock(side_effect=[param if existing else None, param])
    add = Mock(return_value=param)
    design = NS(
        allParameters=NS(itemByName=lookup),
        userParameters=NS(add=add),
        timeline=NS(count=features),
        computeAll=Mock(return_value=True),
    )
    assert (
        mock_inspection.parameters(NS(d=design), "set", {"name": "wall", "value": 2})[
            0
        ]["internal_value"]
        == 0.2
    )
    assert design.computeAll.call_count == int(existing or features > 0)
    assert add.call_count == int(not existing)


def test_analyze_uses_one_timeline_scan(mock_inspection):
    class Timeline:
        scans = 0

        def __iter__(self):
            self.scans += 1
            yield NS(
                isGroup=False, name="Base", healthState=0, errorOrWarningMessage=""
            )
            yield NS(
                isGroup=False,
                name="Hole",
                healthState=2,
                errorOrWarningMessage="Invalid sketch",
            )

    timeline = Timeline()
    report = mock_inspection.analyze(
        NS(d=NS(allParameters=[], allComponents=[], timeline=timeline)), "summary", {}
    )
    assert timeline.scans == 1
    assert report["validation"]["issues"] == report["timeline"][1:]
