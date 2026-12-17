import copy
import json
from unittest.mock import AsyncMock

import pytest

from fusion_mcp import engine
from fusion_mcp.catalog import GROUPS, OPS, validate
from fusion_mcp.config import Settings
from fusion_mcp.feedback import delta
from fusion_mcp.server import definitions

DOC = "bridge:plate"
OWNER = {"name": "Holes", "role": "Diameter"}


def state(n=6):
    return {
        "document_id": DOC,
        "design_intent": 1,
        "parameters": [
            {"name": "length", "internal_value": 12},
            {"name": "diameter", "internal_value": n / 10, "dependents": ["d4"]},
        ],
        "model_parameters": [{"name": "d4", "owner": OWNER, "internal_value": n / 10}],
        "timeline": [{"index": 0, "name": "Holes", "health": 0}],
        "bodies": [{"name": "plate", "token": str(n), "volume_mm3": 1000 - n}],
        "measurements": [
            {"name": "plate", "cylinders": [{"diameter_mm": n}, {"diameter_mm": 10}]}
        ],
        "validation": {"healthy": True},
    }


def test_incidence_and_filter():
    a, b = state(), state(8)
    out = delta(a, b)
    assert set(out["changes"]) == {
        "parameters",
        "bodies",
        "model_parameters",
        "measurements",
    }
    assert out["affected_features"] == [OWNER] and out["affected_parameters"] == ["d4"]
    assert "length" not in json.dumps(out) and "token" not in json.dumps(out)
    assert out["changes"]["measurements"][0]["before"]["cylinders"] == [
        {"diameter_mm": 6}
    ]
    subset = delta(a, b, ["bodies"])
    assert (
        list(subset["changes"]) == ["bodies"]
        and subset["changed_sections"] == out["changed_sections"]
    )
    b["document_id"] = "other"
    with pytest.raises(ValueError):
        delta(a, b)


def test_no_missed_changes():
    a = state()
    b = copy.deepcopy(a)
    b["parameters"].reverse()
    b["bodies"][0]["token"] = "rotated"
    assert delta(a, b)["changes"] == {}
    b["parameters"].pop()
    b["bodies"].append(dict(b["bodies"][0]))
    b["timeline"][0]["health"] = 2
    del b["model_parameters"]
    b["validation"]["healthy"] = False
    b["design_intent"] = 2
    result = delta(a, b)
    assert result["uncompared"] == ["model_parameters"]
    assert set(result["changes"]) == {
        "bodies",
        "parameters",
        "timeline",
        "validation",
        "design_intent",
    }
    assert result["changes"]["parameters"][0]["change"] == "removed"


@pytest.mark.parametrize(
    "t,a,p",
    [
        ("snapshot", "take", {"view": "fit"}),
        ("snapshot", "take", {"height": 50}),
        ("snapshot", "take", {"measure": "true"}),
        ("compare", "delta", {"before": "x", "images": 1}),
        ("inspect", "summary", {"sections": ["secret"]}),
        ("capabilities", "list", {"group": "unsafe"}),
        ("capabilities", "list", {"group": "solid", "tool": "feature"}),
    ],
)
def test_bad_args(t, a, p):
    with pytest.raises(ValueError):
        validate(t, a, p)


async def test_read_only_saved_pairs(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "HOME", tmp_path)
    service = engine.Engine(Settings(backend="bridge"))
    version = 6

    async def call(t, a, p, d):
        assert d == DOC
        obs = state(version)
        if t == "inspect":
            return {
                k: v
                for k, v in obs.items()
                if k not in ("measurements", "model_parameters", "validation")
            }
        if t == "analyze":
            return dict(
                parameters=obs["model_parameters"], validation=obs["validation"]
            )
        if t == "geometry":
            return [
                {
                    "geometry": "Cylinder",
                    "origin_mm": [0, 0, 0],
                    "radius_mm": version / 2,
                }
            ]
        assert t == "capture"
        return {"png": str(version)}

    service.bridge.call = call

    async def take(view):
        _, x = await service.invoke(
            "snapshot",
            {
                "action": "take",
                "document_id": DOC,
                "params": {"view": view, "measure": True},
            },
            "s",
        )
        return x["snapshot_id"]

    first = await take("iso")
    version = 8
    second = await take("iso")
    mismatch = await take("front")
    args = {
        "action": "delta",
        "params": {"before": first, "after": second, "images": True},
    }
    service.bridge.call = AsyncMock(side_effect=AssertionError("should use cache"))
    _, reply = await service.invoke("compare", args, "z")
    assert reply["_images"] == ["6", "8"] and reply["affected_features"] == [OWNER]
    args["params"]["after"] = mismatch
    with pytest.raises(ValueError, match="matching"):
        await service.invoke("compare", args, "z")
    with pytest.raises(ValueError, match="another"):
        await service.invoke("compare", dict(args, document_id="other"), "z")
    assert set().union(*GROUPS.values()) == set(OPS)
    spec = next(x for x in definitions("full") if x.name == "fusion_compare")
    assert (
        spec.inputSchema["properties"]["params"]["properties"]["sections"]["items"][
            "type"
        ]
        == "string"
    )


def test_creator_and_sketched_dimension(monkeypatch):
    import sys
    from types import SimpleNamespace as NS

    monkeypatch.setitem(sys.modules, "adsk", NS(core=NS(), fusion=NS()))
    monkeypatch.setitem(sys.modules, "adsk.core", sys.modules["adsk"].core)
    monkeypatch.setitem(sys.modules, "adsk.fusion", sys.modules["adsk"].fusion)
    from addin.FusionDesignBridge.handlers.inspection import owner

    sketch = NS(name="Base", objectType="adsk::fusion::Sketch")
    hole = NS(
        name="Hole",
        objectType="adsk::fusion::HoleFeature",
        parentComponent=NS(name="Lid"),
    )
    assert owner(NS(createdBy=NS(parentSketch=sketch)))["owner"]["name"] == "Base"
    assert owner(NS(createdBy=hole, role="Diameter"))["owner"] == {
        "name": "Hole",
        "role": "Diameter",
        "component": "Lid",
        "type": "HoleFeature",
    }
    assert owner(NS()) == {}


def test_recipe_vs_live_mapping():
    from fusion_mcp.feedback import recipe_links

    a, b = state(), state(8)
    a["recipe_links"] = recipe_links(
        [("a", "hole", "through", {"name": "Holes", "diameter": "diameter"})]
    )
    assert delta(a, b)["workflow_feature_hints"] == ["Holes"]
    b["timeline"].append(dict(b["timeline"][0], index=1))
    assert delta(a, b)["workflow_feature_hints"] == []
