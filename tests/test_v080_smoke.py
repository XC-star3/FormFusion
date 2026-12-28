import base64
import json
import math
import struct
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from mcp.types import CallToolResult, ImageContent

from tests.fusion import v080_smoke as smoke

DOC = "bridge:created:Mounting plate"
EXISTING = "bridge:existing:Existing document"
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR" + struct.pack(">II", 960, 600)
IMAGE = ImageContent(
    type="image", data=base64.b64encode(PNG).decode(), mimeType="image/png"
)
RESTORED = {"plate_length": 120, "plate_thickness": 8, "hole_diameter": 6}
HEALTH = {"healthy": True, "fully_constrained": True}


def plate_geometry(length=120, thickness=8, diameter=6):
    radius = diameter / 2
    # Area is the central rectangles plus the rounded corners, minus four discs.
    area = (length - 10) * 80 + 10 * 70 + math.pi * (25 - 4 * radius**2)
    body = {"token": "current-body-token", "volume_mm3": area * thickness}
    holes = [
        {
            "geometry": "Cylinder",
            "origin_mm": [x, y, thickness],
            "axis": [0, 0, -1],
            "radius_mm": radius,
            "area_mm2": math.pi * diameter * thickness,
        }
        for x in (length - 10, 10)
        for y in (70, 10)
    ]
    holes[0]["origin_mm"][0] -= 1e-8
    return body, holes


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("origin_mm", [10, 10, 8], "hole centers"),
        ("geometry", "Cone", "hole centers"),
        ("radius_mm", 2, "hole centers"),
        ("axis", [1, 0, 0], "hole axis"),
        ("area_mm2", 5, "span the plate thickness"),
    ],
)
def test_independent_hole_checks_catch_wrong_faces_even_when_volume_matches(
    field, value, message
):
    body, holes = plate_geometry()
    smoke.verify_geometry(body, holes, RESTORED, "initial")
    holes[0][field] = value
    with pytest.raises(RuntimeError, match=message):
        smoke.verify_geometry(body, holes, RESTORED, "initial")


def test_smoke_version_expectation_matches_addin_manifest():
    manifest = json.loads(
        (smoke.ROOT / "addin/FusionDesignBridge/FusionDesignBridge.manifest").read_text(
            encoding="utf-8-sig"
        )
    )
    assert manifest["version"] == smoke.BRIDGE_VERSION


