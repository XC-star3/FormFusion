"""Single source of action contracts. ? identifies optional parameters."""

from math import isfinite
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

GROUPS = {
    "data": set("hubs projects folders files versions import save document".split()),
    "sketch": set(
        "parameters sketch sketch_geometry constraints dimensions construction".split()
    ),
    "solid": set(
        "plate feature modify hole thread boolean pattern transform split".split()
    ),
    "assembly": set("component occurrence joint motion interference".split()),
    "review": set(
        "dfm inspect history geometry measure properties analyze validate view capture snapshot compare appearance export".split()
    ),
    "system": set("status capabilities api_search knowledge batch task native".split()),
}
SECTIONS = (
    "parameters",
    "bodies",
    "components",
    "sketches",
    "timeline",
    "joints",
    "design_intent",
)

DATA_SPECS = {
    "hubs": "list ?page_start ?limit|get ?hub_id",
    "projects": "list ?hub_id ?page_start ?limit|search query ?hub_id ?page_start ?limit|get project_id ?hub_id",
    "folders": "list ?project_id ?hub_id ?folder_id ?page_start ?limit|get ?project_id ?hub_id ?folder_id",
    "files": "list ?folder_id ?project_id ?hub_id ?page_start ?limit|search query ?project_id ?folder_id ?page_start ?limit|get file_id|open file_id",
    "versions": "list file_id ?page_start ?limit|get file_id version_id",
    "import": "new path",
    "save": "save ?comment|save_as name ?folder_id ?project_id ?hub_id ?comment",
}

SPECS = {
    "status": "get",
    "capabilities": "list ?tool ?detail ?group",
    "knowledge": "list|read topic",
    "document": "list|new ?intent|activate target|open file_id|save ?name ?folder_id ?comment",
    **DATA_SPECS,
    "inspect": "summary ?sections|bodies|selection|timeline|licensing",
    "history": "list|undo|redo",
    "api_search": "search searchPattern ?apiCategory ?filter",
    "parameters": "list ?all|get name|set name value ?unit ?comment|create name value ?unit ?comment|update name value ?unit ?comment",
    "sketch": "list|create ?plane ?name|describe sketch",
    "sketch_geometry": "point sketch point|line sketch start end|rectangle sketch start end|circle sketch center radius|arc sketch start through end|spline sketch points|slot sketch start end width|polygon sketch center radius sides",
    "constraints": "|".join(
        a + " sketch entities"
        for a in "coincident horizontal vertical parallel perpendicular tangent concentric equal midpoint symmetric collinear fixed smooth".split()
    ),
    "dimensions": "|".join(
        a + " sketch entities text ?value ?driving ?orientation"
        for a in "distance angle radius diameter".split()
    ),
    "construction": "plane plane distance|axis start end|point point",
    "feature": "extrude sketch distance ?index ?negative|revolve sketch axis ?index ?angle|loft sections|sweep sketch path ?index|pipe path diameter",
    "modify": "fillet entities radius|chamfer entities distance|shell entities thickness|draft entities plane angle|thicken entities thickness|delete target confirm_name",
    "hole": "through points diameter|blind points diameter depth|counterbore points diameter outer recess ?depth|countersink points diameter outer angle ?depth",
    "thread": "create face internal standard designation class ?modeled ?right_handed",
    "boolean": "join target tools ?keep|cut target tools ?keep|intersect target tools ?keep",
    "pattern": "mirror entities plane|circular entities axis count ?angle|rectangular entities axis count spacing ?second_axis ?second_count ?second_spacing",
    "transform": "copy body ?destination|scale body factor ?center|move body offset|rotate body axis angle",
    "split": "body target tool|face target tool",
    "component": "list|create name ?offset|instance source ?offset|rename occurrence name",
    "occurrence": "get occurrence|ground occurrence grounded|position occurrence offset",
    "joint": "list|create first second kind ?point ?axis ?secondary|update joint kind ?axis ?secondary",
    "motion": "get joint ?channel|limits joint min max ?channel|set joint value ?channel",
    "interference": "check occurrences ?coincident",
    "measure": "distance entities|angle entities|length entities|area entities|volume entities",
    "geometry": "select body entity ?filter ?expected_count|faces body|edges body|vertices body",
    "properties": "get body",
    "dfm": "check process features ?profile|inspect process features ?profile",
    "validate": "check",
    "analyze": "summary",
    "appearance": "libraries|material body library name|appearance body library name|color body rgb",
    "view": "iso|front|top|left|right|back|bottom|fit|focus target|highlight entities",
    "capture": "get ?width ?height ?view",
    "export": "step path ?target|stl path ?target|3mf path ?target|f3d path ?target|dxf path sketch",
    "batch": "run steps ?parameters ?units ?version ?name ?background ?intent ?review|check steps ?parameters ?units ?version ?name ?background ?intent ?review",
    "task": "get task_id|cancel task_id|list",
    "snapshot": "take ?view ?width ?height ?measure|get snapshot_id ?sections",
    "compare": "diff before ?after|delta before ?after ?images ?sections",
    "plate": "create length width thickness ?hole_margin ?hole_diameter ?corner_radius ?name|verify body length width thickness ?hole_margin ?hole_diameter ?corner_radius",
    "native": "schema tool|read queryType ?arguments|create featureType object|update featureType modifications",
}
OPTIONS = {
    "sketch_geometry": "construction",
    "feature": "operation_type participants",
    "modify": "operation_type",
    "hole": "negative participants",
}
OPS = {
    k: {x.split()[0]: x.split()[1:] for x in line.split("|")}
    for k, line in SPECS.items()
}
READ = {
    "status",
    "capabilities",
    "inspect",
    "api_search",
    "measure",
    "geometry",
    "properties",
    "validate",
    "dfm",
    "analyze",
    "interference",
    "snapshot",
    "compare",
    "knowledge",
    "task",
}


