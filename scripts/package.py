"""Build shareable archives from a positive list of project files. Exclude runtime state."""

import hashlib
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def bundle(name, files, prefix):
    target = DIST / name
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as z:
        if prefix != ROOT:
            z.write(ROOT / "LICENSE", "LICENSE")
            z.write(ROOT / "NOTICE.md", "NOTICE.md")
        for p in sorted(files):
            if (
                p.is_file()
                and not p.is_symlink()
                and "__pycache__" not in p.parts
                and p.suffix not in (".pyc", ".log")
            ):
                z.write(p, p.relative_to(prefix).as_posix())
    with ZipFile(target) as z:
        assert z.testzip() is None
        print(
            name,
            len(z.namelist()),
            "files",
            hashlib.sha256(target.read_bytes()).hexdigest(),
        )


if __name__ == "__main__":
    DIST.mkdir(exist_ok=True)
    files = [
        ROOT / x
        for x in "README.md LICENSE NOTICE.md CHANGELOG.md pyproject.toml uv.lock .gitignore".split()
    ]
    for folder in "addin config docs integrations scripts skills src tests".split():
        files.extend((ROOT / folder).rglob("*"))
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"][
        "version"
    ]
    bundle(f"FormFusion-{version}.zip", files, ROOT)
    bundle(
        "fusion-design-skill.zip",
        (ROOT / "skills/fusion-design").rglob("*"),
        ROOT / "skills",
    )
    bundle(
        "FusionDesignBridge.zip",
        (ROOT / "addin/FusionDesignBridge").rglob("*"),
        ROOT / "addin",
    )
