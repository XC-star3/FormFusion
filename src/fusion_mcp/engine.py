import asyncio
import json
import time
import uuid
from contextlib import asynccontextmanager

from filelock import FileLock, Timeout

from . import __version__, api_docs, design, dfm, engineering, mechanics, robustness
from .backends import (
    Bridge,
    Native,
    NotStarted,
    Unavailable,
    UnknownOutcome,
    native_page,
    supports,
    translate,
)
from .batching import BatchCancelled, Runner, resolved_group
from .catalog import DATA_SPECS, GROUPS, OPS, SPECS, Request, validate, writes
from .config import HOME
from .feedback import feedback, observe, recipe_links, scoped
from .knowledge import entries, read
from .plate import build_plate, plan_plate, preflight, verify_plate
from .project_ids import bridge_project
from .task_control import TaskControl
from .workflows import (
    compile_batch,
    literal_lengths,
    ordered_parameters,
    parameter_units,
    substitute,
)


class Rejected(ValueError):
    """Input rejected before any backend operation."""


def uid():
    return uuid.uuid4().hex


def path(kind, key):
    if len(key) != 32 or not all(ch in "0123456789abcdef" for ch in key):
        raise ValueError("Invalid identifier")
    return HOME / kind / (key + ".json")


def save(kind, key, data):
    dest = path(kind, key)
    dest.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    temp = dest.with_suffix("." + uid())
    temp.write_text(
        json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf8"
    )
    temp.replace(dest)


def load(kind, key):
    return json.loads(path(kind, key).read_text("utf8"))


