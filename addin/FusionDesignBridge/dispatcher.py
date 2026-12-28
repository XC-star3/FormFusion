import json
from pathlib import Path

import adsk.core

from . import segments
from .handlers import assembly as asm
from .handlers import data, design, engineering, output
from .handlers import features as ft
from .handlers import inspection as i
from .handlers import plate as plate_handler
from .handlers import sketch as sk
from .services.references import Context, require

BRIDGE_VERSION = json.loads(
    Path(__file__)
    .with_name("FusionDesignBridge.manifest")
    .read_text(encoding="utf-8-sig")
)["version"]

HANDLERS = {
    "assembly_place": engineering.assembly_place,
    "project_asset": data.project_asset,
    "timeline_audit": engineering.timeline_audit,
    "sketch_solver": engineering.sketch_solver,
    "parameter_group": engineering.parameter_group,
    "repair": engineering.repair,
    "visual_review": engineering.visual_review,
    "round_stock": engineering.round_stock,
    "projection": design.projection,
    "derive": design.derive,
    "external_component": design.external_component,
    "rigid_group": design.rigid_group,
    "motion_link": design.motion_link,
    "edit_in_place": design.edit_in_place,
    "bom": design.bom,
    "fastener": design.fastener,
    "hubs": data.hubs,
    "projects": data.projects,
    "folders": data.folders,
    "files": data.files,
    "versions": data.versions,
    "import": data.import_file,
    "save": data.save,
    "document": i.document,
    "inspect": i.inspect,
    "parameters": i.parameters,
    "history": i.history,
    "geometry": i.geometry,
    "measure": i.measure,
    "properties": i.properties,
    "analyze": i.analyze,
    "validate": i.validate,
    "component": asm.component,
    "occurrence": asm.occurrence,
    "joint": asm.joint,
    "motion": asm.motion,
    "interference": asm.interference,
    "feature": ft.feature,
    "modify": ft.modify,
    "hole": ft.hole,
    "thread": ft.thread,
    "boolean": ft.boolean,
    "pattern": ft.pattern,
    "transform": ft.transform,
    "split": ft.split,
    "sketch": sk.sketch,
    "sketch_geometry": sk.geometry,
    "constraints": sk.constraint,
    "dimensions": sk.dimension,
    "construction": sk.construction,
    "capture": output.capture,
    "export": output.export,
    "view": output.view,
    "appearance": output.appearance,
}
READ = {
    "inspect",
    "validate",
    "analyze",
    "geometry",
    "measure",
    "properties",
    "interference",
    "capture",
}
ACTIONS = json.loads(
    Path(__file__).with_name("actions.json").read_text(encoding="utf8")
)


def execute(tool, action, params, document_id=None):
    app = adsk.core.Application.get()
    active = app.activeDocument
    current = i.doc_id(active) if active else None
    if tool == "status":
        return {
            "version": app.version,
            "segment_limit": 8,
            "plate_recipe": 1,
            "assembly_overview": 1,
            "snapshot_summary": 1,
            "parameter_owners": True,
            "ground_to_parent": True,
            "document_id": current,
            "handlers": sorted(HANDLERS),
            "bridge_version": BRIDGE_VERSION,
            "bom_scope": 1,
        }
    if (tool, action) == ("segment", "run"):
        return segments.run(params, document_id, execute)
    if (tool, action) == ("plate_recipe", "run"):
        return plate_handler.run(params, document_id, execute)
    require(
        tool in HANDLERS and action in ACTIONS[tool], "Unsupported Bridge operation"
    )
    require(isinstance(params, dict), "Expected named parameters")
    if tool == "document" and action in ("list", "new", "open", "activate"):
        return i.document(app, action, params)
    if tool == "project_asset" and action in ("new_folder", "copy"):
        return data.project_asset(app, action, params)
    if tool in ("hubs", "projects", "folders", "files", "versions", "import"):
        return HANDLERS[tool](app, action, params)
    require(current, "No active document")
    if document_id or (
        tool not in READ and action not in ("list", "get", "describe", "libraries")
    ):
        require(document_id == current, "Target changed. Inspect the active document.")
        require(
            sum(i.doc_id(d) == current for d in app.documents) == 1,
            "Ambiguous document identity",
        )
    if tool == "project_asset":
        return data.project_asset(app, action, params)
    if tool == "save":
        return data.save(app, action, params)
    if tool == "document":
        return i.document(app, action, params)
    ctx = Context(app, params.get("component"))
    return HANDLERS[tool](ctx, action, params)
