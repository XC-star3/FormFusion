import json
import uuid
import weakref
from functools import lru_cache

from mcp import types as mt
from mcp.server.lowlevel import Server

from . import __version__
from .backends import NotStarted
from .catalog import (
    DATA_SPECS,
    DESIGN_FLAGS,
    DESIGN_TOOLS,
    ENGINEERING_SPECS,
    GROUPS,
    OPS,
    OPTIONS,
    SECTIONS,
    SPECS,
)
from .dfm import Review
from .engine import Engine, Rejected, UnknownOutcome
from .engineering import schema as engineering_schema
from .knowledge import entries, read
from .mechanics import Mechanics
from .robustness import Trial

EXTRA = {
    "design_plan": "Plan a parts hierarchy and evaluate seven engineering review categories offline. production=true reports missing evidence.",
    "dependency_graph": "Order declared parameters or trace live downstream parameter and feature owners.",
    "component_audit": "Compare planned quantities, root joints and health to a live design. BOM match is separate from engineering acceptance.",
    "project_asset": "Create a new folder or copy a Fusion file to an explicit folder. close_clean requires matching file_id and document_id and refuses modified files.",
    "assembly_overview": "Read one compact assembly overview with counts, joints and validation.",
    "assembly_place": "Place a linked Fusion file by XYZ rotations (deg) then translation (mm). Read transforms (translation in cm), origins, optional mass and bounds. Measure occurrence clearance.",
    "timeline_audit": "Read first unhealthy feature and timeline groups. Group a healthy inclusive range by zero-based indices.",
    "sketch_solver": "Report loose sketch entities and axis hints. Apply one reviewed geometric constraint to ordered tokens on that sketch.",
    "parameter_group": "Create ordered user parameters with one explicit rebuild or mark favorites. Existing parameters are never replaced.",
    "repair": "Guarded user parameter replacement. Require the exact current expression, verify health and constraints, attempt restore on failure.",
    "visual_review": "Capture 1–4 views with optional focus, hidden occurrences, faded local bodies or temporary section. Restores the camera and temporary overrides.",
    "round_stock": "Native driven shaft, tube or flange along local +Z. Empty component only. Optional PCD, through hole diameter and pattern count together.",
    "motion_sweep": "Sample joint positions (deg or mm), watch linked joints, measure a gap between two leaf paths and check selected occurrences for interference. Verify restoration. Inspect unknown outcomes.",
    "design_intent": "Choose part, hybrid or assembly from independent part count and design goals. get reads the active design with document_id.",
    "design_audit": "Check a batch job offline or inspect owners, parameters, timeline and assembly structure using document_id.",
    "skeleton": "Plan a batch or create a NEW unsaved part with driven construction lines. Each span names a declared length parameter.",
    "robustness_test": "Preflight or rebuild a job in a NEW unsaved document. Test one length at a time, verify and restore it. No existing document_id.",
    "assembly_constraint": "Plan Fusion UI constraints only. No CAD changes. Align offset in mm, angle in deg.",
    "external_component": "Linked Fusion design insert, replace or update. Check reference versions and shared impact first.",
    "edit_in_place": "Read current edit target and external reference for manual Edit In Place. Does not start an edit.",
    "bom": "Count by definition. Optional exact subassembly path, depth and purchase part numbers. Pages cover grouped items.",
    "task": "Shared reads. Only owner can cancel. Reconnect with takeover and the single-use token from background submission.",
    "fastener": "Place linked fasteners from one supplied library design file at distinct xyz offsets (mm). Does not infer sizing.",
    "motion_link": "Link two revolute or slider joints with positive travel amounts in deg or mm. Use reverse to change direction.",
    "rigid_group": "Lock relative positions of already positioned occurrences. Child inclusion defaults to false.",
    "projection": "Project Bridge references to a sketch. Associative by default.",
    "derive": "Derive selected root entities from a different saved open Fusion document. Source and target must be distinct.",
    "hubs": "Desktop account hubs. get defaults to active hub. No hub switch.",
    "projects": "List or filter projects by substring. Defaults to the active hub. get returns root_folder_id.",
    "folders": "Get folder metadata or list direct subfolders. Pass folder_id OR project_id (root, optional hub_id).",
    "files": "List direct files by folder_id or project_id (root). Search native index by name, optionally project_id (incomplete), or a single folder_id. Open only on request, then refresh fusion_status.",
    "versions": "Read version history or verify a version_id belongs to file_id. No promotion.",
    "import": "Import an absolute local STEP, STP or F3D path to a new document. Does not save.",
    "save": "Writes to Autodesk. Require explicit user request and active document_id. save updates existing. save_as requires new name and folder_id OR project_id. Verify cloud sync separately.",
    "status": "Start here. Live desktop connection, available handlers, active document_id.",
    "capabilities": "List actions, params and available backends. Empty via means unavailable. Choose tool or group (data/sketch/solid/assembly/review/system). Add detail=true for selected schemas, or unfiltered native schemas.",
    "batch": "Ordered Bridge workflow. Without document_id creates a NEW design. Steps use operation=tool.action, id, fields, $parameter and @step.field. Use check first.",
    "native": "Only call discovered CRUD schemas. Native integer references are not Bridge tokens. Never execute code.",
    "document": "New unsaved design unless opening/activating existing. Save only on explicit request.",
    "plate": "Create or verify an origin-based plate with optional four through-holes and outer fillets. verify needs body and document_id.",
    "mechanics": "Offline spur gear, chain, timing belt, screw, rectangular section and mass comparisons. Numeric inputs in named units. No CAD reads or strength approval.",
    "dfm": "Read-only CNC/FDM design review. check uses literal lengths. inspect resolves $user_parameter against document_id. Review findings are advisory.",
    "knowledge": "Read engineering notes or examples. Pass relative topic from list.",
    "export": "Absolute local path, extension matching action, never overwrite.",
    "geometry": "Inspect topology. select requires expected_count (default 1), entity edge/face/vertex.",
    "capture": "Returns viewport PNG. Optional view iso/front/top/left/right.",
    "constraints": "Pass ordered Bridge entity tokens on one sketch.",
    "parameters": "Numbers default to mm. String expressions preserve parameter links.",
    "component": "Use exact occurrence paths to target nested components.",
    "occurrence": "ground pins in space. ground_to_parent locks relative to the parent (Bridge 0.6+).",
    "joint": "As-built joints. kind rigid/revolute/slider/cylindrical/pin_slot/planar/ball.",
    "feature": "operation_type new/cut/join/intersect. Profile index is zero-based.",
    "snapshot": "Save local metadata. measure=true includes root cylinders. Optional named view stores a PNG and requires document_id.",
    "compare": "Use delta for changed fields and affected features. Omit after for live summary. images=true returns matching named views.",
}


