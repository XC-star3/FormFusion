import ast
import json
import re

import jsonschema

from fusion_mcp.catalog import OPS, validate
from fusion_mcp.config import ROOT
from fusion_mcp.server import definitions


def test_documented_examples():
    readme = (ROOT / "README.md").read_text("utf8")
    tools = {x.name: x for x in definitions("standard")}
    for block in re.findall(r"```json\n(.*?)\n```", readme, re.S):
        row = json.loads(block)
        if "arguments" in row:
            args = row["arguments"]
            jsonschema.validate(args, tools[row["name"]].inputSchema)
            validate(
                row["name"].removeprefix("fusion_"),
                args["action"],
                args.get("params", {}),
            )
    index = (ROOT / "docs/tools.md").read_text("utf8")
    assert {x for x in re.findall(r"^### fusion_(\w+)$", index, re.M)} == set(OPS)


def test_local_document_links():
    for file in [
        *ROOT.glob("*.md"),
        *(ROOT / "docs").glob("*.md"),
        *(ROOT / "skills/fusion-design").rglob("*.md"),
    ]:
        for link in re.findall(r"\]\(([^)]+)\)", file.read_text("utf8")):
            if "://" in link:
                continue
            name, _, fragment = link.partition("#")
            target = file.parent / name if name else file
            assert target.exists(), (file, link)
            if fragment:
                source = re.sub(r"```.*?```", "", target.read_text("utf8"), flags=re.S)
                headings = re.findall(r"^#{1,6} +(.+)$", source, re.M)
                anchors = {
                    re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
                    for title in headings
                }
                anchors.update(re.findall(r'<a id="([^"]+)">', source))
                assert fragment in anchors, (file, link)


def test_addin_capability_table():
    base = ROOT / "addin/FusionDesignBridge"
    actions = json.loads((base / "actions.json").read_text())
    bindings = ast.parse((base / "dispatcher.py").read_text(encoding="utf8"))
    handlers = next(
        node.value
        for node in bindings.body
        if isinstance(node, ast.Assign) and node.targets[0].id == "HANDLERS"
    )
    assert {k.value for k in handlers.keys} == set(actions)
    for tool, actual in actions.items():
        assert set(actual) == set(OPS[tool]) - (
            {"timeline", "licensing"} if tool == "inspect" else set()
        )


def test_source_distribution_has_no_vendor_credentials():
    for f in (ROOT / "integrations").rglob("*.json"):
        data = json.loads(f.read_text(encoding="utf8"))
        assert "Bearer " not in str(data)
        assert not any(x in str(data) for x in ("C:\\Users\\", "C:/Users/"))
    assert not (ROOT / "src/fusion_mcp/cli").exists()
