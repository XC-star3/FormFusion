"""Paired, opt-in MCP benchmarks on one Fusion desktop and Bridge.

Use --document-id for a read-only assembly review, --snapshot for two local
metadata snapshots, or --plates for new unsaved mounting plates. Setup and
post-build geometry verification are outside timing.
"""

import argparse
import asyncio
import json
import os
import statistics
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[2]


def response_rows(result):
    return dict(
        timeline=len(result.get("timeline", [])),
        parameters=len(result.get("parameters", []))
        + len(result.get("model_parameters", [])),
    )


async def serve(tree, metrics, profile):
    # Isolate both source trees, even if the invoking interpreter has an editable install.
    sys.path.insert(0, str(tree / "src"))
    from mcp.server.stdio import stdio_server

    from fusion_mcp.config import PKG, settings
    from fusion_mcp.server import create

    if PKG.resolve() != (tree / "src/fusion_mcp").resolve():
        raise RuntimeError("Wrong source tree")
    server, engine = create(settings())
    if profile == "fixture":
        from perf_fixture import install

        install(engine.bridge)
    with metrics.open("w", encoding="utf8") as stream:

        def record(row):
            print(json.dumps(row), file=stream, flush=True)

        if profile in {"snapshot", "fixture"}:
            # Count actual rows crossing the Bridge, even on an older add-in
            # without SDK counters. Never log model values or entity tokens.
            call = engine.bridge.call

            async def counted(tool, action, params, doc=None):
                result = await call(tool, action, params, doc)
                if tool in {"inspect", "analyze"} and action == "summary":
                    record({**timings, **response_rows(result)})
                elif profile == "fixture":
                    record(timings)
                return result

            timings = {}

            def observed(row):
                timings.clear()
                timings.update(row)

            engine.bridge.observe = observed
            engine.bridge.call = counted
        else:
            engine.bridge.observe = record
        try:
            async with stdio_server() as (reader, writer):
                await server.run(reader, writer, server.create_initialization_options())
        finally:
            await engine.close()


@asynccontextmanager
async def client(tree, metrics, profile):
    server = StdioServerParameters(
        command=sys.executable,
        args=[
            str(Path(__file__).resolve()),
            "--serve",
            str(tree),
            str(metrics),
            profile,
        ],
        env={
            **os.environ,
            **(
                {"FUSION_MCP_HOME": str(metrics.parent)} if profile == "fixture" else {}
            ),
            "FUSION_TRANSPORT": "stdio",
            "FUSION_MODE": "standard",
            "FUSION_BACKEND": "bridge",
            "FUSION_SEGMENT_SIZE": "6",
            "FUSION_TIMEOUT": "65",
        },
    )
    async with stdio_client(server) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            init = await session.initialize()
            yield session, init.serverInfo.version


async def invoke(session, tool, action, document=None, **params):
    args = dict(action=action, params=params)
    if document:
        args["document_id"] = document
    result = await session.call_tool("fusion_" + tool, args)
    if result.isError or not result.structuredContent:
        raise RuntimeError(result.content[0].text[:400])
    return result.structuredContent["result"], result.content[0].text


def trace(path):
    return [json.loads(line) for line in path.read_text("utf8").splitlines()]


def summarize(data, check):
    return dict(
        document_id=data["document_id"],
        component_count=len(data["components"]),
        root_body_count=len(data["bodies"]),
        joint_count=len(data["joints"]),
        joint_names=sorted(row["name"] for row in data["joints"]),
        grounded_count=sum(bool(row["grounded"]) for row in data["components"]),
        external_count=sum(bool(row["external"]) for row in data["components"]),
        timeline_count=len(data["timeline"]),
        validation=check,
    )