def design_hints():
    label = {"type": "string", "minLength": 1}
    vector = {
        "type": "array",
        "minItems": 3,
        "maxItems": 3,
        "items": {"type": "number"},
    }

    def sequence(item, limit=100, minimum=1):
        return {"type": "array", "minItems": minimum, "maxItems": limit, "items": item}

    kinds = {
        "parts": {"type": "integer", "minimum": 1},
        "job": {
            "type": "object",
            "description": "Self-contained fusion_batch params, without document_id.",
        },
        "parameters": {"type": "object"},
        "cases": sequence(Trial.model_json_schema(), 12),
        "offset": vector,
        "offsets": sequence(vector, 32),
        "entities": sequence(label),
        "occurrences": sequence(label, minimum=2),
        "spans": sequence(
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "parameter"],
                "properties": {
                    "name": label,
                    "parameter": label,
                    "axis": {"enum": ["x", "y"]},
                    "plane": {"enum": ["XY", "XZ", "YZ"]},
                },
            },
            20,
        ),
        "constraints": sequence(
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["kind", "first_geometry", "second_geometry"],
                "properties": {
                    "kind": {"enum": ["align", "angle", "center", "tangent"]},
                    "first_geometry": label,
                    "second_geometry": label,
                    "value": {"type": "number"},
                },
            }
        ),
        **{
            k: {"type": "number", "exclusiveMinimum": 0}
            for k in ("value_one", "value_two")
        },
        **{k: {"type": "boolean"} for k in DESIGN_FLAGS},
    }
    return kinds


def _lean(schema):
    # Remove generated display titles only. Keep constraints, $refs and defaults.
    if isinstance(schema, dict):
        return {
            k: _lean(v)
            for k, v in schema.items()
            if k != "title" or not isinstance(v, str)
        }
    if isinstance(schema, list):
        return [_lean(v) for v in schema]
    return schema


@lru_cache(maxsize=128)
def _full_schema(name):
    return definitions("full", name)[0].inputSchema


