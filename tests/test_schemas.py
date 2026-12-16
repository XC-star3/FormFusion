"""Optional contract checks against the installed Autodesk resources."""

import json
import os
from pathlib import Path

import pytest
from mcp.types import Tool

from fusion_mcp.backends import supports, translate


@pytest.mark.parametrize(
    "tool,action,params",
    [
        ("inspect", "bodies", {}),
        ("capture", "get", {"width": 640, "height": 480}),
        ("parameters", "create", {"name": "L", "value": 2}),
        ("parameters", "update", {"name": "L", "value": 3}),
        ("modify", "chamfer", {"entities": [10], "distance": 1}),
        ("modify", "fillet", {"entities": [2], "radius": 1}),
        ("sketch", "create", {"plane": "XY"}),
        ("feature", "extrude", {"sketch": 12, "distance": 2}),
        ("document", "open", {"file_id": "sample"}),
        ("projects", "list", {}),
        ("files", "search", {"query": "test", "project_id": "sample"}),
        ("files", "open", {"file_id": "sample"}),
        ("modify", "delete", {"target": "A", "confirm_name": "A"}),
    ],
)
def test_autodesk_schema(tool, action, params):
    op, args = translate(tool, action, params)
    files = list(
        (Path(os.getenv("LOCALAPPDATA", ".")) / "Autodesk/webdeploy/production").glob(
            "*/Services/Plugins/Server/NaFusionMCP/Resources/MCP/Schema/"
            + op.title()
            + "Schema.json"
        )
    )
    if not files:
        pytest.skip("Fusion schemas not installed")
    schema = json.loads(files[0].read_text(encoding="utf8"))
    assert supports(Tool(name=op, inputSchema=schema), args)
