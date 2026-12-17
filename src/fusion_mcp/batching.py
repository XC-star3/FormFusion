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
    ):
        self.bridge, self.doc, self.limit = bridge, doc, limit
        self.task_id, self.cancelled, self.progress = task_id, cancelled, progress

    @classmethod
    async def create(cls, bridge, doc, limit, **kwargs):
        if limit > 1:
            status = await bridge.call("status", "get", {})
            limit = max(1, min(limit, status.get("segment_limit", 1)))
        return cls(bridge, doc, limit, **kwargs)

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
