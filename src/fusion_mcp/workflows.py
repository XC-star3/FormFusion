import math
import re
from graphlib import CycleError, TopologicalSorter

from .catalog import DATA_SPECS, DESIGN_TOOLS, ENGINEERING_SPECS, OPS, validate


def parameter_units(tool, action, params):
    """Bridge updates otherwise interpret a number in the existing display unit."""
    if (
        tool != "parameters"
        or action not in ("set", "update")
        or not params.get("unit")
    ):
        return params
    value = params["value"]
    if (
        type(value) in (int, float)
        or isinstance(value, str)
        and re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", value.strip())
    ):
        return dict(params, value=f"{value} {params['unit']}")
    return params


def ordered_parameters(values):
    """Only declared names form graph edges. Fusion remains the expression evaluator."""
    graph = TopologicalSorter()
    for key, v in values.items():
        if not re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", key):
            raise ValueError("Invalid parameter: " + key)
        value = v.get("value") if isinstance(v, dict) else v
        if type(value) not in (str, int, float) or not str(value).strip():
            raise ValueError("Expected number or expression for " + key)
        tokens = re.findall(r"\b[A-Za-z_]\w*\b(?!\s*\()", str(value))
        graph.add(key, *(name for name in dict.fromkeys(tokens) if name in values))
    try:
        return list(graph.static_order())
    except CycleError as exc:
        raise ValueError(
            "Circular parameter dependency: " + " -> ".join(exc.args[1])
        ) from None


def literal_lengths(params):
    values = {}
    for name, item in params.get("parameters", {}).items():
        spec = item if isinstance(item, dict) else {"value": item}
        unit = spec.get("unit", params.get("units", "mm"))
        if unit not in ("mm", "cm", "in", "inch"):
            continue
        value = spec["value"]
        try:
            if type(value) in (int, float):
                value = (
                    float(value) * {"mm": 1, "cm": 10, "in": 25.4, "inch": 25.4}[unit]
                )
            elif re.fullmatch(r"\s*[+-]?(?:\d+\.?\d*|\.\d+)\s*", str(value)):
                value = f"{value} {unit}"
            values[name] = mm(value)
        except ValueError:
            continue
    return values


def compile_batch(p):
    if p.get("version", "1.0") != "1.0":
        raise ValueError("Expected version 1.0")
    unit = p.get("units", "mm")
    if unit not in ("mm", "cm", "in"):
        raise ValueError("Batch parameter units: mm, cm, in")
    values = p.get("parameters", {})
    if (
        not isinstance(values, dict)
        or len(values) > 100
        or not 1 <= len(p["steps"]) <= 100
    ):
        raise ValueError("Expected 1–100 steps and at most 100 parameters")
    steps = []
    for k in ordered_parameters(values):
        v = values[k]
        if isinstance(v, dict):
            args = dict(v, name=k)
            args.setdefault("unit", unit)
        else:
            args = {"name": k, "value": v, "unit": unit}
        validate("parameters", "set", args)
        steps.append(("$" + k, "parameters", "set", args))
    ids = set()

    def resolve(v):
        if isinstance(v, str) and v.startswith("$"):
            if v[1:] not in values:
                raise ValueError("Undefined parameter " + v)
            return v[1:]
        if isinstance(v, str) and v.startswith("@"):
            if v[1:].split(".")[0] not in ids:
                raise ValueError("Unknown previous step: " + v)
        if isinstance(v, list):
            return [resolve(x) for x in v]
        if isinstance(v, dict):
            return {k: resolve(x) for k, x in v.items()}
        return v

    for index, step in enumerate(p["steps"]):
        if not isinstance(step, dict):
            raise ValueError("Each step must be an object")
        row = dict(step)
        key = row.pop("id", "step" + str(index + 1))
        if key in ids or not re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", key):
            raise ValueError("Duplicate or invalid step id")
        op = row.pop("operation", None)
        if not isinstance(op, str):
            raise ValueError("Every step requires operation")
        if op == "create_plate":
            op = "plate.create"
        t, _, a = op.removeprefix("fusion_").partition(".")
        if (
            t not in OPS
            or t in DATA_SPECS
            or t in DESIGN_TOOLS
            or t in ENGINEERING_SPECS
            or t
            in (
                "document",
                "native",
                "mechanics",
                "dfm",
                "batch",
                "task",
                "snapshot",
                "compare",
                "status",
                "capabilities",
                "knowledge",
                "api_search",
                "capture",
                "history",
            )
            or a in ("delete", "verify")
        ):
            raise ValueError("Not a batch operation: " + op)
        if t == "inspect" and "sections" in row:
            raise ValueError("Use sections with standalone fusion_inspect")
        if t == "inspect" and a in ("timeline", "licensing"):
            raise ValueError("This query is native-only")
        args = resolve(row)
        validate(t, a, args)
        steps.append((key, t, a, args))
        ids.add(key)
    return steps


def substitute(v, results):
    if isinstance(v, list):
        return [substitute(i, results) for i in v]
    if isinstance(v, dict):
        return {k: substitute(i, results) for k, i in v.items()}
    if not isinstance(v, str) or not v.startswith("@"):
        return v
    parts = v[1:].split(".")
    item = results[parts.pop(0)]
    for part in parts:
        item = item[int(part)] if isinstance(item, list) else item[part]
    return item


def diff(before, after):
    if before["document_id"] != after["document_id"]:
        raise ValueError("Cannot compare unrelated documents")
    changes = {}
    for key in ("parameters", "bodies", "sketches", "components", "timeline", "joints"):

        def clean(data, key=key):
            return [
                {k: v for k, v in item.items() if k != "token"}
                for item in data.get(key, [])
            ]

        a, b = clean(before), clean(after)
        if a != b:
            changes[key] = {"before": a, "after": b}
    return changes


def mm(x):
    if type(x) in (int, float) and math.isfinite(x):
        return float(x)
    if isinstance(x, bool):
        raise ValueError("Expected a length")
    m = re.fullmatch(r"\s*([+-]?(?:\d+\.?\d*|\.\d+))\s*(mm|cm|in|inch)?\s*", str(x))
    if not m:
        raise ValueError("Expected numeric length")
    length = float(m[1]) * {None: 1, "mm": 1, "cm": 10, "in": 25.4, "inch": 25.4}[m[2]]
    if not math.isfinite(length):
        raise ValueError("Non-finite length")
    return length