class FakeFusion:
    def __init__(self, monkeypatch, tmp_path):
        original_root = smoke.ROOT
        fixture = Path("skills/fusion-design/examples/mounting-plate.json")
        (tmp_path / fixture).parent.mkdir(parents=True)
        (tmp_path / fixture).write_bytes((original_root / fixture).read_bytes())
        monkeypatch.setattr(smoke, "ROOT", tmp_path)
        monkeypatch.setattr(smoke, "client", self.client)
        self.opened = []
        self.calls = []
        self.parameters = RESTORED.copy()
        self.active = EXISTING
        self.built_document = DOC
        self.versions = [smoke.BRIDGE_VERSION] * 2
        self.server_versions = [smoke.BRIDGE_VERSION] * 2
        self.target_error = "Target changed. Inspect the active document."
        self.write_failure = None
        self.write_outcome = "inspect_before_retry"
        self.failed_write_applies = True
        self.expressions = {}
        self.intervening_parameters = {}
        self.intervening_expressions = {}
        self.changed_document = None
        self.focus_restore_errors = []

    @asynccontextmanager
    async def client(self, http=False):
        index = len(self.opened)
        self.opened.append(http)

        class Session:
            async def call_tool(session, name, args):
                return self.call(index, name.removeprefix("fusion_"), args)

        yield Session()

    def call(self, session, tool, args):
        action, params = args["action"], args["params"]
        doc = args.get("document_id")
        self.calls.append((session, tool, action, doc, params))

        def success(data=None, images=()):
            return CallToolResult(
                content=[{"type": "text", "text": "{}"}, *images],
                structuredContent={"ok": True, "result": data},
            )

        def failure(message, outcome="inspect_before_retry"):
            return CallToolResult(
                isError=True,
                content=[{"type": "text", "text": message}],
                structuredContent={"ok": False, "error": message, "outcome": outcome},
            )

        if tool == "status":
            return success(
                {
                    "server_version": self.server_versions[session],
                    "bridge": {
                        "bridge_version": self.versions[session],
                        "version": "2707.1.38",
                        "plate_recipe": 1,
                        "assembly_overview": 1,
                        "snapshot_summary": 1,
                        "handlers": ["visual_review"],
                    },
                    "document_id": self.active,
                }
            )
        if tool == "document" and action == "list":
            return success({"native": {}, "documents": [{"document_id": EXISTING}]})
        if tool == "batch":
            assert doc is None
            if not params:
                return failure("Missing: steps")
            assert params["strict"] is True
            if action == "check":
                if len(params["steps"]) == 2:
                    return success(
                        {
                            "valid": False,
                            "architecture": {
                                "blockers": [
                                    {
                                        "code": "review_multiple_solids",
                                        "step": "extra_solid",
                                    }
                                ]
                            },
                        }
                    )
                return success({"valid": True})
            self.active = self.built_document
            return success(
                {"state": "completed", "document_id": self.active, "validation": HEALTH}
            )
        if tool == "validate" and doc != DOC:
            return failure(self.target_error)
        assert doc == DOC
        if tool == "assembly_overview":
            return success({"document_id": DOC, "root_body_count": 1})
        if tool == "snapshot":
            return success({"document_id": DOC, "snapshot_id": "test-baseline"})
        if tool == "parameters":
            assert session == 1 and action == "set"
            name, value = params["name"], params["value"]
            if (name, value) == self.write_failure:
                if self.failed_write_applies:
                    self.parameters[name] = value
                self.parameters.update(self.intervening_parameters)
                self.expressions.update(self.intervening_expressions)
                self.active = self.changed_document or self.active
                if self.write_outcome == "disconnected":
                    raise ConnectionError("MCP session detached")
                return failure("Recompute failed", self.write_outcome)
            self.parameters[name] = value
            return success()
        if tool in ("inspect", "geometry"):
            body, faces = plate_geometry(
                self.parameters["plate_length"],
                self.parameters["plate_thickness"],
                self.parameters["hole_diameter"],
            )
            if tool == "geometry":
                assert params["body"] == body["token"]
                return success(faces)
            return success(
                {
                    "document_id": self.active,
                    "bodies": [body],
                    "parameters": [
                        {
                            "name": k,
                            "internal_value": v / 10,
                            "unit": "mm",
                            "expression": self.expressions.get(k, f"{v} mm"),
                        }
                        for k, v in self.parameters.items()
                    ],
                }
            )
        if tool == "validate":
            return success(HEALTH)
        if tool == "capture":
            return success(images=[IMAGE])
        if tool == "visual_review":
            assert params["focus"] == "current-body-token"
            return success(
                {
                    "state": "completed",
                    "error": None,
                    "restore_errors": self.focus_restore_errors,
                    "views": ["iso"],
                },
                images=[IMAGE],
            )
        if tool == "export":
            assert self.parameters == RESTORED
            path = Path(params["path"])
            path.write_bytes(b"export")
            return success({"path": str(path), "bytes": 6})
        raise AssertionError(f"Unexpected MCP call: {tool}.{action}")


async def test_smoke_uses_new_plate_and_restores_before_writing_artifacts(
    monkeypatch, tmp_path
):
    fusion = FakeFusion(monkeypatch, tmp_path)
    result = await smoke.smoke(use_http=True)
    assert fusion.opened == [False, True]
    assert result["document_id"] == DOC
    geometry = result["geometry"]
    assert geometry["original"] == geometry["restored"]
    assert max(x for x, _ in geometry["edited"]["hole_centers_mm"]) == 150
    assert set(result["exports"]) == {"step", "stl", "3mf", "f3d", "dxf"}
    assert (Path(result["output_dir"]) / result["focused_capture"]).read_bytes() == PNG


async def test_smoke_rejects_identical_feature_flags_on_old_bridge(
    monkeypatch, tmp_path
):
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.versions[1] = "0.7.9"
    with pytest.raises(RuntimeError, match=f"Expected Bridge {smoke.BRIDGE_VERSION}"):
        await smoke.smoke(use_http=True)
    assert [call[1] for call in fusion.calls] == ["status", "status"]


async def test_smoke_rejects_stale_mcp_on_current_bridge(monkeypatch, tmp_path):
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.server_versions[1] = "0.7.0"
    with pytest.raises(RuntimeError, match="Expected MCP server"):
        await smoke.smoke(use_http=True)
    assert [call[1] for call in fusion.calls] == ["status", "status"]


async def test_smoke_rejects_renamed_existing_document(monkeypatch, tmp_path):
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.built_document = "bridge:existing:Renamed"
    with pytest.raises(RuntimeError, match="new active Bridge document"):
        await smoke.smoke()
    assert not any(call[3] for call in fusion.calls)


async def test_smoke_requires_the_wrong_document_diagnostic(monkeypatch, tmp_path):
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.target_error = "Bridge disconnected. Inspect before retry."
    with pytest.raises(RuntimeError, match="did not report 'Target changed'"):
        await smoke.smoke()
    assert not any(call[1] == "parameters" for call in fusion.calls)


async def test_smoke_restores_after_parameter_recompute_fails(monkeypatch, tmp_path):
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.write_failure = ("plate_thickness", 10)
    with pytest.raises(RuntimeError, match="Recompute failed"):
        await smoke.smoke()
    assert fusion.parameters == RESTORED
    assert not any(
        call[1] in ("capture", "export", "visual_review") for call in fusion.calls
    )