def definitions(mode, only=None):
    out = []
    design_fields = design_hints()
    for t, actions in OPS.items():
        if only and t != only:
            continue
        if mode == "compact" and t not in {
            "status",
            "capabilities",
            "knowledge",
            "batch",
            "task",
        }:
            continue
        if mode == "standard" and t == "native":
            continue
        fields = {k.lstrip("?") for args in actions.values() for k in args} | set(
            OPTIONS.get(t, "").split()
        )
        hints = {name: {} for name in sorted(fields)}
        for name in fields:
            if name in {
                "negative",
                "strict",
                "versions",
                "internal",
                "right_handed",
                "modeled",
                "background",
                "measure",
                "images",
                "construction",
                "keep",
                "grounded",
                "driving",
                "detail",
                "all",
                "coincident",
            }:
                hints[name] = {"type": "boolean"}
            elif name in {"index", "expected_count", "sides"}:
                hints[name] = {
                    "type": "integer",
                    "minimum": 0 if name == "index" else 1,
                }
            elif name in {
                "name",
                "comment",
                "topic",
                "folder_id",
                "file_id",
                "snapshot_id",
                "task_id",
                "takeover_token",
                "operation_type",
                "intent",
                "channel",
                "kind",
                "searchPattern",
            }:
                hints[name] = {"type": "string"}
            elif name in {
                "occurrences",
                "participants",
                "points",
                "tools",
                "steps",
                "sections",
                "rgb",
                "offset",
            }:
                hints[name] = {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "object"}
                    if name in ("steps", "sections")
                    else {},
                }
            elif name in {"parameters", "object", "modifications", "arguments"}:
                hints[name] = {"type": "object"}
        if t in DATA_SPECS:
            for field in fields:
                hints[field] = {"type": "string", "minLength": 1}
            if "limit" in fields:
                hints["limit"] = {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 25,
                }
                hints["page_start"] = {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Use next_start from the previous page.",
                }
        if t == "capabilities":
            hints["group"] = {"type": "string", "enum": sorted(GROUPS)}
        if t in DESIGN_TOOLS:
            if t in ("projection", "derive"):
                fields.add("component")
            hints = {
                k: design_fields.get(k, {"type": "string", "minLength": 1})
                for k in sorted(fields)
            }
        if t == "bom":
            hints.update(
                diagnostics={"type": "boolean"},
                purchase_boundaries={
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "minItems": 1,
                    "maxItems": 256,
                    "uniqueItems": True,
                },
                max_depth={"type": "integer", "minimum": 1, "maximum": 64},
                page_start={"type": "integer", "minimum": 0, "maximum": 10**7},
                limit={"type": "integer", "minimum": 1, "maximum": 100},
            )
        if t in ("snapshot", "compare", "inspect"):
            extra = (
                []
                if t == "inspect"
                else ["measurements", "validation", "model_parameters"]
            )
            hints["sections"] = {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string", "enum": [*SECTIONS, *extra]},
            }
        if t == "batch":
            hints["exceptions"] = {
                "type": "object",
                "additionalProperties": {"type": "string", "minLength": 1},
            }
            hints["steps"]["items"] = {
                "type": "object",
                "properties": {
                    "operation": {"type": "string"},
                    "id": {"type": "string"},
                },
                "required": ["operation"],
            }
        if t == "plate":
            for key in (
                "length",
                "width",
                "thickness",
                "hole_diameter",
                "hole_margin",
                "corner_radius",
            ):
                hints[key] = {
                    "description": "Positive mm value or existing length parameter name",
                    "anyOf": [
                        {"type": "number", "exclusiveMinimum": 0},
                        {"type": "string"},
                    ],
                }
        params = {
            "type": "object",
            "description": "Action arguments. ? marks optional fields. Lengths in mm and angles in deg unless unit specified.",
        }
        if (
            mode == "full"
            or t in DESIGN_TOOLS
            or t in DATA_SPECS
            or t
            in (
                "batch",
                "plate",
                "knowledge",
                "task",
                "capabilities",
                "snapshot",
                "compare",
                "inspect",
            )
        ):
            params["properties"] = hints
        schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "action": {"type": "string", "enum": list(actions)},
                "params": params,
                "document_id": {
                    "type": "string",
                    "description": "Active id from fusion_status. Required on existing design writes.",
                },
            },
            "required": ["action"] if len(actions) > 1 else [],
        }
        if t == "batch" and mode != "full":
            params["properties"]["review"] = {
                "type": "object",
                "description": "Optional fusion_dfm inputs. Read group=review with detail=true for the schema.",
            }
        if t in ("dfm", "mechanics") or (t == "batch" and mode == "full"):
            review = (Mechanics if t == "mechanics" else Review).model_json_schema()
            schema["$defs"] = review.pop("$defs")
            if t != "batch":
                schema["properties"]["params"] = review
                schema["required"].append("params")
            else:
                params["properties"]["review"] = review
        if t in ENGINEERING_SPECS:
            params["properties"], defs = engineering_schema(t, fields)
            params["additionalProperties"] = False
            if defs:
                schema["$defs"] = defs
        if t == "plate":
            # Legacy clients may omit action to create a plate.
            schema["required"] = []
        if t in DATA_SPECS:
            params["additionalProperties"] = False
            if t == "save":
                schema["required"].append("document_id")
        options = OPTIONS.get(t, "")
        desc = (
            EXTRA.get(t, "Fusion " + t.replace("_", " ") + ".")
            + " Actions and params: "
            + SPECS[t]
            + (" Optional: " + options if options else "")
        )
        if mode == "standard":
            schema = _lean(schema)
            schema["properties"]["params"].pop("description", None)
            schema["properties"]["document_id"].pop("description", None)
            desc = desc.replace(" Actions and params: ", " ")
        out.append(mt.Tool(name="fusion_" + t, description=desc, inputSchema=schema))
    if mode == "compact":
        out.append(
            mt.Tool(
                name="fusion_call",
                description="Dispatch an operation from fusion_capabilities. Supply tool without fusion_ prefix.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "tool": {
                            "type": "string",
                            "enum": sorted(set(OPS) - {"native"}),
                        },
                        "action": {"type": "string"},
                        "params": {"type": "object"},
                        "document_id": {"type": "string"},
                    },
                    "required": ["tool", "action"],
                    "additionalProperties": False,
                },
            )
        )
    return out


