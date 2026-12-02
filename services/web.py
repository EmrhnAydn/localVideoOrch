"""Local HTTP entry point for the browser studio. The worker owns execution."""
import argparse
from contextlib import contextmanager
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from urllib.parse import parse_qs, urlsplit

from adapters.store import Store, state_root
from adapters.product_store import render_storage_budget
from core.domain import DEFAULT_FRAMES, Request
from services.studio_activity import gate_diagnosis, render_activity
from services.studio_workers import StudioWorkers
from services.studio_playback import PlaybackCache, preview_cache_path, preview_source
from services.studio_security import StudioSecurity, RequestLimits
from services.studio_files import private_file
from threading import BoundedSemaphore, Thread


ASSETS = Path(__file__).with_name("studio")
STATIC = {
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/": ("index.html", "text/html; charset=utf-8"),
    "/studio.css": ("studio.css", "text/css"),
    "/studio.js": ("studio.js", "text/javascript"),
    "/sailboat.jpg": ("sailboat.jpg", "image/jpeg"),
    "/sailboat.mp4": ("sailboat.mp4", "video/mp4"),
}
JOB_ROUTE = re.compile(r"/api/jobs/([a-f0-9]{32})/(cancel|video|preview|log|delete)")


def preview_range(header, size):
    """Return inclusive offsets for a single byte range, or None to send the full clip."""
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", header.strip(), re.I)
    if not match or not any(match.groups()):
        return None
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    else:
        start = max(0, size - int(last))
        end = size - 1
    if start > end:
        raise ValueError("Unsatisfiable byte range")
    return start, end


@contextmanager
def open_store(root, owner=None):
    if owner is None:
        store = Store(root)
    else:
        from adapters.store import ProductStore
        store = ProductStore(root, owner)
    try:
        yield store
    finally:
        store.db.close()


def submission(payload):
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    mode = payload.get("mode", "plan")
    prompt = payload.get("prompt")
    frames = payload.get("frames", DEFAULT_FRAMES)
    seed = payload.get("seed", 42)
    if mode not in ("plan", "render") or not isinstance(prompt, str):
        raise ValueError("Supply a prompt and a valid job mode")
    if type(frames) is not int or type(seed) is not int:
        raise ValueError("Frames and seed must be integers")
    return Request(prompt, frames, seed), mode