async def test_smoke_rejects_visual_review_restore_errors(monkeypatch, tmp_path):
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.focus_restore_errors = ["Camera restore failed"]
    with pytest.raises(RuntimeError, match="Camera restore failed"):
        await smoke.smoke()
    assert fusion.parameters == RESTORED
    assert not any(call[1] == "export" for call in fusion.calls)


@pytest.mark.parametrize("outcome", ["unknown", "disconnected"])
async def test_smoke_reads_back_unknown_edit_before_restoring(
    monkeypatch, tmp_path, outcome
):
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.write_failure = ("plate_thickness", 10)
    fusion.write_outcome = outcome
    with pytest.raises(
        smoke.UnconfirmedParameterWrite, match="Unconfirmed write to plate_thickness"
    ):
        await smoke.smoke()
    assert fusion.parameters == RESTORED
    relevant = [
        (tool, params.get("name"), params.get("value"))
        for _, tool, _, _, params in fusion.calls
        if tool == "parameters"
        or (tool == "inspect" and params["sections"] == ["parameters"])
    ]
    assert relevant == [
        ("inspect", None, None),
        ("parameters", "plate_length", 160),
        ("parameters", "plate_thickness", 10),
        ("inspect", None, None),
        ("parameters", "plate_thickness", 8),
        ("inspect", None, None),
        ("parameters", "plate_length", 120),
    ]


async def test_smoke_stops_if_unconfirmed_edit_may_still_complete(
    monkeypatch, tmp_path
):
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.write_failure = ("plate_thickness", 10)
    fusion.write_outcome = "unknown"
    fusion.failed_write_applies = False
    with pytest.raises(
        RuntimeError, match="unconfirmed write to plate_thickness may still complete"
    ):
        await smoke.smoke()
    assert fusion.parameters == dict(RESTORED, plate_length=160)
    assert fusion.calls[-1][1] == "inspect"


@pytest.mark.parametrize(
    ("intervention", "message"),
    [
        (
            {"intervening_parameters": {"plate_length": 170}},
            "Unexpected value or expression for plate_length",
        ),
        (
            {"intervening_expressions": {"plate_length": "2 * 80 mm"}},
            "Unexpected value or expression for plate_length",
        ),
        ({"changed_document": EXISTING}, "Active document changed"),
        (
            {"intervening_parameters": {"custom_width": 120}},
            "User parameters were added or removed",
        ),
    ],
)
async def test_smoke_preserves_external_changes_during_recovery(
    monkeypatch, tmp_path, intervention, message
):
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.write_failure = ("plate_thickness", 10)
    fusion.write_outcome = "unknown"
    for attr, value in intervention.items():
        setattr(fusion, attr, value)
    with pytest.raises(RuntimeError, match=message):
        await smoke.smoke()
    assert [call[4]["value"] for call in fusion.calls if call[1] == "parameters"] == [
        160,
        10,
    ]
    assert fusion.parameters["plate_thickness"] == 10


async def test_smoke_does_not_replay_an_unconfirmed_restore(monkeypatch, tmp_path):
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.write_failure = ("hole_diameter", 6)
    fusion.write_outcome = "unknown"
    with pytest.raises(
        smoke.UnconfirmedParameterWrite, match="Unconfirmed write to hole_diameter"
    ):
        await smoke.smoke()
    assert [call[4]["value"] for call in fusion.calls if call[1] == "parameters"] == [
        160,
        10,
        8,
        6,
    ]


def test_output_collision_stops_before_modeling(monkeypatch, tmp_path):
    target = tmp_path / "report.json"
    target.write_text("keep this")
    monkeypatch.setattr(sys, "argv", ["v080_smoke.py", "--output", str(target)])
    fusion = FakeFusion(monkeypatch, tmp_path)
    with pytest.raises(SystemExit) as exc:
        smoke.main()
    assert exc.value.code == 2
    assert fusion.calls == []
    assert target.read_text() == "keep this"


def test_output_writes_report_with_artifact_location(monkeypatch, tmp_path, capsys):
    target = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["v080_smoke.py", "--output", str(target)])
    FakeFusion(monkeypatch, tmp_path)
    smoke.main()
    report = json.loads(target.read_text())
    assert json.loads(capsys.readouterr().out) == report
    assert (Path(report["output_dir"]) / report["focused_capture"]).is_file()


def test_failed_smoke_removes_empty_report(monkeypatch, tmp_path):
    target = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["v080_smoke.py", "--output", str(target)])
    fusion = FakeFusion(monkeypatch, tmp_path)
    fusion.versions[0] = "0.7.9"
    with pytest.raises(RuntimeError, match="Expected Bridge"):
        smoke.main()
    assert not target.exists()
