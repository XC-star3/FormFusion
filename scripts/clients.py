"""Generate host-specific examples and merge only explicitly selected clients."""

import json
import os
import shutil
import sys
import uuid
from pathlib import Path

import json5
import tomlkit
from deploy import HOME, ROOT, SKILL, deploy, dump, read

USER = Path.home()
APP = Path(os.environ["APPDATA"])
CLIENTS = {
    "ClaudeCode": (
        "claude-code",
        USER / ".claude.json",
        "mcpServers",
        ".claude/skills",
    ),
    "ClaudeDesktop": (
        "claude-desktop",
        APP / "Claude/claude_desktop_config.json",
        "mcpServers",
        None,
    ),
    "Gemini": (
        "gemini-cli",
        USER / ".gemini/settings.json",
        "mcpServers",
        ".gemini/skills",
    ),
    "Codex": ("codex", USER / ".codex/config.toml", "mcp_servers", ".codex/skills"),
    "Cursor": ("cursor", USER / ".cursor/mcp.json", "mcpServers", ".cursor/skills"),
    "VSCode": ("vscode", APP / "Code/User/mcp.json", "servers", ".copilot/skills"),
    "OpenCode": (
        "opencode",
        USER / ".config/opencode/opencode.json",
        "mcp",
        ".config/opencode/skills",
    ),
    "Cline": (
        "cline",
        APP
        / "Code/User/globalStorage/saoudrizwan.claude-dev/settings/cline_mcp_settings.json",
        "mcpServers",
        None,
    ),
    "RooCode": (
        "roo-code",
        APP
        / "Code/User/globalStorage/rooveterinaryinc.roo-cline/settings/mcp_settings.json",
        "mcpServers",
        None,
    ),
    "CherryStudio": ("cherry-studio", None, "mcpServers", None),
    "Generic": ("generic", None, "mcpServers", None),
}


def config(name, python):
    if name == "OpenCode":
        return {
            "type": "local",
            "command": [python, "-m", "fusion_mcp"],
            "enabled": True,
        }
    item = {"command": python, "args": ["-m", "fusion_mcp"]}
    if name in ("ClaudeCode", "VSCode"):
        item["type"] = "stdio"
    return item


def generate(folder, python):
    for name, (sub, _, group, _) in CLIENTS.items():
        path = folder / sub / ("config.toml" if name == "Codex" else "mcp.json")
        data = {group: {"fusion": config(name, python)}}
        if name == "Codex":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(tomlkit.dumps(data), encoding="utf8")
        else:
            dump(path, data)


def change(name, remove=False):
    sub, path, group, skill = CLIENTS[name]
    if path is None:
        print("Manual import:", HOME / "templates" / sub / "mcp.json")
        return
    statepath = HOME / "clients.json"
    state = read(statepath)
    existing = state.get(name)
    if remove and not existing:
        return
    original = path.read_text("utf-8-sig") if path.exists() else ""
    toml = path.suffix == ".toml"
    data = (
        tomlkit.parse(original)
        if toml
        else json5.loads(original or "{}", allow_duplicate_keys=False)
    )
    servers = data.setdefault(group, {})
    item = config(name, str(Path(sys.executable).absolute()))
    if "fusion" in servers and (not existing or servers["fusion"] != existing["entry"]):
        raise SystemExit(f"Existing or edited fusion entry left untouched: {path}")
    if skill:
        dst = USER / skill / "fusion-design"
        deploy(SKILL, dst, remove)
    if remove:
        servers.pop("fusion", None)
        if not servers and not existing["had_group"]:
            data.pop(group, None)
        state.pop(name, None)
    else:
        state[name] = existing or {
            "entry": item,
            "had_group": group
            in (tomlkit.parse(original) if toml else json5.loads(original or "{}")),
        }
        state[name]["entry"] = item
        servers["fusion"] = item
    updated = (
        tomlkit.dumps(data)
        if toml
        else json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    )
    if original != updated and (not remove or path.exists()):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            backup = HOME / "backups" / name / (uuid.uuid4().hex + path.suffix)
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, backup)
        temp = path.with_name(path.name + "." + uuid.uuid4().hex)
        temp.write_text(updated, encoding="utf8")
        temp.replace(path)
    dump(statepath, state)
    print("Removed" if remove else "Configured", name)


if __name__ == "__main__":
    op = sys.argv[1]
    if op == "templates":
        generate(HOME / "templates", sys.executable)
    elif op == "source":
        generate(ROOT / "integrations", "<ABSOLUTE_VENV_PYTHON>")
    elif op in ("remove", "update"):
        for name in list(read(HOME / "clients.json")):
            change(name, op == "remove")
    elif op == "configure":
        for arg in sys.argv[2:]:
            for value in arg.split(","):
                change(next(k for k in CLIENTS if k.lower() == value.strip().lower()))