class Engine:
    def __init__(self, cfg):
        self.cfg = cfg
        self.bridge = Bridge(cfg)
        self.native = Native(cfg)
        self.jobs = set()
        self.control = TaskControl(path, load, save)
        self.lock = asyncio.Lock()
        HOME.mkdir(mode=0o700, parents=True, exist_ok=True)

    @asynccontextmanager
    async def exclusive(self, cancelled=None):
        # One deadline for both locks, never a timeout around an active CAD call.
        lock = FileLock(str(HOME / "fusion.lock"))
        deadline = time.monotonic() + self.cfg.timeout
        acquired = False
        try:
            while True:
                if cancelled and cancelled():
                    raise BatchCancelled
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise NotStarted("Fusion busy. Check fusion_task.")
                if not acquired:
                    try:
                        async with asyncio.timeout(
                            min(0.05, remaining) if cancelled else remaining
                        ):
                            await self.lock.acquire()
                            acquired = True
                    except TimeoutError:
                        continue
                    # Recheck the shared deadline and cancellation after queueing.
                    continue
                try:
                    lock.acquire(timeout=0)
                    break
                except Timeout:
                    await asyncio.sleep(min(0.05, remaining))
            try:
                yield
            finally:
                lock.release()
        finally:
            if acquired:
                self.lock.release()

    async def status(self, detail=False):
        data = {
            "server_version": __version__,
            "mode": self.cfg.mode,
            "backend": self.cfg.backend,
            "native": None,
            "bridge": None,
            "errors": {},
            "document_id": None,
        }
        if self.cfg.backend != "bridge":
            try:
                found = await self.native.discover(refresh=True)
                data["native"] = {"server": self.native.info, "tools": list(found)}
                if detail:
                    data["native"]["schemas"] = {
                        name: tool.inputSchema for name, tool in found.items()
                    }
            except (Unavailable, UnknownOutcome, ValueError) as exc:
                data["errors"]["native"] = str(exc)
        if self.cfg.backend != "native":
            try:
                data["bridge"] = await self.bridge.call("status", "get", {})
                data["document_id"] = data["bridge"]["document_id"]
            except (Unavailable, UnknownOutcome, ValueError) as exc:
                data["errors"]["bridge"] = str(exc)
        if data["native"] and not data["bridge"]:
            try:
                data["document_id"] = await self.native.active()
            except (Unavailable, UnknownOutcome, ValueError) as exc:
                data["errors"]["document"] = str(exc)
        return data

    async def capabilities(self, p):
        filtered = "group" in p or "tool" in p
        out = await self.status(p.get("detail", False) and not filtered)
        handlers = (out["bridge"] or {}).get("handlers", [])
        tools = {}
        for t, actions in OPS.items():
            if "group" in p and t not in GROUPS[p["group"]]:
                continue
            if p.get("tool") and t != p["tool"].removeprefix("fusion_"):
                continue
            if t == "native" and self.cfg.mode != "full":
                continue
            available = []
            for a in actions:
                via = []
                if t == "api_search" and api_docs.DEFS.is_dir():
                    via.append("local-definitions")
                if (
                    (t, a) in design.OFFLINE
                    or (t, a) in engineering.OFFLINE
                    or (
                        t in engineering.LIVE and engineering.LIVE[t].issubset(handlers)
                    )
                    or (
                        (t, a) in design.REQUIRES
                        and design.REQUIRES[t, a].issubset(handlers)
                    )
                    or t in ("status", "capabilities", "task", "knowledge", "mechanics")
                    or t in ("batch", "dfm")
                    and a == "check"
                    or t == "dfm"
                    and "parameters" in handlers
                    or (t, a) == ("snapshot", "get")
                    or t == "compare"
                    or (t in ("snapshot", "batch") and "inspect" in handlers)
                ):
                    via.append("core")
                if (
                    t in handlers
                    or t == "plate"
                    and {"parameters", "properties", "geometry"} <= set(handlers)
                    and (a == "verify" or "feature" in handlers)
                ) and (
                    t,
                    a,
                ) not in [("inspect", "timeline"), ("inspect", "licensing")]:
                    if a != "ground_to_parent" or out["bridge"].get("ground_to_parent"):
                        via.append("bridge")
                if out["native"]:
                    if t == "native" and (a == "schema" or a in self.native.tools):
                        via.append("native")
                    else:
                        probes = {
                            ("files", "search"): {"query": "*"},
                            ("files", "open"): {"file_id": "id"},
                            ("modify", "delete"): {"target": "x", "confirm_name": "x"},
                            ("feature", "extrude"): {"sketch": 1, "distance": 1},
                            ("feature", "revolve"): {"sketch": 1, "axis": "Z"},
                        }
                        example = probes.get(
                            (t, a),
                            {
                                "entities": [1],
                                "distance": 1,
                                "radius": 1,
                                "thickness": 1,
                            }
                            if t == "modify"
                            else {"file_id": "id", "name": "x", "value": 1}
                            if t in ("parameters", "document")
                            and a not in ("list", "save")
                            else {},
                        )
                        try:
                            m = translate(t, a, example)
                        except KeyError:
                            m = None
                        if m and supports(self.native.tools.get(m[0]), m[1]):
                            via.append("native")
                entry = {"action": a, "via": via}
                if t == "compare" and "inspect" not in handlers:
                    entry["requires"] = ["after"]
                if t == "bom" and "bridge" in via:
                    entry["scoped"] = out["bridge"].get("bom_scope") == 1
                    entry["purchase_boundaries"] = (
                        entry["scoped"]
                        or out["bridge"].get("bridge_version") == "0.8.0"
                    )
                available.append(entry)
            tools[t] = {"contract": SPECS[t], "actions": available}
        if not tools:
            raise ValueError("Unknown tool")
        if filtered:
            out = {k: out[k] for k in ("mode", "backend", "document_id", "errors")}
        out["operations"] = tools
        return out

    async def route(self, t, a, p, doc):
        bridge_ok = self.cfg.backend != "native"
        if (t, a) == ("inspect", "summary") and "sections" in p and bridge_ok:
            return "bridge", scoped(await self.bridge.call(t, a, p, doc), p["sections"])
        mapping = translate(t, a, p)
        needs_doc = writes(t, a) and not (
            t == "document"
            and a in ("new", "open", "activate")
            or (t, a) in (("files", "open"), ("import", "new"))
            or t == "project_asset"
            and a in ("new_folder", "copy")
            or t == "capture"
            and "view" not in p
        )
        if needs_doc and not doc:
            raise Rejected("Pass document_id from fusion_status for writes")
        if self.cfg.backend != "bridge" and mapping:
            try:
                await self.native.discover()
            except Unavailable:
                if not bridge_ok or t == "native":
                    raise
            else:
                op, args = mapping
                if op == "schema":
                    item = self.native.found.get(args["tool"])
                    if not item:
                        raise ValueError("Unknown native tool")
                    return "native", item.model_dump(exclude_none=True)
                if supports(self.native.tools.get(op), args):
                    if doc:
                        actual = (
                            (await self.bridge.call("status", "get", {}))["document_id"]
                            if doc.startswith("bridge:") and bridge_ok
                            else await self.native.active()
                        )
                        if actual != doc:
                            raise Rejected("Active document changed")
                    value = await self.native.call(op, args)
                    if t == "projects" or (t, a) == ("files", "search"):
                        return "native", native_page(t, p, value)
                    if (
                        t == "api_search"
                        and isinstance(value, dict)
                        and set(value) <= {"success", "message"}
                        and api_docs.DEFS.is_dir()
                    ):
                        return "local-definitions", await asyncio.to_thread(
                            api_docs.search, p
                        )
                    if t == "document" and a == "list" and bridge_ok and doc is None:
                        try:
                            docs = await self.bridge.call("document", "list", {})
                            return "native+bridge", {"native": value, "documents": docs}
                        except Unavailable:
                            pass
                    return "native", value
        if t == "api_search" and api_docs.DEFS.is_dir():
            return "local-definitions", await asyncio.to_thread(api_docs.search, p)
        if (
            not bridge_ok
            or t in ("api_search", "native")
            or (t == "inspect" and a in ("timeline", "licensing"))
        ):
            raise Unavailable(
                "No matching backend. Inspect fusion_capabilities and available native schemas."
            )
        if type(p.get("sketch")) is int or (
            isinstance(p.get("entities"), list)
            and any(type(x) is int for x in p["entities"])
        ):
            raise Unavailable(
                "Native integer tokens cannot be used by Bridge. Re-select geometry."
            )
        if t == "bom" and set(p) - {"include_assemblies", "materials"}:
            status = await self.bridge.call("status", "get", {})
            # 0.8.0 already implements the audit's internal purchase filter.
            legacy_boundary = status.get("bridge_version") == "0.8.0" and set(p) <= {
                "include_assemblies",
                "materials",
                "purchase_boundaries",
            }
            if status.get("bom_scope") != 1 and not legacy_boundary:
                raise Unavailable("Reload Bridge 0.8.1+ for scoped BOM and diagnostics")
        if t == "dfm":
            if not doc:
                raise ValueError("Pass document_id for live parameter review")
            values = dfm.parameters_mm(
                await self.bridge.call("parameters", "list", {}, doc)
            )
            return "bridge", dict(dfm.evaluate(p, values), document_id=doc)
        if t in engineering.LIVE:
            if not doc:
                raise ValueError("Pass document_id for live engineering checks")
            if t == "assembly_overview":
                return "core", await engineering.assembly_overview(self.bridge, doc)
            if t == "component_audit":
                return "core", await engineering.audit(self.bridge, doc, p)
            if t == "motion_sweep":
                if "gap" in p:
                    status = await self.bridge.call("status", "get", {})
                    if "assembly_place" not in status.get("handlers", []):
                        raise Unavailable(
                            "Gap measurements require Bridge 0.7.0 or later"
                        )
                return "core", await engineering.sweep(self.bridge, doc, p)
            rows = await self.bridge.call("parameters", "list", {"all": True}, doc)
            return "core", engineering.dependencies(rows, p.get("parameter"))
        if t in ("design_audit", "design_intent"):
            if not doc:
                raise ValueError("Pass document_id for a live design review")
            if t == "design_audit":
                return "core", await design.inspect(
                    self.bridge, doc, versions=p.get("versions", False)
                )
            data = await self.bridge.call(
                "inspect", "summary", {"sections": ["design_intent"]}, doc
            )
            return "core", dict(
                document_id=data["document_id"],
                intent=design.INTENTS.get(data.get("design_intent"), "unknown"),
            )
        if t == "plate" and a == "verify":
            if not doc:
                raise ValueError("Pass document_id for plate verification")
            values = dfm.parameters_mm(
                await self.bridge.call("parameters", "list", {}, doc)
            )
            plan = plan_plate(p, values)
            args = {k: p[k] for k in ("component", "body") if k in p}
            body = await self.bridge.call("properties", "get", args, doc)
            faces = await self.bridge.call(
                "geometry", "faces", dict(args, body=body["token"]), doc
            )
            return "bridge", verify_plate(plan, body, faces)
        if t == "plate":
            runner = await Runner.create(self.bridge, doc, self.cfg.segment_size)
            return "bridge", await build_plate(runner, p)
        if t in DATA_SPECS:
            if t == "files" and a == "search" and "folder_id" not in p:
                raise Unavailable(
                    "Project-wide search needs native desktop MCP. For Bridge search pass folder_id."
                )
            status = await self.bridge.call("status", "get", {})
            if t not in status.get("handlers", []):
                raise Unavailable(
                    "Reload FusionDesignBridge 0.2.0 or later in Fusion Scripts and Add-Ins."
                )
            if "project_id" in p:
                project_id = await bridge_project(
                    self.bridge, p["project_id"], p.get("hub_id")
                )
                p = dict(p, project_id=project_id)
        return "bridge", await self.bridge.call(t, a, parameter_units(t, a, p), doc)

    async def checkpoint(self, doc):
        # Only retain reviewable state, not a serialized CAD document.
        if not doc or not doc.startswith("bridge:") or self.cfg.backend == "native":
            return None
        info = await observe(self.bridge, doc)
        key = uid()
        save("snapshots", key, info)
        return key

    def task(self, a, p, session=None):
        if a == "list":
            recent = sorted(
                (HOME / "tasks").glob("*.json"),
                key=lambda x: x.stat().st_mtime,
                reverse=True,
            )[:30]
            return [self.control.read(f.stem) for f in recent]
        if a == "get":
            return self.control.read(p["task_id"])
        return self.control.change(a, p, session)

    async def batch(self, r, session):
        steps = compile_batch(r.params)
        lengths = literal_lengths(r.params)
        plans = preflight(steps, lengths)
        review = r.params.get("review")
        report = dfm.evaluate(review, lengths) if review is not None else None
        architecture = design.review_steps(
            steps,
            r.params.get("intent", "part" if not r.document_id else "existing"),
            strict=r.params.get("strict", False),
            exceptions=r.params.get("exceptions"),
        )
        if r.action == "check":
            return {
                "valid": architecture["compatible"],
                "steps": [[key, t, a] for key, t, a, _ in steps],
                "validation": "contracts, parameter order and resolvable plate geometry",
                "plates": plans,
                "architecture": architecture,
                "review": report,
            }
        if self.cfg.backend == "native":
            raise Unavailable("Batch requires FusionDesignBridge for stable references")
        if (not r.document_id or r.params.get("strict")) and not architecture[
            "compatible"
        ]:
            raise ValueError(
                f"Batch conflicts with design intent or strict checks. Review batch.check: {architecture['blockers'][:3]}"
            )
        key = uid()
        record = {
            "task_id": key,
            "session": session,
            "state": "queued",
            "done": [],
            "total": len(steps),
            "document_id": r.document_id,
            "created": time.time(),
            "preflight": report,
        }
        lease, token = self.control.start(record, r.params.get("background"))

        def cancelled():
            return path("cancel", key).exists()

        async def execute():
            results = {}
            try:
                async with self.exclusive(cancelled):
                    if cancelled():
                        record["state"] = "cancelled"
                        raise BatchCancelled
                    doc = r.document_id
                    if not doc:
                        info = await self.bridge.call(
                            "document",
                            "new",
                            {"intent": r.params.get("intent", "part")},
                        )
                        doc = record["document_id"] = info["document_id"]
                    if r.document_id:
                        record["before"] = await self.checkpoint(doc)
                    record["state"] = "running"
                    save("tasks", key, record)
                    if cancelled():
                        raise BatchCancelled

                    def complete(name, value):
                        results[name] = value
                        record["done"].append(name)
                        record["last_done"] = name

                    def progress(event, name):
                        if event == "start":
                            record["step"] = name
                            save("tasks", key, record)
                        else:
                            record["last_operation"] = name

                    runner = await Runner.create(
                        self.bridge,
                        doc,
                        self.cfg.segment_size,
                        task_id=key,
                        cancelled=cancelled,
                        progress=progress,
                    )
                    record["segment_size"] = runner.limit
                    plate_parameters = None
                    while len(record["done"]) < len(steps):
                        remaining = steps[len(record["done"]) :]
                        name, t, a, params = remaining[0]
                        record["step"] = name
                        if runner.cancelled():
                            raise BatchCancelled
                        rows = resolved_group(remaining, results, runner.limit)
                        if rows:
                            plate_parameters = await runner.run_group(
                                rows, remaining[len(rows) :], complete
                            )
                        else:
                            args = substitute(params, results)
                            validate(t, a, args)
                            if t == "plate":
                                value = await build_plate(
                                    runner, args, name, parameters=plate_parameters
                                )
                                plate_parameters = None
                                complete(name, value)
                            else:
                                await runner.run([(name, t, a, args)], complete)
                    record["step"] = "validation"
                    save("tasks", key, record)
                    record["validation"] = await self.bridge.call(
                        "validate", "check", {}, doc
                    )
                    record["state"] = (
                        "completed"
                        if record["validation"]["healthy"]
                        and (
                            not r.params.get("strict")
                            or record["validation"]["fully_constrained"]
                        )
                        else "partial"
                    )
                    if review is not None:
                        record["step"] = "review"
                        live = dfm.parameters_mm(
                            await self.bridge.call("parameters", "list", {}, doc)
                        )
                        record["review"] = dfm.evaluate(review, live)
                    record["recipe_links"] = recipe_links(steps)
                    record.pop("step")
            except BatchCancelled:
                record["state"] = "cancelled"
            except (Exception, asyncio.CancelledError) as exc:
                if isinstance(exc, NotStarted):
                    record["last_request_outcome"] = "not_started"
                if isinstance(exc, UnknownOutcome):
                    record["recovery"] = (
                        "Inspect current model before resuming. Do not replay."
                    )
                    try:
                        record["observed_document_id"] = (
                            await self.bridge.call("status", "get", {})
                        )["document_id"]
                    except Exception:
                        record["observed_document_id"] = None
                record.update(
                    state="unknown"
                    if isinstance(exc, (UnknownOutcome, asyncio.CancelledError))
                    else "partial"
                    if record["done"]
                    or record.get("step")
                    or (not r.document_id and record.get("document_id"))
                    else "failed",
                    error=str(exc)[:900],
                )
            finally:
                save("tasks", key, record)
            return dict(self.control.public(record), results=results)

        job = asyncio.create_task(execute())
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)
        job.add_done_callback(lambda _: lease.release())
        if token:
            return dict(self.control.public(record), takeover_token=token)
        return await asyncio.shield(job)

    async def invoke(self, t, arguments, session):
        try:
            r = Request.model_validate(arguments)
            a = r.action or next(iter(OPS[t]))
            p = r.params
            validate(t, a, p)
        except ValueError as exc:
            raise Rejected(str(exc)) from exc
        if t == "design_plan":
            return "core", engineering.plan(p)
        if (t, a) == ("dependency_graph", "check"):
            return "core", design.graph(p["parameters"])
        if (t, a) == ("motion_sweep", "check"):
            return "core", engineering.check_limits(
                p["values"], p.get("minimum"), p.get("maximum")
            )
        if (t, a) == ("parameter_group", "create"):
            p = {"values": {k: p["values"][k] for k in ordered_parameters(p["values"])}}
        if (t, a) == ("design_intent", "plan"):
            return "core", design.intent_plan(p)
        if (t, a) == ("design_audit", "check"):
            return "core", design.check_job(p["job"])
        if t == "assembly_constraint":
            return "core", design.constraint_plan(p)
        if t == "skeleton":
            plan = design.skeleton_job(p)
            if a == "plan":
                return "core", plan
            if r.document_id:
                raise ValueError(
                    "Skeleton create makes a new unsaved part. Use the reviewed plan with batch for existing designs."
                )
            return "bridge", await self.batch(
                Request(action="run", params=plan["job"]), session
            )
        if t == "robustness_test":
            if a == "check":
                return "core", robustness.prepare(p)
            if r.document_id:
                raise ValueError("Robustness tests only run on a new unsaved design")
            return "bridge", await robustness.run(self, p, session)
        if t == "mechanics":
            return "core", mechanics.evaluate(p)
        if t == "dfm" and a == "check":
            return "core", dfm.evaluate(p)
        if t == "knowledge":
            return "core", sorted(entries()) if a == "list" else read(p["topic"])
        if t == "task":
            return "core", self.task(a, p, session)
        if t == "batch":
            return "bridge" if a == "run" else "core", await self.batch(r, session)
        if (t, a) == ("snapshot", "get") or (t == "compare" and "after" in p):
            return "core", await feedback(self, r, a, p, load, save, uid)
        async with self.exclusive():
            if t == "status":
                return "core", await self.status()
            if t == "capabilities":
                return "core", await self.capabilities(p)
            if t in ("snapshot", "compare"):
                return "core", await feedback(self, r, a, p, load, save, uid)
            try:
                checkpoint = None
                if (
                    (t == "parameters" and a in ("set", "update"))
                    or t == "repair"
                    or (t == "external_component" and a in ("replace", "update"))
                    or t == "save"
                    or (t, a) == ("document", "save")
                    or (t == "modify" and a == "delete")
                    or (t == "history" and a in ("undo", "redo"))
                ):
                    checkpoint = await self.checkpoint(r.document_id)
                backend, data = await self.route(t, a, p, r.document_id)
                if checkpoint and isinstance(data, dict):
                    data["before_snapshot"] = checkpoint
                if (
                    checkpoint
                    and isinstance(data, list)
                    and data
                    and isinstance(data[0], dict)
                ):
                    data[0]["before_snapshot"] = checkpoint
            except NotStarted as error:
                # A legacy plate can already contain earlier primitive writes.
                if t == "plate" and a == "create":
                    raise UnknownOutcome(
                        "Plate request did not start. Inspect earlier steps before retry."
                    ) from error
                raise
            except UnknownOutcome as error:
                state = await self.status()
                raise UnknownOutcome(
                    f"{error} Current document: {state['document_id']}. Do not replay this operation."
                ) from None
            if isinstance(data, dict) and data.get("health") == 2:
                raise ValueError(str(data.get("message", "Feature failed")))
            return backend, data

    async def close(self):
        for job in list(self.jobs):
            job.cancel()
        await asyncio.gather(*self.jobs, return_exceptions=True)
        await self.bridge.close()
        await self.native.close()
