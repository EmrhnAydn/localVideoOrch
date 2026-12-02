"""Exercise private routes over HTTP with a real identity store and two accounts."""
from contextlib import ExitStack, closing, redirect_stdout
from functools import partial
from http.client import HTTPConnection
from io import StringIO
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from uuid import uuid4
from unittest.mock import patch

from adapters.product_store import ProductStore
from services import identity_admin
from services.product_identity import Identity, SecurityError
from services.product_broker import Broker
from services.product_health import check
from services.studio_playback import preview_cache_path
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
        self.server_lifetime = ExitStack()
        self.addCleanup(self.server_lifetime.close)
        self.start_studio()

    def start_studio(self):
        handler = partial(StudioHandler, repository=partial(open_store, self.queue),
                          artifacts=self.artifacts, identity=self.identity)
        server = StudioServer(("127.0.0.1", 0), handler)
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.server_lifetime.callback(server.server_close)
        self.server_lifetime.callback(thread.join)
        self.server_lifetime.callback(server.shutdown)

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

    def login_callback(self, name, invitation=""):
        status, _, headers = self.call("/auth/login" + invitation)
        self.assertEqual((status, headers["Location"]), (303, self.provider.issuer + "/authorize"))
        tx = headers["Set-Cookie"].split(";")[0]
        return self.call("/auth/callback?code=" + name + "&state=" + self.provider.state, headers={"Cookie": tx})

    def login(self, name, invitation=""):
        _, _, headers = self.login_callback(name, invitation)
        self.assertEqual(headers["Location"], "/")
        cookie = headers.get_all("Set-Cookie")[-1]
        for flag in ("Secure", "HttpOnly", "Path=/", "SameSite=Lax"):
            self.assertIn(flag, cookie)
        cookie = cookie.split(";")[0]
        _, session, _ = self.call("/api/session", headers={"Cookie": cookie})
        return cookie, session["csrf"]

    def operator_command(self, *args):
        with (
            patch("sys.argv", ["identity_admin", *args]),
            patch.dict(os.environ, STATE_DIR=str(self.queue)),
            patch.object(Identity, "from_env", return_value=self.identity),
            redirect_stdout(StringIO()) as output,
        ):
            identity_admin.main()
        return json.loads(output.getvalue())

    def test_recover_private_studio_from_matched_snapshot(self):
        admin = self.login("admin")
        token = self.call("/api/cli-token", admin, {})[1]["token"]
        bearer = {"Authorization": "Bearer " + token}
        members = {}
        for name in ("suspended", "deleted"):
            invitation = self.identity.invite(name + "@example.test")
            members[name] = self.login(name, "?invite=" + invitation)
        ids = {entry["email"].split("@")[0]: entry["id"] for entry in self.identity.accounts()}
        queue = ProductStore.worker(self.queue, self.artifacts)
        jobs = {}
        with closing(queue.db):
            for name, session in {"admin": admin, **members}.items():
                job = self.call("/api/jobs", session, {"prompt": name, "mode": "plan"})[1]["id"]
                claim = queue.claim("plan")
                self.assertEqual(claim.id, job)
                directory = self.artifacts / job
                directory.mkdir()
                (directory / "worker.log").write_bytes(name.encode())
                self.assertTrue(queue.finish(job, "planned", "", claim.claim_token))
                jobs[name] = "/api/jobs/" + job
            queued = self.call("/api/jobs", members["suspended"], {"prompt": "Queued", "mode": "plan"})[1]["id"]
            self.assertEqual(self.call("/api/jobs", members["deleted"], {"prompt": "Queued for deletion",
                                                                         "mode": "plan"})[0], 201)
        unused_invitation = self.identity.invite("unused@example.test")
        self.assertEqual(self.call(jobs["admin"], headers=bearer)[0], 200)
        self.server_lifetime.close()

        snapshot = self.root / "snapshot"
        snapshot.mkdir()
        folders = (self.identity.path.parent, self.queue, self.artifacts)
        for folder in folders:
            shutil.copytree(folder, snapshot / folder.name)

        self.start_studio()
        self.operator_command("suspend", ids["suspended"])
        self.assertEqual(self.call("/api/account/delete", members["deleted"], {"confirm": True})[0], 200)
        self.assertIsNone(self.identity.account(ids["deleted"]))
        self.server_lifetime.close()

        restore_started = time.monotonic()
        for folder in folders:
            folder.rename(self.root / (folder.name + "-after-snapshot"))
            shutil.copytree(snapshot / folder.name, folder)
        self.assertTrue(self.identity.account(ids["suspended"])["enabled"])
        self.assertTrue(self.identity.account(ids["deleted"])["enabled"])
        self.assertEqual(self.operator_command("invalidate-credentials"), {"credentials_revoked": True})
        self.assertFalse(self.operator_command("suspend", ids["suspended"])["enabled"])
        with self.assertRaises(SecurityError):
            self.identity.reapply_deletion(ids["admin"])
        with patch.object(ProductStore, "erase", side_effect=OSError("Queue unavailable")), self.assertRaises(SystemExit):
            self.operator_command("reapply-deletion", ids["deleted"])
        self.assertIn(ids["deleted"], self.identity.pending_erasures())
        self.assertTrue(self.operator_command("reapply-deletion", ids["deleted"])["deletion_queued"])
        restored_queue = ProductStore.worker(self.queue, self.artifacts)
        with closing(restored_queue.db):
            self.assertIsNone(restored_queue.claim("plan"))
        address = r"\\.\pipe\recovery-" + uuid4().hex if os.name == "nt" else str(self.root / "recovery.sock")
        key = self.root / "recovery.key"
        key.write_bytes(os.urandom(32))
        with patch.dict(os.environ, STUDIO_WORKER_SOCKET=address, STUDIO_WORKER_KEY=str(key), STUDIO_WORKER_SID=""):
            broker = Broker(self.queue, self.artifacts)
            with closing(broker.listener):
                broker.maintenance_pass(self.identity)
        self.assertIsNone(self.identity.account(ids["deleted"]))
        self.assertFalse((self.artifacts / jobs["deleted"].split("/")[-1]).exists())
        with closing(ProductStore(self.queue, ids["suspended"]).db) as db:
            status = db.execute("SELECT status FROM product_jobs WHERE id=?", (queued,)).fetchone()
            self.assertEqual(status[0], "cancelled")
            self.assertIsNone(db.execute("SELECT 1 FROM product_jobs WHERE owner=?", (ids["deleted"],)).fetchone())

        self.start_studio()
        self.assertEqual(self.call(jobs["admin"], admin)[0], 401)
        self.assertEqual(self.call(jobs["admin"], headers=bearer)[0], 401)
        for name, invitation in (("suspended", ""), ("deleted", ""), ("unused", "?invite=" + unused_invitation)):
            with self.subTest(name=name):
                status, _, headers = self.login_callback(name, invitation)
                self.assertEqual((status, headers["Location"]), (303, "/?signin=failed"))
        fresh_admin = self.login("admin")
        status, record, _ = self.call(jobs["admin"], fresh_admin)
        self.assertEqual((status, record["status"]), (200, "planned"))
        self.assertEqual((self.artifacts / record["id"] / "worker.log").read_bytes(), b"admin")
        for name in members:
            self.assertEqual(self.call(jobs[name], fresh_admin)[0], 404)
        print(f"Synthetic restore and access verification took {time.monotonic() - restore_started:.2f}s")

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

    def test_two_member_pilot_sign_out_and_suspension(self):
        admin = self.login("admin")
        members = {}
        for name in ("alice", "bob"):
            status, invitation, _ = self.call("/api/invitations", admin, {"email": name + "@example.test"})
            self.assertEqual(status, 201)
            members[name] = self.login(name, "?" + invitation["url"].split("?")[1])
        alice, bob = members["alice"], members["bob"]
        paths = {}
        for name in members:
            status, job, _ = self.call("/api/jobs", members[name], {"mode": "plan", "prompt": name + " pilot"})
            self.assertEqual(status, 201)
            paths[name] = "/api/jobs/" + job["id"]
        for owner, other in (("alice", "bob"), ("bob", "alice")):
            self.assertEqual(self.call(paths[owner], members[owner])[0], 200)
            self.assertEqual(self.call(paths[other], members[owner])[0], 404)
            self.assertEqual(self.call("/api/chats?q=" + other, members[owner])[1], [])
        status, credential, _ = self.call("/api/cli-token", alice, {})
        self.assertEqual(status, 201)
        bearer = {"Authorization": "Bearer " + credential["token"]}
        self.assertEqual(self.call("/auth/logout", alice, {})[0], 200)
        self.assertEqual(self.call(paths["alice"], alice)[0], 401)
        self.assertEqual(self.call(paths["alice"], headers=bearer)[0], 200)
        alice = self.login("alice")
        account = next(entry for entry in self.identity.accounts() if entry["email"] == "alice@example.test")
        self.operator_command("suspend", account["id"])
        self.assertEqual(self.call(paths["alice"], alice)[0], 401)
        self.assertEqual(self.call(paths["alice"], headers=bearer)[0], 401)
        status, _, headers = self.login_callback("alice")
        self.assertEqual((status, headers["Location"]), (303, "/?signin=failed"))
        self.assertEqual(self.call(paths["bob"], bob)[0], 200)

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
            previews = directory / "previews"
            previews.mkdir()
            preview_cache_path(previews, job, video).write_bytes(b"mp4preview")
            queue.finish(job, "completed", str(video), claim.claim_token)
            base = "/api/jobs/" + job
            with patch("services.studio_playback.shutil.which") as find_encoder:
                self.assertTrue(self.call("/api/jobs", who)[1][0]["has_preview"])
                status, data, headers = self.call(base + "/preview", who, headers={"Range": "bytes=1-3"})
                find_encoder.assert_not_called()
            self.assertEqual((status, data, headers["Content-Range"]), (206, b"p4p", "bytes 1-3/10"))
            self.assertIn("no-store", headers["Cache-Control"])
            self.assertEqual(self.call(base + "/video", who)[1], b"video")
            self.assertNotIn("detail", self.call("/api/jobs", who)[1][0])
            self.assertEqual(self.call(base + "/delete", who, {})[0], 200)
            self.assertEqual(self.call(base + "/preview", who)[0], 404)
            self.assertIn(job, queue.pending_cleanup())