async def overview(session, metrics, doc, legacy, encoder):
    start = len(trace(metrics))
    responses = []
    if legacy:
        data, text = await invoke(
            session,
            "inspect",
            "summary",
            doc,
            sections=["components", "bodies", "joints", "timeline"],
        )
        responses.append(text)
        validation, text = await invoke(session, "validate", "check", doc)
        data = summarize(data, validation)
    else:
        data, text = await invoke(session, "assembly_overview", "get", doc)
    responses.append(text)
    rows = trace(metrics)[start:]
    if not rows or data["document_id"] != doc:
        raise RuntimeError("Inconsistent inspection")
    counts = dict(
        mcp_calls=len(responses),
        bridge_requests=len(rows),
        response_bytes=sum(len(text.encode()) for text in responses),
        response_tokens=sum(len(encoder.encode_ordinary(text)) for text in responses),
    )
    if all("timeline_rows_read" in row for row in rows):
        visits = sum(row["timeline_rows_read"] for row in rows)
        if visits < data["timeline_count"]:
            raise RuntimeError("Incomplete timeline traversal")
        counts.update(
            timeline_rows=visits, repeated_timeline_rows=visits - data["timeline_count"]
        )
    return data, counts


async def snapshot(session, metrics, doc):
    from fusion_mcp.feedback import stable

    start = len(trace(metrics))
    key, _ = await invoke(session, "snapshot", "take", doc)
    rows = trace(metrics)[start:]
    state, _ = await invoke(
        session, "snapshot", "get", doc, snapshot_id=key["snapshot_id"]
    )
    if state["document_id"] != doc or len(rows) not in (1, 2):
        raise RuntimeError("Unexpected snapshot scope")
    unique_timeline = len(state["timeline"])
    unique_params = len(state["parameters"]) + len(state["model_parameters"])
    repeated_timeline = sum(row["timeline"] for row in rows) - unique_timeline
    repeated_params = sum(row["parameters"] for row in rows) - unique_params
    if min(repeated_timeline, repeated_params) < 0:
        raise RuntimeError("Incomplete snapshot observations")
    return stable(state), dict(
        repeated_timeline_rows=repeated_timeline,
        repeated_parameter_rows=repeated_params,
        repeated_rows=repeated_timeline + repeated_params,
    )


async def compare_snapshots(sessions, files, doc):
    left, before = await snapshot(sessions[0], files[0], doc)
    right, after = await snapshot(sessions[1], files[1], doc)
    if left != right:
        raise RuntimeError("Snapshot results differ")
    return dict(
        scope="Repeated timeline and parameter rows returned by Bridge",
        equivalent=True,
        timeline_count=len(left["timeline"]),
        user_parameters=len(left["parameters"]),
        model_parameters=len(left["model_parameters"]),
        baseline=before,
        current=after,
        reduction_pct=reductions(before, after),
    )


async def plate(session, metrics, job):
    start = len(trace(metrics))
    before = time.perf_counter()
    task, _ = await invoke(session, "batch", "run", **job)
    elapsed = (time.perf_counter() - before) * 1000
    rows = trace(metrics)[start:]
    if task["state"] != "completed" or not all(
        task["validation"][k] for k in ("healthy", "fully_constrained")
    ):
        raise RuntimeError("Inspect the failed batch before continuing")
    check, _ = await invoke(
        session,
        "plate",
        "verify",
        task["document_id"],
        body=task["results"]["base"]["token"],
        length=120,
        width=80,
        thickness=8,
        hole_margin=10,
        hole_diameter=6,
        corner_radius=5,
    )
    if not check["matches"]:
        raise RuntimeError("Plate geometry mismatch")
    return dict(ms=round(elapsed, 2), bridge_requests=len(rows))


def reductions(baseline, candidate):
    return {
        k: round(100 * (1 - candidate[k] / v), 2) if v else None
        for k, v in baseline.items()
    }


