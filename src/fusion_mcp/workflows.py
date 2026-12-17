import re

from .catalog import DATA_SPECS, OPS, validate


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
    for k, v in values.items():
        if not re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", k):
            raise ValueError("Invalid parameter: " + k)
        if isinstance(v, dict):
            args = dict(v, name=k)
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
            or t
            in (
                "document",
                "native",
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
            or a == "delete"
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
    if isinstance(x, bool):
        raise ValueError("Expected a length")
    m = re.fullmatch(r"\s*([+-]?(?:\d+\.?\d*|\.\d+))\s*(mm|cm|in|inch)?\s*", str(x))
    if not m:
        raise ValueError("Expected numeric length")
    return float(m[1]) * {None: 1, "mm": 1, "cm": 10, "in": 25.4, "inch": 25.4}[m[2]]
