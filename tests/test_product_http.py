"""Exercise private routes over HTTP with a real identity store and two accounts."""
from contextlib import closing
from functools import partial
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from uuid import uuid4
from unittest.mock import patch

from adapters.product_store import ProductStore
from services.product_identity import Identity
from services.product_broker import Broker
from services.product_health import check
from services.studio_playback import PlaybackCache
from services.web import StudioHandler, StudioServer, open_store


class Issuer:
    issuer = "https://id.example.test"

    def authorization(self, state, nonce, verifier):
        self.state = state
        return self.issuer + "/authorize"

    def exchange(self, code, nonce, verifier):
        return {"sub": code, "email": code + "@example.test", "email_verified": True,
                "acr": "passkey" if code == "admin" else "mfa", "auth_time": int(time.time())}


class ProductHTTP(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.artifacts = self.root / "artifacts"
        self.artifacts.mkdir()
        self.queue = self.root / "queue"
        ProductStore.initialize(self.queue)
        self.provider = Issuer()
        self.origin = "https://studio.example.test"
        self.identity = Identity(self.root / "identity", self.origin, self.provider, "admin", "mfa", "passkey")
        handler = partial(StudioHandler, repository=partial(open_store, self.queue),
                          artifacts=self.artifacts, identity=self.identity)
        server = StudioServer(("127.0.0.1", 0), handler)
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def call(self, path, who=None, payload=None, headers=None):
        default = {"Host": "studio.example.test"}
        if who:
            default.update({"Cookie": who[0], "X-CSRF-Token": who[1], "Origin": self.origin})
        if payload is not None:
            default["Content-Type"] = "application/json"
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
            client.request("POST" if payload is not None else "GET", path,
                           json.dumps(payload) if payload is not None else None, default | (headers or {}))
            response = client.getresponse()
            data = response.read()
            if response.headers.get_content_type() == "application/json":
                data = json.loads(data)
            return response.status, data, response.headers

    def login(self, name, invitation=""):
        status, _, headers = self.call("/auth/login" + invitation)
        self.assertEqual((status, headers["Location"]), (303, self.provider.issuer + "/authorize"))
        tx = headers["Set-Cookie"].split(";")[0]
        _, _, headers = self.call("/auth/callback?code=" + name + "&state=" + self.provider.state,
                                  headers={"Cookie": tx})
        self.assertEqual(headers["Location"], "/")
        cookie = headers.get_all("Set-Cookie")[-1]
        for flag in ("Secure", "HttpOnly", "Path=/", "SameSite=Lax"):
            self.assertIn(flag, cookie)
        cookie = cookie.split(";")[0]
        _, session, _ = self.call("/api/session", headers={"Cookie": cookie})
        return cookie, session["csrf"]

    def test_readiness_checks_queue_http_and_authenticated_broker(self):
        key = self.root / "worker.key"
        key.write_bytes(os.urandom(32))
        address = r"\\.\pipe\health-" + uuid4().hex if os.name == "nt" else str(self.root / "health.sock")
        with patch.dict(os.environ, STATE_DIR=str(self.queue), STUDIO_IDENTITY_DIR=str(self.identity.path.parent),
                        STUDIO_ORIGIN=self.origin, STUDIO_WORKER_KEY=str(key), STUDIO_WORKER_SOCKET=address,
                        STUDIO_WORKER_SID=""):
            broker = Broker(self.queue, self.artifacts)
            try:
                thread = Thread(target=lambda: broker.authenticate_and_process(broker.listener.accept()), daemon=True)
                broker.connections.acquire()
                thread.start()
                self.assertEqual(check(self.port), {"ready": True})
                thread.join(5)
                self.assertFalse(thread.is_alive())
            finally:
                broker.listener.close()
            self.assertEqual(check(self.port)["failed_check"], "broker")
            with patch.dict(os.environ, STUDIO_ORIGIN="https://unknown.test"):
                self.assertEqual(check(self.port)["failed_check"], "http")
            with patch.dict(os.environ, STATE_DIR=str(self.root / "absent")):
                self.assertEqual(check(self.port)["failed_check"], "queue")
                self.assertFalse((self.root / "absent").exists())

    def test_private_workspace_and_revocation(self):
        admin = self.login("admin")
        status, invitation, _ = self.call("/api/invitations", admin, {"email": "member@example.test"})
        self.assertEqual(status, 201)
        member = self.login("member", "?" + invitation["url"].split("?")[1])
        self.assertEqual(self.call("/api/invitations", member, {"email": "third@example.test"})[0], 403)
        job = self.call("/api/jobs", member, {"prompt": "Private clouds"})[1]["id"]
        base = "/api/jobs/" + job
        self.assertEqual(self.call("/api/jobs")[0], 401)
        self.assertEqual(self.call("/api/chats?q=clouds", admin)[1], [])
        for path in (base, base + "/chat", base + "/log", base + "/preview", base + "/video", "/api/chats/" + job):
            with self.subTest(path=path), patch("services.web.preview_source", side_effect=AssertionError):
                self.assertEqual(self.call(path, admin, headers={"Range": "bytes=0-1"})[0], 404)
        for path in (base + "/chat", base + "/cancel", base + "/delete"):
            self.assertEqual(self.call(path, admin, {})[0], 404)
        for headers in ({"Origin": "https://other.test"}, {"X-CSRF-Token": ""}):
            self.assertEqual(self.call(base + "/cancel", member, {}, headers)[0], 403)
        self.assertEqual(self.call("/api/jobs", member, {"prompt": "secret"}, {"Host": "untrusted.test"})[0], 403)
        token = self.call("/api/cli-token", member, {})[1]["token"]
        bearer = {"Authorization": "Bearer " + token}
        self.assertEqual(self.call(base, headers=bearer)[0], 200)
        self.assertEqual(self.call("/api/cli-token", payload={}, headers=bearer)[0], 403)
        self.assertEqual(self.call("/api/sessions/revoke", member, {"all": True})[0], 200)
        self.assertEqual(self.call(base, member)[0], 401)
        self.assertEqual(self.call(base, headers=bearer)[0], 401)

    def test_active_session_needs_fresh_provider_login_to_issue_credentials(self):
        with patch("services.product_identity.time.time", return_value=10000):
            who = self.login("admin")
        with patch("services.product_identity.time.time", return_value=10300):
            self.assertEqual(self.call("/api/jobs", who)[0], 200)
            self.assertEqual(self.call("/api/cli-token", who, {})[0], 403)
            self.assertEqual(self.call("/api/invitations", who, {"email": "m@example.test"})[0], 403)
            with self.identity.database() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM invitations").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM sessions WHERE kind='cli'").fetchone()[0], 0)
            fresh = self.login("admin")
            self.assertEqual(self.call("/api/cli-token", fresh, {})[0], 201)
            self.assertEqual(self.call("/api/invitations", fresh, {"email": "m@example.test"})[0], 201)

    def test_private_range_and_removal(self):
        who = self.login("admin")
        with patch.dict("os.environ", {"FRAME_STUDIO_RENDER_PEAK_BYTES": "invalid"}):
            self.assertFalse(self.call("/api/session", who)[1]["render_enabled"])
            self.assertEqual(self.call("/api/jobs", who, {"mode": "render", "prompt": "Clouds"})[0], 503)
        queue = ProductStore.worker(self.queue, artifacts=self.artifacts)
        with closing(queue.db), patch.dict("os.environ", {"FRAME_STUDIO_RENDER_PEAK_BYTES": "1",
                                                         "FRAME_STUDIO_DISK_RESERVE_BYTES": "1"}):
            self.assertTrue(self.call("/api/session", who)[1]["render_enabled"])
            job = self.call("/api/jobs", who, {"mode": "render", "prompt": "Clouds"})[1]["id"]
            claim = queue.claim("render")
            directory = self.artifacts / job
            directory.mkdir()
            video = directory / "video.avi"
            video.write_bytes(b"video")
            cache = PlaybackCache(directory / "previews")
            cache.directory.mkdir()
            cache.cache_path(job, video).write_bytes(b"mp4preview")
            queue.finish(job, "completed", str(video), claim.claim_token)
            base = "/api/jobs/" + job
            status, data, headers = self.call(base + "/preview", who, headers={"Range": "bytes=1-3"})
            self.assertEqual((status, data, headers["Content-Range"]), (206, b"p4p", "bytes 1-3/10"))
            self.assertIn("no-store", headers["Cache-Control"])
            self.assertEqual(self.call(base + "/video", who)[1], b"video")
            self.assertNotIn("detail", self.call("/api/jobs", who)[1][0])
            self.assertEqual(self.call(base + "/delete", who, {})[0], 200)
            self.assertEqual(self.call(base + "/preview", who)[0], 404)
            self.assertIn(job, queue.pending_cleanup())
