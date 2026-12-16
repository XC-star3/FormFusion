import asyncio
import sys
from importlib.metadata import version

from deploy import ADDIN

from fusion_mcp.catalog import DATA_SPECS
from fusion_mcp.config import HOME, SKILL, settings
from fusion_mcp.engine import Engine
from fusion_mcp.server import definitions


async def check():
    cfg = settings()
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
            print("Bridge version:", bridge.get("bridge_version", "unknown"))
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
        if not status["bridge"] and not status["native"]:
            print("Offline. Open Fusion and enable an available backend.")
    finally:
        await engine.close()


if __name__ == "__main__":
    asyncio.run(check())
