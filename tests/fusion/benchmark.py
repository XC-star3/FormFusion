"""Opt-in desktop benchmark. Creates unsaved plates. No inference or cloud writes."""

import asyncio
import json
import math
import os
import time

from fusion_mcp.backends import Bridge
from fusion_mcp.config import SKILL, settings
from fusion_mcp.engine import Engine

if __package__:
    from .benchmark_stats import attempt, percentiles
else:
    from benchmark_stats import attempt, percentiles


class PerRequest(Bridge):
    async def call(self, *args):
        try:
            return await super().call(*args)
        finally:
            await self.close()


async def sample(engine, plate):
    rows = []
    engine.bridge.observe = rows.append
    start = time.perf_counter()
    try:
        _, task = await engine.invoke(
            "batch", dict(action="run", params=plate), "benchmark"
        )
        if task["state"] != "completed":
            raise RuntimeError(
                f"{task['state']} at {task.get('step')}: {task.get('error', 'inspect timeline')}"
            )
        doc = task["document_id"]
        if engine.cfg.segment_size > 1 and task["segment_size"] == 1:
            raise RuntimeError("Bridge did not negotiate segments")
        body = task["results"]["base"]
        assert task["validation"]["fully_constrained"] and task["validation"]["healthy"]
        assert math.isclose(
            body["volume_mm3"],
            (120 * 80 - (4 - math.pi) * 25 - 36 * math.pi) * 8,
            rel_tol=1e-6,
        )
        faces = await engine.bridge.call(
            "geometry", "faces", {"body": body["token"]}, doc
        )
        holes = sorted(
            x["origin_mm"][:2] for x in faces if abs(x.get("radius_mm", 0) - 3) < 1e-6
        )
        assert holes == [[10, 10], [10, 70], [110, 10], [110, 70]]
        img = await engine.bridge.call(
            "capture", "get", {"view": "iso", "width": 640, "height": 480}, doc
        )
        assert img["png"].startswith("iVBOR")
    finally:
        engine.bridge.observe = None
    return dict(
        ms=(time.perf_counter() - start) * 1000,
        requests=len(rows),
        connections=sum("connect_ms" in r for r in rows),
        **{
            k: sum(r.get(k, 0) for r in rows)
            for k in (
                "bytes",
                "connect_ms",
                "queue_ms",
                "api_ms",
                "recompute_ms",
                "capture_ms",
            )
        },
    )


def summary(samples):
    return {
        k: {
            label: round(value, 2)
            for label, value in percentiles(s[k] for s in samples).items()
        }
        for k in samples[0]
    }


async def main():
    plate = json.loads((SKILL / "examples/mounting-plate.json").read_text("utf8"))
    repeats = int(os.getenv("FUSION_BENCH_REPEATS", "5"))
    if not 1 <= repeats <= 20:
        raise ValueError("Use 1–20 warm samples")
    cfg = settings()
    cfg.backend = "bridge"
    probe = Bridge(cfg)
    try:
        info = await probe.call("status", "get", {})
        if not info.get("segment_limit"):
            raise RuntimeError("Reload Bridge >=0.3.0")
    finally:
        await probe.close()
    for label, kind, limit in [
        ("per_request", PerRequest, 1),
        ("reuse", Bridge, 1),
        ("segmented", Bridge, 6),
    ]:
        cfg.segment_size = limit
        engine = Engine(cfg)
        engine.bridge = kind(cfg)
        samples = []
        report = dict(mode=label, fusion=info["version"], bridge=info["bridge_version"])
        try:
            for _ in range(1 + repeats):
                with attempt(report):
                    samples.append(await sample(engine, plate))
            cold, *warm = samples
            report.update(cold=summary([cold]), warm=summary(warm))
        finally:
            print(json.dumps(report, allow_nan=False), flush=True)
            await engine.close()


if __name__ == "__main__":
    asyncio.run(main())