class StudioHandler(StudioSecurity, BaseHTTPRequestHandler):
    timeout = 15

    def __init__(self, *args, repository, artifacts, workers=None, playback=None, identity=None, **kwargs):
        self.identity = identity
        self.repository = repository
        self.artifacts = artifacts
        self.workers = workers
        self.playback = playback
        super().__init__(*args, **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'")
        super().end_headers()

    def log_request(self, code="-", size="-"):
        # Query strings can contain invitation secrets, OIDC codes and user prompts.
        self.log_message("request status %s", code)

    def send_error(self, code, message=None, explain=None):
        # Parser errors can include the request line. Use the standard HTTP reason.
        super().send_error(code)

    def json_reply(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        if status == 429:
            self.send_header("Retry-After", "60")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def file_reply(self, path, mime, download=False, private_root=None):
        try:
            stream = private_file(private_root, path) if private_root else path.open("rb")
        except (OSError, ValueError):
            return self.json_reply(404, {"error": "File is unavailable"})
        with stream:
            size = os.fstat(stream.fileno()).st_size
            byte_range = None
            if mime == "video/mp4":
                try:
                    byte_range = preview_range(self.headers.get("Range", ""), size)
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(206 if byte_range else 200)
            if mime == "video/mp4":
                self.send_header("Accept-Ranges", "bytes")
            if byte_range:
                start, end = byte_range
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                size = end - start + 1
                stream.seek(start)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(size))
            if download:
                self.send_header("Content-Disposition", 'attachment; filename="video.avi"')
            self.end_headers()
            if byte_range:
                remaining = size
                while remaining:
                    chunk = stream.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            else:
                shutil.copyfileobj(stream, self.wfile)

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def dispatch(self, method):
        host = self.headers.get("Host", "").lower()
        allowed = (host == urlsplit(self.identity.origin).netloc.lower() if self.identity else
                   re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::[0-9]+)?", host))
        if not allowed or len(self.headers.get_all("Host", [])) != 1:
            return self.json_reply(403, {"error": "Use the configured Studio address."})
        path = urlsplit(self.path).path
        if method == "GET" and path in STATIC:
            filename, mime = STATIC[path]
            return self.file_reply(ASSETS / filename, mime)
        try:
            if self.authorize(method, path):
                self.api(method, path)
        except (ValueError, RecursionError) as error:
            if self.identity:
                from adapters.store import ResourceNotFound, QueueFull, IdempotencyConflict, JobRunning
                from services.product_identity import SecurityError
                if isinstance(error, QueueFull):
                    self.identity.record_event(self.principal["account_id"], "queue_full")
                for kind, status, message in (
                    (ResourceNotFound, 404, "Resource not found"),
                    (QueueFull, 429, "Queue full. Try again after a job finishes."),
                    (IdempotencyConflict, 409, "Submission changed. Submit again."),
                    (JobRunning, 409, "Wait for the running job to finish before deleting it."),
                    (SecurityError, 403, "Account action unavailable. Sign in again."),
                ):
                    if isinstance(error, kind):
                        return self.json_reply(status, {"error": message})
                return self.json_reply(400, {"error": "Check the submitted values and try again."})
            self.json_reply(400, {"error": str(error)})
        except sqlite3.Error:
            self.json_reply(503, {"error": "Queue is unavailable. Try again."})
        except PermissionError:
            self.json_reply(403, {"error": "Access unavailable."})

    def api(self, method, path):
        payload = {}
        if method == "POST":
            origin = self.headers.get("Origin")
            if not self.identity and origin and origin != "http://" + self.headers["Host"]:
                return self.json_reply(403, {"error": "Cross-origin request refused"})
            if self.headers.get_content_type() != "application/json":
                return self.json_reply(415, {"error": "Expected application/json"})
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 65536:
                return self.json_reply(400, {"error": "Invalid request size"})
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object")
        if self.identity and self.account_action(method, path, payload):
            return
        repository = self.repository(self.principal["account_id"]) if self.identity else self.repository()
        with repository as store:
            if self.identity and method == "GET" and path == "/api/storage":
                return self.json_reply(200, store.usage())
            if method == "GET" and path == "/api/chats":
                query = parse_qs(urlsplit(self.path).query).get("q", [""])[0]
                return self.json_reply(200, store.chats(query))
            match = re.fullmatch(r"/api/chats/([a-f0-9]{32})", path)
            if method == "GET" and match:
                return self.job_list(store.chat_jobs(match[1]))
            match = re.fullmatch(r"/api/jobs/([a-f0-9]{32})/chat", path)
            if match:
                if method == "GET":
                    original = store.original_chat(match[1])
                    if self.identity and not original:
                        return self.json_reply(404, {"error": "Resource not found"})
                    return self.json_reply(200, {"id": original})
                record = store.status(match[1])
                if not record:
                    return self.json_reply(404, {"error": "Resource not found"})
                directory = self.artifacts / match[1]
                if self.identity and payload.get("chat_id") is not None:
                    store.require_chat(payload["chat_id"])
                if directory.resolve() != directory:
                    return self.json_reply(404, {"error": "Resource not found"})
                diagnosis = gate_diagnosis(directory) if record["status"] == "failed" else None
                if not preview_source(directory, record, diagnosis):
                    raise ValueError("This job has no video to share")
                destination = store.share(match[1], payload.get("chat_id"))
                if self.identity:
                    self.identity.record_event(self.principal["account_id"], "video_shared", match[1])
                return self.json_reply(200, {"id": destination})
            if method == "GET" and path == "/api/workers" and self.workers:
                if self.identity and self.principal["role"] != "admin":
                    return self.json_reply(403, {"error": "Administrator access required"})
                return self.json_reply(200, self.workers.snapshot())
            match = re.fullmatch(r"/api/jobs/([a-f0-9]{32})", path)
            if self.identity and match and method == "GET":
                record = store.status(match[1])
                if record:
                    record.pop("detail", None)
                    return self.json_reply(200, record)
                return self.json_reply(404, {"error": "Resource not found"})
            if path == "/api/jobs":
                if method == "GET":
                    limit = int(parse_qs(urlsplit(self.path).query).get("limit", ["100"])[0])
                    if not 1 <= limit <= 1000:
                        raise ValueError("Invalid list limit")
                    return self.job_list(store.recent(limit))
                if self.identity and payload.keys() - {"prompt", "mode", "seed", "frames", "chat_id"}:
                    raise ValueError("Unknown submission field")
                request, mode = submission(payload)
                if self.identity and mode == "render" and not all(render_storage_budget()):
                    return self.json_reply(503, {"error": "Rendering is awaiting storage configuration. Choose Plan only or contact your Studio administrator."})
                options = {"idempotency_key": self.headers.get("Idempotency-Key")} if self.identity else {}
                return self.json_reply(201, {"id": store.submit(request, mode, payload.get("chat_id"), **options)})
            match = JOB_ROUTE.fullmatch(path)
            if match:
                job_id, action = match.groups()
                if self.identity and method == "POST" and action == "delete":
                    store.delete(job_id)
                    self.identity.record_event(self.principal["account_id"], "job_deleted", job_id)
                    return self.json_reply(200, {})
                if method == "POST" and action == "cancel":
                    record = store.cancel(job_id)
                    if record:
                        if record["status"] == "cancelled":
                            if self.identity:
                                record.pop("detail", None)
                            return self.json_reply(200, record)
                        return self.json_reply(409, {"error": "This job has already started or finished"})
                if method == "GET" and action in {"log", "video", "preview"}:
                    record = store.status(job_id)
                    if record:
                        return self.artifact(record, action)
        self.json_reply(404, {"error": "Resource not found"})

    def job_list(self, records):
        for record in records:
            directory = self.artifacts / record["id"]
            if directory.resolve() != directory:
                record["has_preview"] = False
                record.pop("detail", None)
                continue
            if record["status"] == "running":
                record["activity"] = (render_activity(directory) if record["mode"] == "render"
                                      else "Preparing engine arguments")
            elif record["mode"] == "render" and record["status"] == "failed":
                record["activity"] = gate_diagnosis(directory)
            if self.identity:
                record["has_preview"] = bool(self.product_preview(directory, record, record.get("activity")))
            else:
                record["has_preview"] = bool(self.playback and self.playback.ffmpeg and
                    preview_source(directory, record, record.get("activity")))
            if self.identity:
                record.pop("detail", None)
                if record["status"] == "failed" and not record.get("activity"):
                    record["activity"] = "The job stopped before completion. You can submit it again or give its ID to your Studio administrator."
        return self.json_reply(200, records)

    def product_preview(self, root, record, diagnosis):
        source = preview_source(root, record, diagnosis)
        if source:
            try:
                path = preview_cache_path(root / "previews", record["id"], source)
            except FileNotFoundError:
                return None
            if path.resolve() == path and path.is_file():
                return path

    def artifact(self, record, action):
        root = self.artifacts / record["id"]
        if root.resolve() != root or (self.identity and action == "log"):
            return self.json_reply(404, {"error": "Resource not found"})
        if self.identity and action == "preview":
            path = self.product_preview(root, record, gate_diagnosis(root) if record["status"] == "failed" else None)
            return (self.file_reply(path, "video/mp4", private_root=self.artifacts) if path else
                    self.json_reply(404, {"error": "Preview unavailable"}))
        if action == "preview" and self.playback and self.playback.ffmpeg:
            diagnosis = gate_diagnosis(root) if record["status"] == "failed" else None
            source = preview_source(root, record, diagnosis)
            if source:
                try:
                    preview = self.playback.prepare(record["id"], source)
                except (OSError, subprocess.SubprocessError):
                    return self.json_reply(503, {"error": "Could not prepare the browser preview"})
                return self.file_reply(preview, "video/mp4")
        if action == "preview":
            return self.json_reply(404, {"error": "Preview unavailable"})
        if action == "log":
            path = (root / "worker.log").resolve()
            mime = "text/plain; charset=utf-8"
        elif record["status"] == "completed":
            path = Path(record["detail"]).resolve()
            mime = "video/x-msvideo"
        else:
            return self.json_reply(404, {"error": "Video is unavailable"})
        if not path.is_relative_to(root) or (action == "video" and path.suffix.lower() != ".avi"):
            return self.json_reply(404, {"error": "Artifact is unavailable"})
        self.file_reply(path, mime, download=action == "video", private_root=self.artifacts if self.identity else None)


def main():
    parser = argparse.ArgumentParser(description="Serve the local browser studio")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--external-workers", action="store_true",
                        help="Let separately managed workers handle the queue")
    parser.add_argument("--product", action="store_true", help="Require accounts for an invited Studio deployment")
    args = parser.parse_args()
    default = ASSETS.parents[1] / "artifacts" if os.name == "nt" else Path("/artifacts")
    root = state_root().resolve()
    root.mkdir(parents=True, exist_ok=True)
    artifacts = Path(os.environ.get("ARTIFACT_DIR", default)).resolve()
    identity = None
    if args.product:
        if args.bind != "127.0.0.1":
            parser.error("Run product Studio on 127.0.0.1 behind its HTTPS proxy.")
        from adapters.store import ProductStore
        from services.product_identity import Identity
        from services.product_broker import Broker
        if not all(os.environ.get(key) for key in ("STATE_DIR", "ARTIFACT_DIR", "STUDIO_IDENTITY_DIR")):
            parser.error("Set explicit private STATE_DIR, ARTIFACT_DIR and STUDIO_IDENTITY_DIR paths.")
        private_dirs = [root, artifacts, Path(os.environ["STUDIO_IDENTITY_DIR"]).resolve()]
        if any(a.is_relative_to(b) for i, a in enumerate(private_dirs) for j, b in enumerate(private_dirs) if i != j):
            parser.error("Use three separate directories for queue state, artifacts and identities.")
        artifacts.mkdir(parents=True, exist_ok=True)
        identity = Identity.from_env()
        ProductStore.initialize(root)
        workers = Broker(root, artifacts)
    else:
        workers = StudioWorkers(root, artifacts, managed=os.name == "nt" and not args.external_workers)
    handler = partial(StudioHandler, repository=partial(open_store, root), workers=workers,
                      artifacts=artifacts, playback=PlaybackCache(root / "previews"), identity=identity)
    with StudioServer((args.bind, args.port), handler) as server:
        address = identity.origin if identity else f"http://localhost:{server.server_port}"
        print(f"Studio available at {address}", flush=True)
        if identity:
            workers.reconcile_erasures(identity)
            Thread(target=workers.listen, daemon=True).start()
            Thread(target=workers.maintain, args=(identity,), daemon=True).start()
        elif workers.managed:
            workers.thread.start()
        try:
            server.serve_forever()
        finally:
            if identity:
                workers.listener.close()
            elif workers.managed:
                workers.stop.set()
                workers.thread.join()


class StudioServer(ThreadingHTTPServer):
    """Limit simultaneous requests, including slow media readers."""
    def __init__(self, *args, **kwargs):
        self.slots = BoundedSemaphore(32)
        self.request_limits = RequestLimits()
        super().__init__(*args, **kwargs)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


if __name__ == "__main__":
    main()
