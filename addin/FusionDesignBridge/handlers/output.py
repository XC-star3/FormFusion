import base64
import os
import tempfile
from pathlib import Path

import adsk.core as c

from ..services.references import require, unique
from ..timing import measure


def view(ctx, a, p):
    v = ctx.app.activeViewport
    if a == "highlight":
        items = ctx.entities(p["entities"])
        sel = ctx.app.userInterface.activeSelections
        sel.clear()
        for i in items:
            sel.add(i)
    elif a == "fit":
        v.fit()
    else:
        camera = v.camera
        camera.isSmoothTransition = False
        if a == "focus":
            b = (
                ctx.occ(p["target"])
                if ":" in p["target"]
                and any(o.fullPathName == p["target"] for o in ctx.root.allOccurrences)
                else ctx.resolve(p["target"])
            ).boundingBox
            m = b.minPoint
            diagonal = m.vectorTo(b.maxPoint)
            diagonal.scaleBy(0.5)
            m.translateBy(diagonal)
            delta = camera.target.vectorTo(m)
            eye = camera.eye
            eye.translateBy(delta)
            camera.eye = eye
            camera.target = m
            camera.viewExtents = max(0.01, diagonal.length**2 * 5)
        else:
            camera.viewOrientation = getattr(
                c.ViewOrientations,
                {
                    "iso": "IsoTopRight",
                    "front": "Front",
                    "top": "Top",
                    "left": "Left",
                    "right": "Right",
                    "back": "Back",
                    "bottom": "Bottom",
                }[a]
                + "ViewOrientation",
            )
            camera.isFitView = True
        v.camera = camera
    v.refresh()
    return {"view": a}


def capture(ctx, a, p):
    if p.get("view"):
        view(ctx, p["view"], p)
    w, h = [int(p.get(k, v)) for k, v in (("width", 1200), ("height", 900))]
    require(32 <= min(w, h) and max(w, h) <= 4096, "Invalid size")
    with measure("capture_ms"), tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "viewport.png"
        require(
            ctx.app.activeViewport.saveAsImageFile(str(path), w, h), "Capture failed"
        )
        return {
            "png": base64.b64encode(path.read_bytes()).decode("ascii"),
            "width": w,
            "height": h,
        }


def export(ctx, a, p):
    raw = p["path"]
    require(
        not raw.startswith(("//", "\\\\")) and Path(raw).is_absolute(),
        "Use a local absolute path",
    )
    path = Path(raw).resolve()
    require(
        path.suffix.lower() == "." + a and not path.exists() and path.parent.is_dir(),
        "Expected a new file with matching extension in an existing directory",
    )
    manager = ctx.d.exportManager
    obj = ctx.resolve(p["target"]) if p.get("target") else ctx.comp
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        src = Path(temp) / path.name
        if a == "dxf":
            options = manager.createDXFSketchExportOptions(
                str(src), ctx.resolve(p["sketch"])
            )
        elif a in ("stl", "3mf"):
            options = getattr(
                manager,
                {"stl": "createSTLExportOptions", "3mf": "createC3MFExportOptions"}[a],
            )(obj, str(src))
        elif a == "step":
            options = manager.createSTEPExportOptions(str(src), obj)
        else:
            options = manager.createFusionArchiveExportOptions(str(src), obj)
        require(manager.execute(options) and src.stat().st_size, "Empty export")
        if os.name == "nt":
            os.rename(src, path)
        else:
            os.link(src, path)
    return {"path": str(path), "bytes": path.stat().st_size}


def appearance(ctx, a, p):
    libs = ctx.app.materialLibraries
    if a == "libraries":
        return [x.name for x in libs]
    b = ctx.resolve(p["body"])
    if a == "color":
        rgb = p["rgb"]
        require(
            len(rgb) == 3 and all(type(v) is int and 0 <= v <= 255 for v in rgb),
            "Expected RGB bytes",
        )
        ap = ctx.d.appearances.addByCopy(
            b.appearance, "FusionDesign_" + "_".join(map(str, rgb))
        )
        prop = next(
            (x for x in ap.appearanceProperties if c.ColorProperty.cast(x)), None
        )
        require(prop, "No color channel")
        prop.value = c.Color.create(*rgb, 255)
        b.appearance = ap
    else:
        lib = unique([x for x in libs if x.name == p["library"]])
        attr = {"material": "materials", "appearance": "appearances"}[a]
        setattr(
            b, a, require(getattr(lib, attr).itemByName(p["name"]), "Not in library")
        )
    return {"material": b.material.name, "appearance": b.appearance.name}
