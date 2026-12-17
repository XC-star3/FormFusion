import hmac
import json
import threading
import time
import uuid
from concurrent.futures import Future, TimeoutError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import adsk.core

from . import timing
from .dispatcher import execute

HOME = Path.home() / ".fusion-design"
EVENT = "FusionDesignBridge.execute.v1"
_pending = {}
_lock = threading.Lock()
_http = None
_handler = None


class MainThread(adsk.core.CustomEventHandler):
    def notify(self, args):
        with _lock:
            job = _pending.pop(args.additionalInfo, None)
        if not job:
            return
        future, body, queued = job
        if not future.set_running_or_notify_cancel():
            return
        started = time.perf_counter()
        try:
            timing.totals.clear()
            result = execute(**body)
            future.set_result(
                {
                    "ok": True,
                    "result": result,
                    "timing": {
                        **timing.totals,
                        "queue_ms": (started - queued) * 1000,
                        "api_ms": (time.perf_counter() - started) * 1000,
                    },
                }
            )
        except Exception as exc:
            future.set_result(
                {"ok": False, "error": str(exc), "type": type(exc).__name__}
            )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.connection.settimeout(10)
        if (
            self.server.stopping
            or self.headers.get("Transfer-Encoding")
            or len(self.headers.get_all("Content-Length", [])) != 1
            or self.path != "/invoke"
            or self.headers.get("Origin")
            or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
            or not hmac.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + self.server.secret
            )
        ):
            return self.send_error(403)
        key = uuid.uuid4().hex
        future = Future()
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= 1048576:
                return self.send_error(413)
            body = json.loads(self.rfile.read(n))
            with _lock:
                if len(_pending) >= 32:
                    return self.send_error(503)
                if self.server.stopping:
                    return self.send_error(503)
                _pending[key] = (future, body, time.perf_counter())
            # Some builds return false even for queued events. The callback is the acknowledgement.
            self.server.app.fireCustomEvent(EVENT, key)
            reply = future.result(timeout=40)
        except TimeoutError:
            reply = {
                "ok": False,
                "error": "Not started"
                if future.cancel()
                else "Outcome unknown. Inspect before retry.",
                "type": "Timeout",
            }
        except Exception as exc:
            reply = {"ok": False, "error": str(exc)}
        finally:
            with _lock:
                _pending.pop(key, None)
        data = json.dumps(reply, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start(app):
    global _http, _handler
    if _http:
        return
    cfg = json.loads((HOME / "bridge.json").read_text(encoding="utf-8-sig"))
    secret = cfg["secret"]
    if len(secret) < 32:
        raise ValueError("Invalid Bridge credential")
    http = ThreadingHTTPServer(("127.0.0.1", int(cfg["port"])), Handler)
    http.stopping = False
    http.secret = secret
    http.app = app
    try:
        event = app.registerCustomEvent(EVENT)
        _handler = MainThread()
        if not event.add(_handler):
            raise RuntimeError("Could not register handler")
        http.event = event
        threading.Thread(target=http.serve_forever, daemon=True).start()
        _http = http
    except Exception:
        http.server_close()
        raise


def stop():
    global _http, _handler
    if _http:
        _http.stopping = True
        _http.shutdown()
        _http.server_close()
        _http.event.remove(_handler)
        _http.app.unregisterCustomEvent(EVENT)
        with _lock:
            for f, _, _ in _pending.values():
                f.cancel()
            _pending.clear()
        _http = _handler = None
