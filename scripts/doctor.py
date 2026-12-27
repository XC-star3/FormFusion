import asyncio
import json
import sys
from importlib.metadata import version

from deploy import ADDIN

from fusion_mcp import __version__
from fusion_mcp.catalog import DATA_SPECS
from fusion_mcp.config import HOME, SKILL, settings
from fusion_mcp.engine import Engine
from fusion_mcp.server import definitions


def installed_version():
    manifest = ADDIN / "FusionDesignBridge.manifest"
    if not manifest.is_file():
        return None
    try:
        data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return "unknown"
    return (
        data.get("version")
        if isinstance(data, dict) and data.get("version")
        else "unknown"
    )


async def check():
    cfg = settings()
    installed = installed_version()
    print(
        "FormFusion server:", __version__, "Installed Bridge:", installed or "missing"
    )
    print(
        "Python",
        sys.version.split()[0],
        "MCP",
        version("mcp"),
        "tools",
        len(definitions(cfg.mode)),
    )
    print(
        "Add-in installed:",
        (ADDIN / "FusionDesignBridge.manifest").exists(),
        "Skill:",
        (SKILL / "SKILL.md").exists(),
    )
    print("Settings:", HOME / "config.toml")
    engine = Engine(cfg)
    try:
        status = await engine.status()
        print("Backend policy:", cfg.backend)
        if status["bridge"]:
            bridge = status["bridge"]
            running = bridge.get("bridge_version", "unknown")
            print("Running Bridge:", running)
            if installed not in (None, "unknown") and running != installed:
                print(
                    "Bridge version mismatch. Stop and start FusionDesignBridge, "
                    "close the Add-Ins dialog, then check again."
                )
            if running != __version__:
                print(
                    "Server and running Bridge versions differ. Check the installed add-in path:",
                    ADDIN,
                )
            if set(DATA_SPECS) - set(bridge["handlers"]):
                print(
                    "Desktop data handlers missing. Reload FusionDesignBridge in Scripts and Add-Ins."
                )
        for key in ("bridge", "native"):
            if status[key]:
                print(
                    key,
                    "connected",
                    status[key].get("version", status[key].get("server")),
                    len(status[key].get("handlers", status[key].get("tools", []))),
                )
            else:
                print(key, status["errors"].get(key, "disabled"))
        if status["errors"].get("bridge") == "Not started":
            print(
                "The Bridge request did not start. Close any modal dialog in Fusion and check again."
            )
        elif not status["bridge"] and not status["native"]:
            print("Offline. Open Fusion and enable an available backend.")
    finally:
        await engine.close()


if __name__ == "__main__":
    asyncio.run(check())