async def run(args):
    with tempfile.TemporaryDirectory() as tmp:
        profile = "desktop"
        if getattr(args, "fixture", False):
            from perf_fixture import DOCUMENT

            args.document_id = DOCUMENT
            profile = "fixture"
        elif getattr(args, "snapshot", None):
            args.document_id = args.snapshot
            profile = "snapshot"
        files = [Path(tmp) / f"{i}.jsonl" for i in range(2)]
        async with (
            client(args.baseline.resolve(), files[0], profile) as old,
            client(ROOT, files[1], profile) as new,
        ):
            sessions = [old[0], new[0]]
            if old[1] != "0.6.0" or new[1] == old[1]:
                raise RuntimeError("Provide the v0.6.0 baseline source tree")
            status = [(await invoke(s, "status", "get"))[0] for s in sessions]
            bridge = status[1]["bridge"]
            if not bridge or (not args.document_id and bridge.get("plate_recipe") != 1):
                raise RuntimeError(
                    "Reload FusionDesignBridge before the plate benchmark"
                )
            report = dict(
                versions=[old[1], new[1]],
                fusion=bridge["version"],
                bridge=bridge["bridge_version"],
                compact_bridge=bridge.get("assembly_overview") == 1,
            )
            if profile == "snapshot":
                if any(x["document_id"] != args.document_id for x in status):
                    raise RuntimeError("Activate the snapshot target")
                report.update(
                    snapshot_summary=bridge.get("snapshot_summary") == 1,
                    **await compare_snapshots(sessions, files, args.document_id),
                )
            elif args.document_id:
                import tiktoken

                encoder = tiktoken.get_encoding("o200k_base")
                if any(x["document_id"] != args.document_id for x in status):
                    raise RuntimeError("Activate the target assembly")
                left, before = await overview(
                    sessions[0], files[0], args.document_id, True, encoder
                )
                right, after = await overview(
                    sessions[1], files[1], args.document_id, False, encoder
                )
                if left != right:
                    raise RuntimeError("Assembly changed or semantic results differ")
                report.update(
                    tokenizer=encoder.name,
                    components=left["component_count"],
                    joints=left["joint_count"],
                    equivalent=True,
                    baseline=before,
                    current=after,
                    reduction_pct=reductions(before, after),
                )
                if profile == "fixture":
                    report["snapshot"] = await compare_snapshots(
                        sessions, files, args.document_id
                    )
            else:
                job = json.loads(
                    (
                        ROOT / "skills/fusion-design/examples/mounting-plate.json"
                    ).read_text("utf8")
                )
                samples = [[], []]
                for cycle in range(args.repeats + 1):
                    for i in (0, 1) if cycle % 2 == 0 else (1, 0):
                        row = await plate(sessions[i], files[i], job)
                        samples[i].append(row)
                        print(
                            f"Pair {cycle}, {report['versions'][i]}: {row}",
                            file=sys.stderr,
                            flush=True,
                        )
                before, after = [
                    dict(ms=statistics.median(x["ms"] for x in group[1:]))
                    for group in samples
                ]
                report.update(
                    samples=samples,
                    excluded_first_pair=True,
                    geometry_verified=True,
                    baseline=before,
                    current=after,
                    reduction_pct=reductions(before, after),
                )
            return report


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        asyncio.run(serve(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--baseline", type=Path, required=True)
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument(
            "--fixture",
            action="store_true",
            help="Use a 120-instance SDK fixture without opening Fusion",
        )
        mode.add_argument("--document-id")
        mode.add_argument(
            "--snapshot",
            metavar="DOCUMENT_ID",
            help="Compare two local metadata snapshots on an active design",
        )
        mode.add_argument(
            "--plates",
            action="store_true",
            help="Create 2 × (repeats + 1) unsaved test documents",
        )
        parser.add_argument("--repeats", type=int, choices=range(1, 11), default=3)
        parser.add_argument("--output", type=Path)
        args = parser.parse_args()
        result = json.dumps(asyncio.run(run(args)), indent=2)
        print(result)
        if args.output:
            args.output.write_text(result + "\n", encoding="utf8")
