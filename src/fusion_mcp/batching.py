"""Segment only resolved operations. Each reply acknowledges an ordered prefix."""

from .backends import UnknownOutcome
from .catalog import validate
from .workflows import parameter_units, substitute


class BatchCancelled(Exception):
    pass


class Runner:
    def __init__(
        self,
        bridge,
        doc,
        limit,
        task_id=None,
        cancelled=lambda: False,
        progress=lambda *args: None,
        plate_recipe=False,
    ):
        self.bridge, self.doc, self.limit = bridge, doc, limit
        self.task_id, self.cancelled, self.progress = task_id, cancelled, progress
        self.plate_recipe = plate_recipe

    @classmethod
    async def create(cls, bridge, doc, limit, **kwargs):
        if limit > 1:
            status = await bridge.call("status", "get", {})
            limit = max(1, min(limit, status.get("segment_limit", 1)))
            kwargs["plate_recipe"] = status.get("plate_recipe") == 1
        return cls(bridge, doc, limit, **kwargs)

    async def run_plate(self, params, plan, label):
        if self.cancelled():
            raise BatchCancelled
        self.progress("start", f"{label}.plate_recipe.run")
        reply = await self.bridge.call(
            "plate_recipe",
            "run",
            {"plate": params, "plan": plan, "task_id": self.task_id},
            self.doc,
        )
        if not isinstance(reply, dict):
            raise UnknownOutcome("Invalid plate recipe acknowledgement")
        if reply.get("cancelled") is True:
            raise BatchCancelled
        body = reply.get("body")
        if not isinstance(body, dict) or not body.get("token"):
            raise UnknownOutcome(
                "Missing plate recipe result. Inspect before retrying."
            )
        self.progress("done", f"{label}.plate_recipe.run")
        return body

    async def run_group(self, rows, following, done):
        # Use an unused segment slot for the next plate's read. The Bridge
        # still checks the document, executes in order and honors cancellation.
        if (
            not self.plate_recipe
            or len(rows) >= self.limit
            or not following
            or following[0][1] != "plate"
            or "component" in following[0][3]
            or not all(row[1] == "parameters" for row in rows)
        ):
            await self.run(rows, done)
            return None
        read_id = following[0][0] + ".parameters.list"

        def confirmed(name, value):
            if name != read_id:
                done(name, value)

        values = await self.run([*rows, (read_id, "parameters", "list", {})], confirmed)
        return values[-1]

    async def run(self, rows, done=None):
        output = []
        while rows:
            if self.cancelled():
                raise BatchCancelled
            chunk = rows[: self.limit]
            name, t, a, p = chunk[0]
            self.progress("start", name)
            if len(chunk) == 1:
                result = await self.bridge.call(t, a, p, self.doc)
                reply = {"items": [result]}
            else:
                reply = await self.bridge.call(
                    "segment",
                    "run",
                    {"rows": [r[1:] for r in chunk], "task_id": self.task_id},
                    self.doc,
                )
            if not isinstance(reply, dict) or not isinstance(reply.get("items"), list):
                raise UnknownOutcome("Invalid segment acknowledgement")
            items = reply["items"]
            stopped = "error" in reply or reply.get("cancelled")
            if (
                len(items) > len(chunk)
                or (not items and not stopped)
                or (stopped and len(items) == len(chunk))
            ):
                raise UnknownOutcome("Ambiguous segment progress")
            for row, value in zip(chunk, items, strict=False):
                if isinstance(value, dict) and value.get("health") == 2:
                    self.progress("start", row[0])
                    raise ValueError(value.get("message") or "Feature failed")
                output.append(value)
                if done:
                    done(row[0], value)
                self.progress("done", row[0])
            rows = rows[len(items) :]
            if stopped:
                self.progress("start", rows[0][0])
                if reply.get("cancelled"):
                    raise BatchCancelled
                raise ValueError(reply["error"])
        return output


def resolved_group(steps, results, limit):
    """Never move a step ahead of a dependency or a compound operation."""
    rows = []
    for name, t, a, p in steps[:limit]:
        if t in {"plate", "export"}:
            break
        try:
            args = substitute(p, results)
            validate(t, a, args)
        except (IndexError, KeyError, TypeError, ValueError):
            if not rows:
                raise
            break
        rows.append((name, t, a, parameter_units(t, a, args)))
    return rows
