"""FormFusion — MCP and engineering workflows for Autodesk Fusion."""

import tomllib
from importlib.metadata import version
from pathlib import Path

# Editable and archived source trees must not inherit another installed version.
_project = Path(__file__).resolve().parents[2] / "pyproject.toml"
__version__ = (
    tomllib.loads(_project.read_text("utf8"))["project"]["version"]
    if _project.is_file()
    and _project.parent / "src" == Path(__file__).resolve().parent.parent
    else version("fusion-design-mcp")
)
