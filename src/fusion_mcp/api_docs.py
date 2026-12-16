"""Read installed API definitions as text, never import the user's Fusion environment."""

import os
import re
from pathlib import Path

DEFS = (
    Path(os.getenv("APPDATA", str(Path.home())))
    / "Autodesk/Autodesk Fusion 360/API/Python/defs/adsk"
)


def search(params):
    query = params["searchPattern"].strip().lower()
    if not query or len(query) > 150:
        raise ValueError("Search for a class or member name")
    results = []
    for file in sorted(DEFS.glob("*.py"), key=lambda f: f.name != "fusion.py"):
        if file.name.startswith("_"):
            continue
        contents = file.read_text("utf-8-sig")
        owner = ""
        for m in re.finditer(r"^(class |    def )(\w+)(.*)$", contents, re.M):
            is_class = m[1] == "class "
            if is_class:
                owner = m[2]
            symbol = owner if is_class else owner + "." + m[2]
            if query not in symbol.lower():
                continue
            if params.get("apiCategory") in ("class", "member") and is_class != (
                params["apiCategory"] == "class"
            ):
                continue
            doc = contents[m.end() : m.end() + 700].strip()
            summary = (
                doc[3:].split('"""')[0].strip()[:450] if doc.startswith('"""') else ""
            )
            results.append(
                {
                    "module": file.stem,
                    "symbol": symbol,
                    "signature": m[0].strip(),
                    "summary": summary,
                }
            )
            if len(results) == 25:
                break
        if len(results) >= 25:
            break
    return {
        "source": "installed adsk Python definitions",
        "matches": results,
        "limit": 25,
    }
