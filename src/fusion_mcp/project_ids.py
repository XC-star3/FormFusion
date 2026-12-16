"""Resolve desktop short project IDs only against projects actually visible in a Hub."""

import base64
import binascii


def desktop_alias(key: str) -> str:
    # Some Fusion builds use a.<base64url business scope#desktop ID>.
    # Unknown formats stay opaque. Never construct a write destination from an alias.
    if key.startswith("a."):
        try:
            value = base64.b64decode(
                key[2:] + "=" * (-len(key[2:]) % 4), altchars=b"-_", validate=True
            ).decode()
        except (ValueError, binascii.Error):
            return key
        scope, sep, short = value.rpartition("#")
        if sep and scope.startswith("business:") and short:
            return short
    return key


async def bridge_project(bridge, key, hub_id=None):
    # Full IDs are validated by DataProjects.itemById on the target hub.
    if key.startswith(("a.", "b.")):
        return key
    hub = await bridge.call("hubs", "get", {"hub_id": hub_id} if hub_id else {})
    start = 0
    matches = set()
    while True:
        page = await bridge.call(
            "projects",
            "list",
            {"hub_id": hub["hub_id"], "limit": 100, "page_start": start},
        )
        for row in page["items"]:
            actual = row["project_id"]
            if key in (actual, desktop_alias(actual)):
                matches.add(actual)
        next_start = page["next_start"]
        if next_start is None:
            break
        if next_start <= start:
            raise ValueError("Project pagination stalled")
        start = next_start
    if len(matches) != 1:
        raise ValueError(
            "Project ID unavailable or ambiguous. List projects with an explicit hub_id and use the returned full project_id."
        )
    return matches.pop()
