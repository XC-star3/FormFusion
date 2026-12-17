import json
import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

PKG = Path(__file__).resolve().parent
ROOT = PKG.parents[1]
HOME = Path(os.environ.get("FUSION_MCP_HOME", Path.home() / ".fusion-design"))
SKILL = PKG / "skill" if (PKG / "skill").is_dir() else ROOT / "skills/fusion-design"


class Settings(BaseModel):
    backend: Literal["auto", "native", "bridge"] = "auto"
    transport: Literal["stdio", "http"] = "stdio"
    mode: Literal["compact", "standard", "full"] = "standard"
    native_port: int = 27182
    bridge_port: int = 27184
    http_port: int = 27183
    segment_size: int = Field(6, ge=1, le=8)
    timeout: float = Field(45, gt=0, le=600)

    @model_validator(mode="after")
    def ports(self):
        ports = {self.native_port, self.bridge_port, self.http_port}
        if len(ports) != 3 or not all(0 < p < 65536 for p in ports):
            raise ValueError("Use three distinct valid ports")
        return self


def settings():
    path = HOME / "config.toml"
    if not path.exists():
        path = (
            PKG / "default.toml"
            if (PKG / "default.toml").exists()
            else ROOT / "config/default.toml"
        )
    data = tomllib.loads(path.read_text("utf-8-sig")) if path.exists() else {}
    return Settings(
        **{
            k: os.getenv("FUSION_" + k.upper(), data.get(k, v.default))
            for k, v in Settings.model_fields.items()
        }
    )


def secret(name):
    s = json.loads((HOME / (name + ".json")).read_text("utf-8-sig"))["secret"]
    if not isinstance(s, str) or len(s) < 32:
        raise ValueError("Missing local credential")
    return s
