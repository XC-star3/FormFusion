import math
import re

import adsk.core as c
import adsk.fusion as f


def require(ok, message):
    if not ok:
        raise ValueError(message)
    return ok


def expr(v, unit="mm"):
    if isinstance(v, bool):
        raise ValueError("Boolean is not a dimension")
    s = str(v).strip()
    if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", s):
        require(math.isfinite(float(s)), "Non-finite quantity")
        return (s + " " + unit).strip()
    require(
        0 < len(s) < 512 and not any(ch in s for ch in "\r\n;{}"), "Invalid expression"
    )
    return s


def val(v, unit="mm"):
    return c.ValueInput.createByString(expr(v, unit))


def col(xs):
    a = c.ObjectCollection.create()
    for x in xs:
        require(a.add(x), "Invalid collection item")
    return a


def xyz(p):
    return [round(n * 10, 7) for n in p.asArray()]


def ref(obj):
    return {
        "name": getattr(obj, "name", ""),
        "token": getattr(obj, "entityToken", None),
        "type": obj.objectType.split("::")[-1],
    }


def result(obj, p):
    require(obj, "Fusion did not create the requested entity")
    if p.get("name"):
        obj.name = p["name"]
    out = ref(obj)
    if hasattr(obj, "bodies"):
        out["bodies"] = [ref(b) for b in obj.bodies]
    if hasattr(obj, "healthState"):
        out.update(health=obj.healthState, message=obj.errorOrWarningMessage)
    return out


def unique(xs):
    require(
        len(xs) == 1,
        f"Expected one matching entity, got {len(xs)}. Re-inspect the design.",
    )
    return xs[0]


class Context:
    def __init__(self, app, component=None):
        self.app = app
        self.d = require(
            f.Design.cast(app.activeProduct), "Activate a Fusion Design document"
        )
        self.root = self.d.rootComponent
        self.comp = self.root
        if component:
            self.comp = self.occ(component).component

    def occ(self, name):
        return unique(
            [
                o
                for o in self.root.allOccurrences
                if name in (o.fullPathName, o.entityToken)
            ]
        )

    def cm(self, x):
        s = expr(x)
        u = self.d.unitsManager
        require(u.isValidExpression(s, "mm"), "Invalid length: " + s)
        return u.evaluateExpression(s, "mm")

    def point(self, p):
        require(len(p) in (2, 3), "Expected [x,y] or [x,y,z]")
        return c.Point3D.create(*(self.cm(n) for n in [*p, 0][:3]))

    def resolve(self, key):
        if isinstance(key, dict):
            if "entity" in key:
                return unique(self.select(key))
            key = key["token"]
        require(
            isinstance(key, str) and key, "Expected Bridge entityToken or unique name"
        )
        base = self.comp
        origins = {
            "X": base.xConstructionAxis,
            "Y": base.yConstructionAxis,
            "Z": base.zConstructionAxis,
            "XY": base.xYConstructionPlane,
            "XZ": base.xZConstructionPlane,
            "YZ": base.yZConstructionPlane,
            "origin": base.originConstructionPoint,
        }
        if key in origins:
            return origins[key]
        if len(key) > 20:
            try:
                found = self.d.findEntityByToken(key)
            except RuntimeError:
                found = []
            if found:
                return unique(found)
        found = [
            x
            for group in (
                base.bRepBodies,
                base.sketches,
                base.features,
                base.constructionPlanes,
                base.constructionAxes,
                base.constructionPoints,
                self.root.asBuiltJoints,
                self.root.joints,
            )
            for x in group
            if x.name == key
        ]
        return unique(found)

    def entities(self, keys):
        if isinstance(keys, dict) and "entity" in keys:
            return self.select(keys)
        return [self.resolve(k) for k in keys]

    def select(self, p):
        body = self.resolve(p["body"])
        items = {"edge": body.edges, "face": body.faces, "vertex": body.vertices}[
            p["entity"]
        ]
        q = p.get("filter", {})
        require(
            set(q)
            <= set(
                "geometry parallel_to normal length radius area_mm2 near adjacent".split()
            ),
            "Unknown selector filter",
        )
        found = []
        for e in items:
            g = getattr(e, "geometry", None)
            kind = (
                g.objectType.split("::")[-1].lower().removesuffix("3d")
                if g
                else "point"
            )
            if "geometry" in q and q["geometry"].lower() != kind:
                continue
            if "length" in q and abs(e.length - self.cm(q["length"])) > 1e-5:
                continue
            if "area_mm2" in q and abs(e.area * 100 - q["area_mm2"]) > 1e-4:
                continue
            if "radius" in q and (
                not hasattr(g, "radius") or abs(g.radius - self.cm(q["radius"])) > 1e-5
            ):
                continue
            if "parallel_to" in q:
                if not hasattr(g, "direction"):
                    continue
                vector = g.direction
                if (
                    not vector.normalize()
                    or abs(vector.asArray()[{"X": 0, "Y": 1, "Z": 2}[q["parallel_to"]]])
                    < 0.999999
                ):
                    continue
            if "normal" in q:
                ok, n = e.evaluator.getNormalAtPoint(e.pointOnFace)
                target = c.Vector3D.create(*q["normal"])
                if (
                    not ok
                    or not target.normalize()
                    or not n.normalize()
                    or n.dotProduct(target) < 0.999999
                ):
                    continue
            if (
                "near" in q
                and self.app.measureManager.measureMinimumDistance(
                    e, self.point(q["near"])
                ).value
                > 1e-5
            ):
                continue
            if "adjacent" in q and self.resolve(q["adjacent"]) not in list(
                e.faces if p["entity"] == "edge" else e.edges
            ):
                continue
            found.append(e)
        if len(found) != p.get("expected_count", 1):
            raise ValueError(
                f"Selection mismatch ({len(found)}), candidates: {[ref(e) for e in found[:12]]}"
            )
        return found
