import base64
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from addin.FusionDesignBridge.handlers import data
from fusion_mcp.backends import Unavailable, native_page, translate
from fusion_mcp.catalog import DATA_SPECS, validate, writes
from fusion_mcp.config import Settings
from fusion_mcp.engine import Engine
from fusion_mcp.project_ids import bridge_project, desktop_alias
from fusion_mcp.workflows import compile_batch


class Collection(list):
    def itemById(self, key):
        return next((r for r in self if r.id == key), None)


@pytest.fixture
def app():
    hub = NS(id="hub", name="Team")
    project = NS(id="p", name="Fixture")
    hub.dataProjects = Collection([project])
    root = NS(id="root", name="Root", isRoot=True, parentProject=project)
    sub = NS(id="dir", name="A", isRoot=False, parentProject=project, parentFolder=root)
    root.dataFolders = [sub]
    project.rootFolder = root

    def version(i):
        return NS(
            id="file",
            name="Plate",
            fileExtension="f3d",
            versionNumber=i,
            versionId="v" + str(i),
            latestVersionNumber=2,
            parentFolder=root,
            parentProject=project,
            isComplete=True,
            isReadOnly=False,
            dateModified=0,
            isMilestone=False,
        )

    first, second = version(1), version(2)
    second.latestVersion = second
    second.versions = [first, second, first]
    root.dataFiles = [second]
    db = NS(
        activeHub=hub,
        dataHubs=Collection([hub]),
        findFolderById={"dir": sub, "root": root}.get,
        findFileById={"file": second, "v1": first, "v2": second}.get,
    )
    doc = NS(
        name="Test",
        creationId="1",
        isSaved=False,
        save=Mock(return_value=True),
        saveAs=Mock(return_value=True),
    )
    return NS(data=db, activeDocument=doc, documents=NS(open=Mock(return_value=doc)))


def test_browse(app):
    assert data.hubs(app, "list", {})["items"][0]["active"]
    project = data.projects(app, "search", {"query": "fiX"})["items"][0]
    assert (
        data.projects(app, "get", {"project_id": project["project_id"]})[
            "root_folder_id"
        ]
        == "root"
    )
    child = data.folders(app, "list", {"project_id": "p"})["items"][0]
    assert (
        data.folders(app, "get", {"folder_id": child["folder_id"]})["parent_folder_id"]
        == "root"
    )
    assert (
        data.files(app, "search", {"folder_id": "root", "query": "late"})["total"] == 1
    )
    assert data.files(app, "list", {"project_id": "p", "page_start": 1})["items"] == []
    assert data.files(app, "get", {"file_id": "file"})["folder_id"] == "root"
    assert (
        data.versions(app, "list", {"file_id": "file", "limit": 1})["next_start"] == 1
    )
    assert (
        data.versions(app, "list", {"file_id": "file", "page_start": 1})["items"][0][
            "version_id"
        ]
        == "v1"
    )
    assert (
        data.versions(app, "get", {"file_id": "file", "version_id": "v1"})[
            "version_number"
        ]
        == 1
    )
    with pytest.raises(ValueError):
        data.versions(app, "get", {"file_id": "file", "version_id": "file"})
    app.documents.open.assert_not_called()
    assert (
        data.files(app, "open", {"file_id": "file"})["document_id"] == "bridge:1:Test"
    )
    with pytest.raises(ValueError):
        data.files(app, "open", {"file_id": "missing"})
    app.documents.open.assert_called_once()


@pytest.mark.parametrize("ext", [".STEP", ".stp", ".f3d"])
def test_import(app, tmp_path, ext):
    manager = app.importManager = Mock()
    manager.importToNewDocument.return_value = app.activeDocument
    path = tmp_path / ("in" + ext)
    path.touch()
    result = data.import_file(app, "new", {"path": str(path)})
    assert result["document_id"] == "bridge:1:Test"
    factory = (
        manager.createFusionArchiveImportOptions
        if ext == ".f3d"
        else manager.createSTEPImportOptions
    )
    factory.assert_called_once_with(str(path.resolve()))
    manager.importToNewDocument.assert_called_once_with(factory.return_value)
    bad = tmp_path / "bad.exe"
    bad.touch()
    for value in [
        str(bad),
        "input.step",
        r"\\server\share\file.step",
        "//server/share/test.f3d",
    ]:
        with pytest.raises(ValueError):
            data.import_file(app, "new", {"path": value})
    manager.importToNewDocument.assert_called_once()


