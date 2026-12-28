"""Cross-process task ownership, independent of the worker's progress writes."""

import hashlib
import hmac
import secrets
import time

from filelock import FileLock, Timeout

ACTIVE = {"queued", "running"}


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class TaskControl:
    def __init__(self, path, load, save):
        self.path, self.load, self.save = path, load, save

    def lease(self, key):
        return FileLock(str(self.path("workers", key).with_suffix(".lock")))

    def start(self, record, background):
        key = record["task_id"]
        self.path("workers", key).parent.mkdir(parents=True, exist_ok=True)
        lease = self.lease(key)
        lease.acquire(timeout=0)
        try:
            token = secrets.token_urlsafe(32) if background else None
            if token:
                self.save(
                    "owners",
                    key,
                    dict(session=record["session"], digest=_digest(token)),
                )
                record["transferable"] = True
            record["worker_lease"] = True
            self.save("tasks", key, record)
            return lease, token
        except BaseException:
            lease.release()
            raise

    def read(self, key):
        data = self.load("tasks", key)
        if data.get("worker_lease") and data["state"] in ACTIVE:
            try:
                with self.lease(key).acquire(timeout=0):
                    # The worker may have finished between reading and probing.
                    data = self.load("tasks", key)
                    if data["state"] in ACTIVE:
                        data.update(
                            state="unknown",
                            recovery="Worker exited. Inspect the design. Do not replay.",
                        )
                        self.save("tasks", key, data)
            except Timeout:
                pass
        return self.public(data)

    def public(self, record):
        data = record.copy()
        key = data["task_id"]
        data.pop("worker_lease", None)
        if data.pop("transferable", False):
            data["session"] = self.load("owners", key)["session"]
        if self.path("cancel", key).exists():
            marker = self.load("cancel", key)
            data["cancel_requested"] = True
            if isinstance(marker, dict):
                data["cancellation"] = marker
        return data

    def change(self, action, params, session):
        key = params["task_id"]
        if not session:
            raise PermissionError("An active MCP session is required")
        lock = self.path("tasks", key).with_suffix(".control.lock")
        if not self.path("tasks", key).is_file():
            raise ValueError("Unknown task")
        with FileLock(str(lock), timeout=0):
            data = self.read(key)
            if data["state"] not in ACTIVE:
                raise ValueError("Task is no longer active")
            if action == "takeover":
                if (
                    data.get("cancel_requested")
                    or not self.path("owners", key).exists()
                ):
                    raise ValueError("Task cannot be transferred")
                owner = self.load("owners", key)
                if not hmac.compare_digest(
                    owner.get("digest", ""), _digest(params["takeover_token"])
                ):
                    raise PermissionError("Invalid task takeover token")
                token = secrets.token_urlsafe(32)
                self.save("owners", key, dict(session=session, digest=_digest(token)))
                return dict(data, session=session, takeover_token=token)
            if action != "cancel" or data.get("session") != session:
                raise PermissionError("Only the task owner can cancel it")
            if not data.get("cancel_requested"):
                self.save(
                    "cancel", key, dict(session=session, requested_at=time.time())
                )
            return self.read(key)
