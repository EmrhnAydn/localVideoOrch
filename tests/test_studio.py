from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from services.web import StudioHandler, open_store


class Studio(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.repository = partial(open_store, self.root)
        handler = partial(StudioHandler, repository=self.repository, artifacts=self.root)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def call(self, path, payload=None, **headers):
        client = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            body = None if payload is None else json.dumps(payload)
            client.request("GET" if body is None else "POST", path, body,
                           {"Content-Type": "application/json", **headers})
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()

    def submit(self):
        status, data = self.call("/api/jobs", {"prompt": "Clouds move", "mode": "render"})
        self.assertEqual(status, 201)
        return json.loads(data)["id"]

    def test_queue_contract(self):
        self.assertEqual(self.call("/api/jobs", {"prompt": " "} )[0], 400)
        self.assertEqual(self.call("/api/jobs", {"prompt": "Clouds"}, Origin="https://other.test")[0], 403)
        job = self.submit()
        self.assertEqual(json.loads(self.call("/api/jobs")[1])[0]["id"], job)
        base = "/api/jobs/" + job
        self.assertEqual(self.call(base + "/video")[0], 404)
        self.assertEqual(json.loads(self.call(base + "/cancel", {})[1])["status"], "cancelled")

    def test_delivers_only_the_jobs_own_accepted_video(self):
        for outside in (False, True):
            job = self.submit()
            directory = self.root / job
            directory.mkdir()
            path = (self.root if outside else directory) / "video.avi"
            path.write_bytes(b"accepted video")
            with self.repository() as store:
                store.claim("render")
                store.finish(job, "completed", str(path))
            status, data = self.call(f"/api/jobs/{job}/video")
            self.assertEqual(status, 404 if outside else 200)
            if not outside:
                self.assertEqual(data, b"accepted video")