def test_explicit_saves(app):
    doc = app.activeDocument
    with pytest.raises(ValueError):
        data.save(app, "save", {})
    for name in ["plate", " A", "A/B", ""]:
        with pytest.raises(ValueError):
            data.save(app, "save_as", {"folder_id": "root", "name": name})
    doc.saveAs.assert_not_called()
    result = data.save(app, "save_as", {"project_id": "p", "name": "New"})
    assert result["submitted"] and not result["cloud_confirmed"]
    doc.saveAs.assert_called_once_with("New", app.data.findFolderById("root"), "", "")
    doc.isSaved = True
    data.save(app, "save", {"comment": "release"})
    doc.save.assert_called_once_with("release")
    doc.save.return_value = False
    with pytest.raises(ValueError):
        data.save(app, "save", {})


@pytest.mark.parametrize("tool", DATA_SPECS)
def test_data_batch_barrier(tool):
    for spec in DATA_SPECS[tool].split("|"):
        action = spec.split()[0]
        assert writes(tool, action) == (action in ("save", "save_as", "open", "new"))
        with pytest.raises(ValueError, match="Not a batch"):
            compile_batch({"steps": [{"operation": tool + "." + action}]})


def test_validate_and_native():
    for tool, action, p in [
        ("files", "list", {}),
        ("folders", "list", {"folder_id": "a", "project_id": "p"}),
        ("projects", "list", {"page_start": True}),
        ("projects", "list", {"limit": 101}),
        ("save", "save_as", {"name": "Test"}),
        ("files", "get", {"file_id": ""}),
        ("files", "search", {"query": "x", "project_id": "p", "folder_id": "f"}),
        ("hubs", "list", {"component": "c"}),
        ("import", "new", {"path": 123}),
    ]:
        with pytest.raises(ValueError):
            validate(tool, action, p)
    assert translate("files", "search", {"query": "test", "folder_id": "f"}) is None
    assert translate(
        "files", "search", {"query": "test", "project_id": "p", "limit": 2}
    )[1] == dict(queryType="document", operation="search", name="test", project="p")
    assert translate("projects", "list", {"hub_id": "h"}) is None
    rows = [dict(id="p", name="Part"), dict(id="t", name="Top")]
    assert native_page("projects", dict(query="ART"), dict(projects=rows))["total"] == 1
    assert (
        native_page(
            "files",
            dict(project_id="p"),
            dict(results=[dict(id="ID", name="file", parentProjectId="other")]),
        )["total"]
        == 0
    )


def full(scope, short):
    return "a." + base64.urlsafe_b64encode(
        f"business:{scope}#{short}".encode()
    ).decode().rstrip("=")


async def test_resolve_live_project():
    key = full("s", "p")
    assert desktop_alias(key) == "p" and desktop_alias("a.invalid") == "a.invalid"
    bridge = NS(
        call=AsyncMock(
            side_effect=[
                {"hub_id": "h"},
                {"items": [], "next_start": 1},
                {"items": [{"project_id": key}], "next_start": None},
            ]
        )
    )
    assert await bridge_project(bridge, "p") == key
    bridge.call = AsyncMock(
        side_effect=[
            {"hub_id": "h"},
            {
                "items": [{"project_id": key}, {"project_id": full("s2", "p")}],
                "next_start": None,
            },
        ]
    )
    with pytest.raises(ValueError, match="ambiguous"):
        await bridge_project(bridge, "p")


async def test_routing_rejects_old_bridge_and_unguarded_save():
    e = Engine(Settings(backend="bridge"))
    e.bridge.call = AsyncMock(return_value={"handlers": ["document"]})
    with pytest.raises(Unavailable, match="Reload"):
        await e.route("files", "list", {"folder_id": "f"}, None)
    with pytest.raises(ValueError, match="document_id"):
        await e.route("save", "save", {}, None)
    e.bridge.call = AsyncMock(
        side_effect=[{"handlers": ["import"]}, {"document_id": "new"}]
    )
    assert (await e.route("import", "new", {"path": "x.step"}, None))[1][
        "document_id"
    ] == "new"
