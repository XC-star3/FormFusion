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


def test_bom_stops_at_declared_purchase_boundaries(sdk):
    module = component("Module", 2)
    module.bRepBodies.clear()
    # No body, child, or material access is available on this purchased unit.
    bearing = NS(name="Supplier Bearing", partNumber="BR-1", id="bearing")
    plate = component("Mount")
    roots = []
    for i in (1, 2):
        path = f"Module:{i}"
        parent = occurrence(module, path)
        parent.childOccurrences = Items(
            [
                occurrence(bearing, path + "+Bearing:1"),
                occurrence(plate, path + "+Mount:1"),
            ]
        )
        roots.append(parent)
    result = sdk.bom(
        NS(root=NS(occurrences=roots, bRepBodies=Items())),
        "list",
        dict(include_assemblies=True, purchase_boundaries=["BR-1"]),
    )
    rows = {r["part_number"]: r for r in result["items"]}
    assert set(rows) == {"Module", "Mount", "BR-1"}
    assert rows["BR-1"]["paths"] == ["Module:1+Bearing:1", "Module:2+Bearing:1"]
    assert rows["BR-1"]["body_count"] is None
    assert rows["Mount"]["body_count"] == 1
    assert all(r["quantity"] == 2 for r in rows.values())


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


def test_scoped_inspection_and_explicit_cloud_query(sdk):
    inspection = importlib.import_module("_test_bridge.handlers.inspection")
    ctx = NS(
        app=NS(activeDocument=NS(name="Demo", creationId="id")), d=NS(designIntent=1)
    )
    # Other sections would require a root component, which is deliberately absent.
    assert inspection.inspect(ctx, "summary", dict(sections=["design_intent"])) == dict(
        document_id="bridge:id:Demo", design_intent=1
    )
    occ = occurrence(component("External"), "Arm:1")
    ctx.root = NS(allOccurrences=[occ])
    for ask in (False, True):
        row = inspection.inspect(
            ctx, "summary", dict(sections=["components"], versions=ask)
        )["components"][0]
        assert row["version_requested"] is ask
        assert row["out_of_date"] is (True if ask else None)


def test_overview_scans_timeline_once_and_keeps_failures(sdk):
    inspection = importlib.import_module("_test_bridge.handlers.inspection")
    # An overview needs neither cloud metadata nor entity tokens.
    root = NS(
        allOccurrences=[
            NS(isGrounded=True, isReferencedComponent=False),
            NS(isGrounded=False, isReferencedComponent=True),
        ],
        joints=[NS(name="J2")],
        asBuiltJoints=[NS(name="J1")],
        bRepBodies=Items(),
    )
    timeline = Items(
        [NS(isGroup=False, healthState=2, name="Hole", errorOrWarningMessage="Lost")]
    )
    ctx = NS(
        app=NS(activeDocument=NS(name="Test", creationId="id")),
        root=root,
        d=NS(
            timeline=timeline,
            allComponents=[
                NS(name="Arm", sketches=[NS(name="Free", isFullyConstrained=False)])
            ],
        ),
    )
    inspection.totals.clear()
    result = inspection.inspect(ctx, "summary", {"overview": True})
    assert result["joint_names"] == ["J1", "J2"]
    assert result["component_count"] == 2
    assert result["grounded_count"] == result["external_count"] == 1
    assert result["timeline_count"] == inspection.totals["timeline_rows_read"] == 1
    assert result["validation"]["issues"][0]["name"] == "Hole"
    assert not result["validation"]["healthy"]
    assert not result["validation"]["fully_constrained"]


async def test_snapshot_returns_each_parameter_and_timeline_row_once(sdk, monkeypatch):
    from fusion_mcp.feedback import observe

    inspection = importlib.import_module("_test_bridge.handlers.inspection")
    user = NS(
        name="Wall", expression="3 mm", unit="mm", value=0.3, dependentParameters=[]
    )
    model = NS(
        name="d1", expression="Wall", unit="mm", value=0.3, dependentParameters=[]
    )
    model.createdBy = NS(name="Cut", objectType="fusion::ExtrudeFeature")
    user.dependentParameters.append(model)
    root = NS(
        allOccurrences=[], bRepBodies=Items(), sketches=[], joints=[], asBuiltJoints=[]
    )
    ctx = NS(
        app=NS(activeDocument=NS(name="Test", creationId="id")),
        root=root,
        comp=root,
        d=NS(
            userParameters=[user],
            allParameters=[model, user],
            allComponents=[root],
            timeline=[
                NS(
                    isGroup=False,
                    healthState=1,
                    name="Cut",
                    errorOrWarningMessage="Check",
                )
            ],
        ),
    )
    calls = []
    serializations = Mock(wraps=inspection.parameter_row)
    monkeypatch.setattr(inspection, "parameter_row", serializations)

    async def call(tool, action, params, doc):
        calls.append(tool)
        return inspection.inspect(ctx, action, params)

    inspection.totals.clear()
    result = await observe(NS(call=call), "bridge:id:Test")
    assert calls == ["inspect"] and serializations.call_count == 2
    assert result["parameters"][0]["dependents"] == ["d1"]
    assert result["model_parameters"][0]["owner"]["name"] == "Cut"
    assert result["validation"]["issues"] == result["timeline"]
    assert inspection.totals["timeline_rows_read"] == 1
    with pytest.raises(ValueError, match="target changed"):
        await observe(NS(call=call), "bridge:other:Test")


