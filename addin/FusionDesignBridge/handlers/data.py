"""Desktop Data Panel access. All calls run on the Fusion event thread."""

from pathlib import Path


def found(value, kind):
    if not value:
        raise ValueError(
            f"{kind} unavailable. Check the ID, signed-in account and permissions."
        )
    return value


def page(rows, p, describe):
    start, limit = p.get("page_start", 0), p.get("limit", 25)
    if (
        type(start) is not int
        or start < 0
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise ValueError("Invalid page")
    count = len(rows) if isinstance(rows, list) else rows.count
    stop = min(count, start + limit)
    item = rows.__getitem__ if isinstance(rows, list) else rows.item
    return {
        "items": [describe(item(i)) for i in range(start, stop)],
        "total": count,
        "next_start": stop if stop < count else None,
    }


def hub(data, p):
    return found(
        data.dataHubs.itemById(p["hub_id"]) if "hub_id" in p else data.activeHub, "Hub"
    )


def hubs(app, action, p):
    active = app.data.activeHub

    def info(h):
        return {
            "hub_id": h.id,
            "name": h.name,
            "active": bool(active and h.id == active.id),
            "region": getattr(h, "regionId", None),
        }

    if action == "get":
        return info(hub(app.data, p))
    return page(app.data.dataHubs, p, info)


def project(data, p):
    return found(hub(data, p).dataProjects.itemById(p["project_id"]), "Project")


def projects(app, action, p):
    h = hub(app.data, p)

    def info(pr):
        return {"project_id": pr.id, "name": pr.name, "hub_id": h.id}

    if action == "get":
        pr = project(app.data, p)
        return dict(info(pr), root_folder_id=pr.rootFolder.id)
    rows = h.dataProjects
    if action == "search":
        rows = [pr for pr in rows if p["query"].casefold() in pr.name.casefold()]
    return page(rows, p, info)


def folder(data, p):
    if ("project_id" in p) == ("folder_id" in p) or "folder_id" in p and "hub_id" in p:
        raise ValueError("Specify folder_id alone or project_id with optional hub_id")
    if "folder_id" in p:
        return found(data.findFolderById(p["folder_id"]), "Folder")
    return found(project(data, p).rootFolder, "Project root")


def folder_info(f):
    return {"folder_id": f.id, "name": f.name, "is_root": f.isRoot}


def project_asset(app, action, p):
    if action == "close_clean":
        doc = app.activeDocument
        found(
            doc.isSaved
            and not doc.isModified
            and doc.dataFile.id == p["file_id"]
            and doc.dataFile.isComplete,
            "Unchanged saved document",
        )
        return {"closed": found(doc.close(False), "Close")}
    target = folder(app.data, {"folder_id": p["folder_id"]})
    if action == "new_folder":
        name = p["name"]
        if (
            not name.strip()
            or name != name.strip()
            or any(c in name for c in '/\\:*?"<>|')
            or name in (".", "..")
        ):
            raise ValueError("Use a simple folder name")
        if any(x.name.casefold() == name.casefold() for x in target.dataFolders):
            raise ValueError("Folder exists")
        return folder_info(found(target.dataFolders.add(name), "Created folder"))
    source = file_by_id(app.data, p["file_id"])
    found(
        source.isComplete and source.fileExtension.lower() == "f3d",
        "Complete Fusion design",
    )
    if any(x.name.casefold() == source.name.casefold() for x in target.dataFiles):
        raise ValueError("Destination file exists")
    return file_info(found(source.copy(target), "Copied design"))


def folders(app, action, p):
    f = folder(app.data, p)
    info = dict(
        folder_info(f),
        project_id=f.parentProject.id,
        parent_folder_id=None if f.isRoot else f.parentFolder.id,
    )
    if action == "get":
        return info
    return dict(page(f.dataFolders, p, folder_info), folder=info)


def file_info(f):
    return {
        "file_id": f.id,
        "name": f.name,
        "extension": f.fileExtension,
        "version_id": f.versionId,
        "version_number": f.versionNumber,
    }


def details(f):
    return dict(
        file_info(f),
        folder_id=f.parentFolder.id,
        project_id=f.parentProject.id,
        latest_version_number=f.latestVersionNumber,
        complete=f.isComplete,
        read_only=f.isReadOnly,
        modified=f.dateModified,
        milestone=f.isMilestone,
    )


def file_by_id(data, key):
    return found(data.findFileById(key), "File")


def document_info(doc):
    found(doc, "Document")
    return {
        "document_id": "bridge:" + doc.creationId + ":" + doc.name,
        "name": doc.name,
    }


def files(app, action, p):
    if action in ("get", "open"):
        f = file_by_id(app.data, p["file_id"])
        if action == "open":
            return document_info(app.documents.open(f))
        return details(f)
    if not ("folder_id" in p or "project_id" in p):
        raise ValueError(
            "Global search needs native desktop MCP. Use folder_id or project_id to search one folder with Bridge."
        )
    f = folder(app.data, p)
    rows = f.dataFiles
    if action == "search":
        query = p["query"].casefold()
        if query != "*":
            rows = [r for r in rows if query in r.name.casefold()]
    return dict(
        page(rows, p, file_info), scope="folder", folder_id=f.id, recursive=False
    )


def versions(app, action, p):
    f = file_by_id(app.data, p["file_id"])
    if action == "get":
        version = file_by_id(app.data, p["version_id"])
        if version.id != f.id or version.versionId != p["version_id"]:
            raise ValueError("Version does not belong to this file")
        return details(version)
    latest = f.latestVersion or f
    unique = {v.versionId: v for v in latest.versions}
    unique[latest.versionId] = latest
    rows = sorted(unique.values(), key=lambda v: v.versionNumber, reverse=True)
    return page(rows, p, file_info)


def import_file(app, action, p):
    path = Path(p["path"])
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
        raise ValueError("Use an absolute local path")
    path = path.resolve(strict=True)
    if (
        str(path).startswith(("\\\\", "//"))
        or not path.is_file()
        or path.suffix.lower() not in {".step", ".stp", ".f3d"}
    ):
        raise ValueError("Use a local .step, .stp or .f3d file")
    mgr = app.importManager
    create = (
        mgr.createFusionArchiveImportOptions
        if path.suffix.lower() == ".f3d"
        else mgr.createSTEPImportOptions
    )
    options = found(create(str(path)), "Import options")
    return document_info(mgr.importToNewDocument(options))


def save(app, action, p):
    doc = found(app.activeDocument, "Document")
    if action == "save":
        if not doc.isSaved or set(p) - {"comment"}:
            raise ValueError("Use save_as with a name and destination for a new file")
        success = doc.save(p.get("comment", "Fusion Design"))
    else:
        name = p["name"]
        if (
            not name.strip()
            or name != name.strip()
            or any(c in name for c in '/\\:*?"<>|')
            or name in (".", "..")
        ):
            raise ValueError("Use a simple document name, without a path")
        target = folder(app.data, p)
        if any(x.name.strip().casefold() == name.casefold() for x in target.dataFiles):
            raise ValueError("Name already exists. Choose another name.")
        success = doc.saveAs(name, target, p.get("comment", ""), "")
    found(success, "Save")
    return dict(document_info(doc), submitted=True, cloud_confirmed=False)
