"""Read-only Fusion SDK doubles for the paired overview workload."""

import json
import sys
from pathlib import Path
from types import ModuleType
from types import SimpleNamespace as NS

DOCUMENT = "bridge:demo:Fixture"


class Items(list):
    @property
    def count(self):
        return len(self)


def occurrence(i):
    part = NS(name=f"Plate {i:03d}", partNumber=f"P-{i:03d}", bRepBodies=Items([None]))
    return NS(
        component=part,
        fullPathName=f"Module {i // 10}:1+Plate:{i}",
        entityToken=f"occ-{i}",
        isGrounded=i == 0,
        isReferencedComponent=i % 3 == 1,
        isGroundToParent=i > 0,
        transform2=NS(translation=NS(asArray=lambda: [float(i), 0, 0])),
    )


def install(bridge):
    """Load real inspection handlers in an isolated benchmark child only."""
    sys.path.append(str(Path(__file__).resolve().parents[2]))
    sdk = ModuleType("adsk")
    sdk.core, sdk.fusion = ModuleType("adsk.core"), ModuleType("adsk.fusion")
    for module in (sdk, sdk.core, sdk.fusion):
        sys.modules[module.__name__] = module
    from addin.FusionDesignBridge import timing
    from addin.FusionDesignBridge.handlers import inspection

    manifest = Path(timing.__file__).with_name("FusionDesignBridge.manifest")
    bridge_version = json.loads(manifest.read_text("utf-8-sig"))["version"]
    root = NS(
        name="Fixture",
        allOccurrences=Items(occurrence(i) for i in range(120)),
        bRepBodies=Items(),
        sketches=[],
        joints=[],
        asBuiltJoints=[
            NS(
                name=f"Axis {i:02d}",
                entityToken=f"j-{i}",
                objectType="fusion::AsBuiltJoint",
                jointMotion=NS(jointType=1),
            )
            for i in range(12)
        ],
    )
    timeline = Items(
        NS(name=f"Feature {i}", isGroup=False, healthState=0, errorOrWarningMessage="")
        for i in range(240)
    )

    def parameter(name):
        return NS(
            name=name, unit="mm", value=0.2, expression="2 mm", dependentParameters=[]
        )

    users = [parameter(f"Wall{i}") for i in range(12)]
    models = [parameter(f"d{i}") for i in range(24)]
    ctx = NS(
        root=root,
        comp=root,
        d=NS(
            timeline=timeline,
            allComponents=[root],
            userParameters=users,
            allParameters=users + models,
            designIntent=1,
        ),
        app=NS(activeDocument=NS(name="Fixture", creationId="demo")),
    )
    handlers = {
        "inspect": inspection.inspect,
        "validate": inspection.validate,
        "analyze": inspection.analyze,
    }

    async def call(tool, action, params, doc=None):
        timing.totals.clear()
        if tool == "status":
            result = dict(
                document_id=DOCUMENT,
                version="SDK fixture",
                bridge_version=bridge_version,
                assembly_overview=1,
                snapshot_summary=1,
                handlers=list(handlers),
            )
        else:
            if doc != DOCUMENT or tool not in handlers:
                raise ValueError("Unexpected request in assembly fixture")
            result = handlers[tool](ctx, action, params)
        bridge.observe(dict(timing.totals))
        return result

    bridge.call = call