def test_occurrence_index_is_local_to_one_dispatch(sdk):
    refs = importlib.import_module("_test_bridge.services.references")
    a = NS(fullPathName="A:1", entityToken="a")
    b = NS(fullPathName="B:1", entityToken="b")
    root = NS(allOccurrences=iter([a, b]))
    app = NS(activeProduct=NS(rootComponent=root))
    ctx = refs.Context(app)
    assert ctx.occ("A:1") is a and ctx.occ("b") is b
    root.allOccurrences = [b]
    with pytest.raises(ValueError, match="Expected one"):
        refs.Context(app).occ("A:1")


@pytest.mark.parametrize("health", [0, 1, 2, 5])
def test_timeline_group_uses_children_instead_of_container(sdk, health):
    inspection = importlib.import_module("_test_bridge.handlers.inspection")
    inspection.f.TimelineGroup = NS(cast=lambda x: x)
    child = NS(name="Cut", healthState=health, errorOrWarningMessage="check")
    group = NS(
        isGroup=True,
        count=1,
        item=lambda i: child,
        healthState=5,
        name="Base",
        errorOrWarningMessage="",
    )
    report = inspection.history(NS(d=NS(timeline=[group])), "list", {})[0]
    assert report["health"] == health
    assert bool(report["issues"]) == bool(health)


def test_repair_rejects_stale_expression_and_restores_bad_rebuild(sdk, monkeypatch):
    eng = importlib.import_module("_test_bridge.handlers.engineering")
    param = NS(expression="10 mm", unit="mm")
    design = NS(
        userParameters=NS(itemByName=lambda k: param),
        computeAll=Mock(return_value=True),
        unitsManager=NS(isValidExpression=lambda *a: True),
    )
    ctx = NS(d=design)
    data = dict(name="Thick", expected_expression="12 mm", value=20)
    with pytest.raises(ValueError, match="changed"):
        eng.repair(ctx, "parameter", data)
    design.computeAll.assert_not_called()
    monkeypatch.setattr(
        eng.inspection,
        "validate",
        lambda *a: dict(healthy=param.expression == "10 mm", fully_constrained=True),
    )
    data["expected_expression"] = "10 mm"
    result = eng.repair(ctx, "parameter", data)
    assert result["state"] == "partial" and result["restored"]
    assert param.expression == "10 mm" and design.computeAll.call_count == 2


def test_visual_failure_restores_hidden_occurrence_camera_and_section(sdk, monkeypatch):
    eng = importlib.import_module("_test_bridge.handlers.engineering")
    original = NS(isSmoothTransition=True)
    viewport = NS(camera=original, refresh=Mock())
    occ = NS(isLightBulbOn=True)
    section = NS(isVisible=True, deleteMe=Mock(return_value=True))
    analyses = NS(
        sectionAnalyses=NS(createInput=Mock(), add=Mock(return_value=section))
    )
    ctx = NS(
        app=NS(activeViewport=viewport),
        d=NS(analyses=analyses),
        occ=lambda _: occ,
        resolve=lambda k: k,
    )

    def fail(*args):
        assert not occ.isLightBulbOn
        viewport.camera = NS()
        raise ValueError("capture failed")

    monkeypatch.setattr(eng.output, "view", fail)
    result = eng.visual_review(
        ctx, "capture", dict(views=["iso"], plane="XY", hide=["Arm"])
    )
    assert result["state"] == "partial" and result["error"] == "capture failed"
    assert occ.isLightBulbOn and viewport.camera is original
    section.deleteMe.assert_called_once()


def test_close_clean_rejects_changes_and_wrong_file(sdk):
    data = importlib.import_module("_test_bridge.handlers.data")
    doc = NS(
        isSaved=True,
        isModified=True,
        dataFile=NS(id="source", isComplete=True),
        close=Mock(return_value=True),
    )
    app = NS(activeDocument=doc)
    with pytest.raises(ValueError):
        data.project_asset(app, "close_clean", {"file_id": "source"})
    doc.isModified = False
    with pytest.raises(ValueError):
        data.project_asset(app, "close_clean", {"file_id": "other"})
    doc.close.assert_not_called()
    assert data.project_asset(app, "close_clean", {"file_id": "source"})["closed"]
    doc.close.assert_called_once_with(False)


def test_bom_partial_tree_and_definition_paging(sdk):
    parent = occurrence(component("Module", 3), "M:1")
    sub = occurrence(component("Gearbox", 2), "M:1+G:1")
    bolt = component("Bolt")
    parent.childOccurrences = Items(
        [sub, occurrence(bolt, "M:1+B:1"), occurrence(bolt, "M:1+B:2")]
    )
    # No childOccurrences on sub. Exploring below the cap would fail.
    root = NS(occurrences=Items([parent]), bRepBodies=Items())
    ctx = NS(root=root)
    params = dict(
        subassembly="M:1",
        max_depth=1,
        diagnostics=True,
        include_assemblies=True,
        limit=1,
    )
    first = sdk.bom(ctx, "list", params)
    assert first["next_start"] == 1 and first["total"] == 2
    assert first["truncated_assemblies"] == ["M:1+G:1"]
    assert first["diagnostics"]["visited"] == 3
    assert first["diagnostics"]["definitions"] == 2
    second = sdk.bom(ctx, "list", dict(params, page_start=1, materials=True))
    assert second["next_start"] is None and second["items"][0]["quantity"] == 2
    assert second["items"][0]["bodies"][0]["mass_kg"] == 0.25
    with pytest.raises(ValueError):
        sdk.bom(ctx, "list", dict(params, subassembly="M:10"))
    with pytest.raises(ValueError, match="purchase boundary"):
        sdk.bom(ctx, "list", dict(params, purchase_boundaries=["Module"]))
