"""Lifecycle utilities. Never writes CAD files or changes clients on basic install."""

import hashlib
import json
import os
import secrets
import shutil
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home() / ".fusion-design"
ADDIN = (
    Path(os.environ["APPDATA"])
    / "Autodesk"
    / "Autodesk Fusion 360"
    / "API"
    / "AddIns"
    / "FusionDesignBridge"
)
SKILL = HOME / "skills" / "fusion-design"


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + secrets.token_hex(5))
    with temp.open("x", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    temp.chmod(0o600)
    temp.replace(path)


def read(path):
    return json.loads(path.read_text("utf-8-sig")) if path.exists() else {}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def deploy(src, dst, remove=False):
    statefile = HOME / "managed.json"
    state = read(statefile)
    old = state.get(str(dst), {})
    if (
        dst.exists()
        and not old
        and any(x.is_file() and "__pycache__" not in x.parts for x in dst.rglob("*"))
    ):
        raise SystemExit(f"Unmanaged directory: {dst}")
    new = (
        {}
        if remove
        else {
            p.relative_to(src).as_posix(): digest(p)
            for p in src.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
        }
    )
    for k in set(old) | set(new):
        target = dst / k
        if not target.resolve().is_relative_to(dst.resolve()):
            raise SystemExit("Outside deployment directory")
        if target.exists() and digest(target) not in (old.get(k), new.get(k)):
            raise SystemExit(f"Locally edited: {target}")
    for k in new:
        (dst / k).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / k, dst / k)
    for k in old.keys() - new.keys():
        (dst / k).unlink(missing_ok=True)
    if remove:
        state.pop(str(dst), None)
        for folder in sorted(
            [d for d in dst.rglob("*") if d.is_dir()], reverse=True
        ) + [dst]:
            if folder.exists() and not any(folder.iterdir()):
                folder.rmdir()
    else:
        state[str(dst)] = new
    dump(statefile, state)


def install():
    HOME.mkdir(exist_ok=True, mode=0o700)
    config = HOME / "config.toml"
    if not config.exists():
        shutil.copyfile(ROOT / "config/default.toml", config)
    settings = tomllib.loads(config.read_text("utf-8-sig"))
    auth = read(HOME / "bridge.json")
    dump(
        HOME / "bridge.json",
        {
            "port": settings["bridge_port"],
            "secret": auth.get("secret") or secrets.token_urlsafe(40),
        },
    )
    if not (HOME / "http.json").exists():
        dump(HOME / "http.json", {"secret": secrets.token_urlsafe(40)})
    deploy(ROOT / "addin" / ADDIN.name, ADDIN)
    deploy(ROOT / "skills" / SKILL.name, SKILL)
    print("Installed", ADDIN, SKILL)


if __name__ == "__main__":
    if sys.argv[1] == "install":
        install()
    elif sys.argv[1] == "remove":
        for dst in (ADDIN, SKILL):
            deploy(None, dst, True)
