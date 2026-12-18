"""Exercise the Bridge boundary with SDK doubles. No Autodesk installation required."""

import importlib
import sys
from types import ModuleType
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest


class Items(list):
    @property
    def count(self):
        return len(self)

    def add(self, item):
        self.append(item)
        return True


@pytest.fixture
def sdk(monkeypatch):
    adsk = ModuleType("adsk")
    adsk.core = ModuleType("adsk.core")
    adsk.fusion = ModuleType("adsk.fusion")
    adsk.core.Matrix3D = NS(create=NS)
    adsk.core.ObjectCollection = NS(create=Items)
    adsk.core.ValueInput = NS(createByString=str)
    adsk.fusion.Design = NS(cast=lambda d: d)
    adsk.fusion.JointTypes = NS(RevoluteJointType=1, SliderJointType=2)
    adsk.fusion.JointMotionTypes = NS(
        RevoluteJointRotateMotionType=10, SliderJointSlideMotionType=11
    )
    for mod in (adsk, adsk.core, adsk.fusion):
        monkeypatch.setitem(sys.modules, mod.__name__, mod)
    # Use a temporary package name so the fake SDK cannot pollute other tests.
    from addin import FusionDesignBridge

    monkeypatch.setitem(sys.modules, "_test_bridge", FusionDesignBridge)
    try:
        yield importlib.import_module("_test_bridge.handlers.design")
    finally:
        for key in list(sys.modules):
            if key.startswith("_test_bridge."):
                sys.modules.pop(key)


def component(name, children=0):
    body = NS(
        name="body",
        isSolid=True,
        physicalProperties=NS(mass=0.25),
        material=NS(name="Steel"),
    )
    return NS(
        name=name,
        id="same-id",
        partNumber=name,
        bRepBodies=Items([body]),
        occurrences=Items(range(children)),
    )


def occurrence(comp, path):
    link = NS(
        dataFile=NS(id="source"),
        version=1,
        isOutOfDate=True,
        getLatestVersion=Mock(return_value=True),
    )
    return NS(
        component=comp,
        fullPathName=path,
        entityToken=path,
        isGrounded=False,
        isGroundToParent=False,
        isReferencedComponent=True,
        documentReference=link,
        assemblyContext=None,
        transform2=NS(translation=NS(asArray=lambda: [0, 0, 0])),
        replace=Mock(return_value=True),
    )


def test_bom_shared_definition_and_copied_file(sdk):
    part = component("Bolt")
    clone = component("Bolt")
    clone.version = 2
    root = NS(
        bRepBodies=Items(),
        allOccurrences=[
            occurrence(part, "A"),
            occurrence(part, "B"),
            occurrence(clone, "C"),
            occurrence(component("Module", 3), "D"),
        ],
    )
    data = sdk.bom(NS(root=root), "list", {"materials": True})
    assert [r["quantity"] for r in data["items"]] == [2, 1]
    assert data["items"][0]["bodies"] == [
        dict(name="body", material="Steel", mass_kg=0.25)
    ]
    assert data["skipped_assemblies_with_bodies"] == ["D"]
    assert (
        len(sdk.bom(NS(root=root), "list", {"include_assemblies": True})["items"]) == 3
    )


def test_external_update_and_partial_placement(sdk):
    o = occurrence(component("Seat"), "Seat:1")
    file = NS(fileExtension="f3d", isComplete=True)
    insert = Mock(side_effect=[o, RuntimeError("stopped")])
    ctx = NS(
        app=NS(data=NS(findFileById=lambda key: file)),
        occ=lambda key: o,
        root=NS(allOccurrences=[o], occurrences=NS(addByInsert=insert)),
        point=lambda x: NS(asVector=lambda: x),
        d=NS(activeOccurrence=None, activeComponent=o.component),
    )
    args = dict(occurrence="Seat:1")
    assert sdk.external_component(ctx, "list", {})[0]["version"] == 1
    assert sdk.edit_in_place(ctx, "get", args)["execution"] == "manual"
    sdk.external_component(ctx, "replace", dict(args, file_id="f"))
    o.replace.assert_called_once_with(file, False)
    sdk.external_component(ctx, "update", args)
    o.documentReference.getLatestVersion.assert_called_once()
    o.assemblyContext = NS()
    with pytest.raises(ValueError, match="direct"):
        sdk.external_component(ctx, "update", args)
    data = sdk.fastener(
        ctx, "insert", dict(file_id="f", offsets=[[0, 0, 0], [10, 0, 0], [20, 0, 0]])
    )
    assert data["state"] == "partial" and data["inspect_index"] == 1
    assert insert.call_count == 2 and insert.call_args.args[2] is True
    file.fileExtension = "step"
    with pytest.raises(ValueError):
        sdk.external_component(ctx, "insert", {"file_id": "f"})