def create(cfg):
    app = Server(
        "fusion-design",
        version=__version__,
        instructions="FormFusion for Autodesk Fusion. Use fusion_status then fusion_capabilities. Existing-design writes need document_id. Units mm/deg. ? marks optional params. Check geometry after changes. Read fusion_knowledge SKILL.md for workflow.",
    )
    engine = Engine(cfg)
    sessions = weakref.WeakKeyDictionary()
    tools = definitions(cfg.mode)

    @app.list_tools()
    async def list_tools():
        return tools

    @app.call_tool()
    async def call_tool(name, arguments):
        sid = sessions.setdefault(app.request_context.session, uuid.uuid4().hex)
        try:
            if name not in {t.name for t in tools}:
                raise ValueError("Tool unavailable in this mode")
            t = (
                arguments.pop("tool")
                if name == "fusion_call"
                else name.removeprefix("fusion_")
            )
            backend, data = await engine.invoke(t, arguments, sid)
            images = []
            if (
                t == "capabilities"
                and arguments.get("params", {}).get("detail")
                and set(arguments["params"]) & {"group", "tool"}
            ):
                for short, entry in data["operations"].items():
                    entry["schema"] = _full_schema(short)
            if t in ("compare", "visual_review"):
                images.extend(
                    mt.ImageContent(type="image", data=png, mimeType="image/png")
                    for png in data.pop("_images", [])
                )
            if isinstance(data, dict) and "png" in data:
                images.append(
                    mt.ImageContent(
                        type="image", data=data.pop("png"), mimeType="image/png"
                    )
                )
            failed = (
                t
                in (
                    "task",
                    "batch",
                    "robustness_test",
                    "skeleton",
                    "fastener",
                    "motion_sweep",
                    "visual_review",
                    "parameter_group",
                    "repair",
                )
                and isinstance(data, dict)
                and data.get("state") in ("failed", "partial", "unknown", "cancelled")
            )
            payload = {"ok": not failed, "backend": backend, "result": data}
        except Exception as exc:
            images = []
            payload = {
                "ok": False,
                "error": str(exc)[:1800],
                "type": type(exc).__name__,
                "outcome": "unknown"
                if isinstance(exc, UnknownOutcome)
                else "not_started"
                if isinstance(exc, NotStarted)
                else "rejected"
                if isinstance(exc, (Rejected, PermissionError))
                else "inspect_before_retry",
            }
        return mt.CallToolResult(
            isError=not payload["ok"],
            structuredContent=payload,
            content=[
                mt.TextContent(
                    type="text",
                    text=json.dumps(
                        payload,
                        ensure_ascii=False,
                        allow_nan=False,
                        separators=(",", ":"),
                    ),
                ),
                *images,
            ],
        )

    @app.list_resources()
    async def resources():
        return [
            mt.Resource(
                uri="fusion://knowledge/" + k,
                name=k,
                mimeType="application/json" if k.endswith(".json") else "text/markdown",
            )
            for k in sorted(entries())
        ]

    @app.read_resource()
    async def resource(uri):
        return read(str(uri).removeprefix("fusion://knowledge/"))

    @app.list_prompts()
    async def prompts():
        return [
            mt.Prompt(
                name="fusion_design",
                description="Plan and verify a Fusion operation",
                arguments=[mt.PromptArgument(name="request", required=True)],
            )
        ]

    @app.get_prompt()
    async def prompt(name, arguments):
        if name != "fusion_design":
            raise ValueError(name)
        return mt.GetPromptResult(
            messages=[
                mt.PromptMessage(
                    role="user",
                    content=mt.TextContent(
                        type="text",
                        text=read("SKILL.md") + "\n\n" + arguments["request"],
                    ),
                )
            ]
        )

    return app, engine