def writes(t, a):
    return (
        t not in READ
        and a
        not in {
            "list",
            "get",
            "describe",
            "libraries",
            "read",
            "verify",
            "schema",
            "check",
            "search",
        }
        or t == "capture"
        and a == "get"
    )


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    document_id: str | None = None


def validate(t, a, p):
    if t not in OPS or a not in OPS[t]:
        raise ValueError(f"Unknown operation {t}.{a}")
    fields = OPS[t][a]
    missing = [
        k for k in fields if not k.startswith("?") and (k not in p or p[k] is None)
    ]
    if missing:
        raise ValueError("Missing: " + ", ".join(missing))
    allowed = {k.lstrip("?") for k in fields} | set(OPTIONS.get(t, "").split())
    if t not in DATA_SPECS and t not in {
        "native",
        "batch",
        "task",
        "knowledge",
        "capabilities",
        "status",
        "document",
        "snapshot",
        "compare",
        "dfm",
    }:
        allowed.add("component")
    if t in {
        "feature",
        "modify",
        "hole",
        "thread",
        "boolean",
        "pattern",
        "transform",
        "construction",
        "split",
        "joint",
    }:
        allowed.add("name")
    if set(p) - allowed:
        raise ValueError(f"Unknown fields {sorted(set(p) - allowed)}")
    if t in DATA_SPECS or t == "document" and a in ("open", "save"):
        for key, value in p.items():
            if key in ("page_start", "limit"):
                if type(value) is not int or (
                    value < 0 if key == "page_start" else not 1 <= value <= 100
                ):
                    raise ValueError("Use page_start >= 0 and limit 1–100")
            elif not isinstance(value, str) or not value.strip() or "\x00" in value:
                raise ValueError("Expected nonempty string for " + key)
        if t == "folders" or (t, a) in (("files", "list"), ("save", "save_as")):
            if ("folder_id" in p) == ("project_id" in p) or (
                "folder_id" in p and "hub_id" in p
            ):
                raise ValueError(
                    "Pass folder_id alone or project_id with optional hub_id"
                )
        if t == "files" and a == "search" and "folder_id" in p and "project_id" in p:
            raise ValueError("Search one folder or one project, not both")
    for k, v in p.items():
        if k in {
            "grounded",
            "negative",
            "all",
            "detail",
            "coincident",
            "right_handed",
            "modeled",
            "internal",
            "keep",
            "construction",
            "driving",
            "background",
            "images",
            "measure",
        } and not isinstance(v, bool):
            raise ValueError(k + " must be boolean")
        if k in {
            "entities",
            "occurrences",
            "tools",
            "points",
            "sections",
            "steps",
            "offset",
            "rgb",
            "participants",
        } and not (
            isinstance(v, list) and v or k == "entities" and isinstance(v, dict)
        ):
            raise ValueError(k + " requires a nonempty array or selector")
        if k in {"index", "expected_count", "sides"} and (
            type(v) is not int or v < (0 if k == "index" else 3 if k == "sides" else 1)
        ):
            raise ValueError("Invalid " + k)
        if isinstance(v, float) and not isfinite(v):
            raise ValueError("Non-finite value")
    if p.get("intent", "part") not in ("part", "hybrid", "assembly"):
        raise ValueError("Invalid design intent")
    if t == "parameters" and "value" in p:
        if type(p["value"]) not in (int, float, str) or not str(p["value"]).strip():
            raise ValueError("Use a number or Fusion expression")
        if "unit" in p and (not isinstance(p["unit"], str) or len(p["unit"]) > 50):
            raise ValueError("Invalid unit")
    if t == "batch" and "review" in p and not isinstance(p["review"], dict):
        raise ValueError("review must be an object")
    if t == "plate" and ("hole_diameter" in p) != ("hole_margin" in p):
        raise ValueError("Specify both hole_diameter and hole_margin")
    if (
        t == "pattern"
        and "second_axis" in p
        and not {"second_count", "second_spacing"} <= p.keys()
    ):
        raise ValueError("Incomplete second direction")
    if t == "motion" and p.get("channel", "rotation") not in ("rotation", "slide"):
        raise ValueError("Use rotation or slide")
    if t == "dimensions" and p.get("driving", True) is False and "value" in p:
        raise ValueError("Reference dimensions cannot drive values")
    if (
        t == "joint"
        and a != "list"
        and p["kind"]
        not in (
            "rigid",
            "revolute",
            "slider",
            "cylindrical",
            "pin_slot",
            "planar",
            "ball",
        )
    ):
        raise ValueError("Unknown joint type")
    if t == "export" and (
        not isinstance(p["path"], str) or not p["path"].lower().endswith("." + a)
    ):
        raise ValueError("Output extension must match the action")
    if t == "capabilities":
        if "tool" in p and (
            not isinstance(p["tool"], str)
            or p["tool"].removeprefix("fusion_") not in OPS
        ):
            raise ValueError("Unknown tool")
        if "group" in p and (
            not isinstance(p["group"], str) or p["group"] not in GROUPS or "tool" in p
        ):
            raise ValueError("Choose one tool or group: " + ", ".join(GROUPS))
    if t in ("inspect", "snapshot", "compare") and "sections" in p:
        keys = SECTIONS + (
            ("model_parameters", "measurements", "validation") if t != "inspect" else ()
        )
        if not all(isinstance(k, str) and k in keys for k in p["sections"]):
            raise ValueError("Unknown section. Choose from " + ", ".join(keys))
    if t == "snapshot" and (
        set(p) & {"width", "height"} and "view" not in p or p.get("view") == "fit"
    ):
        raise ValueError("Snapshot images require a named orientation")
    if t in ("capture", "snapshot"):
        for k in ("height", "width"):
            if k in p and (type(p[k]) is not int or not 32 <= p[k] <= 4096):
                raise ValueError("Capture size must be 32–4096")
        if p.get("view", "iso") not in (
            "iso",
            "front",
            "back",
            "left",
            "right",
            "top",
            "bottom",
            "fit",
        ):
            raise ValueError("Invalid view")
    if t in ("feature", "modify") and p.get("operation_type", "new") not in (
        "new",
        "join",
        "cut",
        "intersect",
    ):
        raise ValueError("Unknown feature operation")
    if t == "plate":
        for k in (
            "length",
            "width",
            "thickness",
            "hole_margin",
            "hole_diameter",
            "corner_radius",
        ):
            if k in p and (
                isinstance(p[k], bool) or isinstance(p[k], (int, float)) and p[k] <= 0
            ):
                raise ValueError("Plate sizes must be positive")
    if t == "document" and a == "save" and ("name" in p) != ("folder_id" in p):
        raise ValueError("First save requires both name and folder_id")