def test_assembly_relations_and_units(sdk):
    objs = {k: occurrence(component(k), k) for k in ["A", "B"]}
    joints = {k: NS(jointMotion=NS(jointType=i)) for i, k in enumerate(objs, 1)}
    spec = NS()
    group = NS(
        createInput=Mock(return_value=spec),
        add=Mock(return_value=NS(objectType="adsk::fusion::MotionLink")),
    )
    rigid = NS(add=Mock(return_value=NS(objectType="adsk::fusion::RigidGroup")))
    ctx = NS(
        occ=objs.get, resolve=joints.get, root=NS(motionLinks=group, rigidGroups=rigid)
    )
    sdk.motion_link(
        ctx,
        "create",
        dict(first="A", second="B", value_one=360, value_two=8, reverse=True),
    )
    assert (spec.valueOne, spec.valueTwo, spec.isReversed) == ("360 deg", "8 mm", True)
    sdk.rigid_group(ctx, "create", dict(occurrences=["A", "B"]))
    rigid.add.assert_called_once_with(list(objs.values()), False)
    asm = importlib.import_module("_test_bridge.handlers.assembly")
    out = asm.occurrence(ctx, "ground_to_parent", dict(occurrence="A", grounded=True))
    assert out["ground_to_parent"] and not out["grounded"]


def test_projection_and_derive_source_guard(sdk):
    root = NS()
    entity = NS(name="Layout", parentComponent=root, objectType="adsk::fusion::Sketch")
    root.sketches = [entity]
    root.bRepBodies = root.constructionPlanes = []
    doc = NS(
        creationId="a",
        name="Layout",
        isSaved=True,
        isModified=False,
        products=NS(itemByProductType=lambda key: NS(rootComponent=root)),
    )
    spec = NS()
    group = NS(
        createInput=Mock(return_value=spec),
        add=Mock(return_value=NS(objectType="adsk::fusion::DeriveFeature")),
    )
    target = NS(features=NS(deriveFeatures=group))
    sketch = NS(
        parentComponent=target,
        project2=Mock(return_value=[entity]),
        isFullyConstrained=True,
    )
    ctx = NS(
        app=NS(documents=[doc], activeDocument=doc),
        comp=target,
        resolve=lambda k: sketch,
        entities=lambda keys: [entity],
    )
    args = dict(source_document_id=sdk.doc_id(doc), entities=["Layout"], favorites=True)
    with pytest.raises(ValueError):
        sdk.derive(ctx, "create", args)
    ctx.app.activeDocument = NS(name="Target")
    doc.isModified = True
    with pytest.raises(ValueError):
        sdk.derive(ctx, "create", args)
    group.add.assert_not_called()
    doc.isModified = False
    sdk.derive(ctx, "create", args)
    assert spec.sourceEntities == [entity] and spec.isIncludeFavoriteParameters
    plane = NS(name="Datum", parent=root)
    root.constructionPlanes = [plane]
    sdk.derive(ctx, "create", dict(args, entities=["Datum"]))
    assert spec.sourceEntities == [plane]
    sdk.projection(ctx, "create", dict(sketch="target", entities=["curve"]))
    sketch.project2.assert_called_once_with([entity], True)


def test_nested_child_returns_parent_path(sdk):
    asm = importlib.import_module("_test_bridge.handlers.assembly")
    nested = occurrence(component("Link"), "Frame:1+Link:1")
    child = NS(
        component=nested.component, createForAssemblyContext=Mock(return_value=nested)
    )
    parent = NS(occurrences=NS(addNewComponent=Mock(return_value=child)))
    ctx = NS(
        comp=parent, occ=lambda name: parent, point=lambda p: NS(asVector=lambda: p)
    )
    row = asm.component(ctx, "create", dict(name="Link", component="Frame:1"))
    assert row["path"] == "Frame:1+Link:1"
    child.createForAssemblyContext.assert_called_once_with(parent)
