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
from urllib.parse import urlsplit

from adapters.store import Store, state_root
from core.domain import DEFAULT_FRAMES, Request


ASSETS = Path(__file__).with_name("studio")
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/studio.css": ("studio.css", "text/css"),
    "/studio.js": ("studio.js", "text/javascript"),
    "/sailboat.jpg": ("sailboat.jpg", "image/jpeg"),
}
JOB_ROUTE = re.compile(r"/api/jobs/([a-f0-9]{32})/(cancel|video|log)")


@contextmanager
def open_store(root):
    store = Store(root)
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


class StudioHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, repository, artifacts, **kwargs):
        self.repository = repository
        self.artifacts = artifacts
        super().__init__(*args, **kwargs)

    def json_reply(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def file_reply(self, path, mime, download=False):
        try:
            stream = path.open("rb")
        except (FileNotFoundError, PermissionError, IsADirectoryError):
            return self.json_reply(404, {"error": "File is unavailable"})
        with stream:
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
            if download:
                self.send_header("Content-Disposition", 'attachment; filename="video.avi"')
            self.end_headers()
            shutil.copyfileobj(stream, self.wfile)

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def dispatch(self, method):
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        if host not in {"127.0.0.1", "localhost"}:
            return self.json_reply(403, {"error": "Use the localhost studio address"})
        path = urlsplit(self.path).path
        if method == "GET" and path in STATIC:
            filename, mime = STATIC[path]
            return self.file_reply(ASSETS / filename, mime)
        try:
            self.api(method, path)
        except (ValueError, RecursionError) as error:
            self.json_reply(400, {"error": str(error)})
        except sqlite3.Error:
            self.json_reply(503, {"error": "Queue is unavailable. Try again."})

    def api(self, method, path):
        if method == "POST":
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + self.headers["Host"]:
                return self.json_reply(403, {"error": "Cross-origin request refused"})
            if self.headers.get_content_type() != "application/json":
                return self.json_reply(415, {"error": "Expected application/json"})
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 65536:
                return self.json_reply(400, {"error": "Invalid request size"})
            payload = json.loads(self.rfile.read(size))
        with self.repository() as store:
            if path == "/api/jobs":
                if method == "GET":
                    return self.json_reply(200, store.recent(100))
                request, mode = submission(payload)
                return self.json_reply(201, {"id": store.submit(request, mode)})
            match = JOB_ROUTE.fullmatch(path)
            if match:
                job_id, action = match.groups()
                if method == "POST" and action == "cancel":
                    record = store.cancel(job_id)
                    if record:
                        if record["status"] == "cancelled":
                            return self.json_reply(200, record)
                        return self.json_reply(409, {"error": "This job has already started or finished"})
                if method == "GET" and action in {"log", "video"}:
                    record = store.status(job_id)
                    if record:
                        return self.artifact(record, action)
        self.json_reply(404, {"error": "Resource not found"})

    def artifact(self, record, action):
        root = self.artifacts / record["id"]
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
        self.file_reply(path, mime, download=action == "video")


def main():
    parser = argparse.ArgumentParser(description="Serve the local browser studio")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--bind", default="127.0.0.1")
    args = parser.parse_args()
    default = ASSETS.parents[1] / "artifacts" if os.name == "nt" else Path("/artifacts")
    handler = partial(StudioHandler, repository=partial(open_store, state_root()),
                      artifacts=Path(os.environ.get("ARTIFACT_DIR", default)).resolve())
    with ThreadingHTTPServer((args.bind, args.port), handler) as server:
        print(f"Studio available at http://localhost:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
