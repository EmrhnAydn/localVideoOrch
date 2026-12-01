from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from services.web import StudioHandler, open_store
from services.studio_activity import gate_diagnosis, render_activity
from services.studio_playback import preview_source


class Studio(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.repository = partial(open_store, self.root)
        handler = partial(StudioHandler, repository=self.repository, artifacts=self.root)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = False
        thread = Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def request(self, path, payload=None, **headers):
        client = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            body = None if payload is None else json.dumps(payload)
            client.request("GET" if body is None else "POST", path, body,
                           {"Content-Type": "application/json", **headers})
            response = client.getresponse()
            return response.status, response.read(), response.headers
        finally:
            client.close()

    def call(self, path, payload=None, **headers):
        status, data, _ = self.request(path, payload, **headers)
        return status, data

    def test_preview_byte_ranges(self):
        path = "/sailboat.mp4"
        status, clip, headers = self.request(path)
        self.assertEqual((status, headers["Accept-Ranges"]), (200, "bytes"))
        size = len(clip)
        for value, start, end in (("4-17", 4, 17), ("8-", 8, size - 1),
                                  ("-5", size - 5, size - 1)):
            with self.subTest(value=value):
                status, data, headers = self.request(path, Range="bytes=" + value)
                self.assertEqual(status, 206)
                self.assertEqual(headers["Content-Range"], f"bytes {start}-{end}/{size}")
                self.assertEqual(int(headers["Content-Length"]), end - start + 1)
                self.assertEqual(data, clip[start:end + 1])
        status, data, headers = self.request(path, Range=f"bytes={size}-")
        self.assertEqual((status, data, headers["Content-Range"]), (416, b"", f"bytes */{size}"))

    def test_diagnostics_only_read_single_link_regular_files(self):
        logs = self.root / "runs" / "first"
        logs.mkdir(parents=True)
        worker_log = self.root / "worker.log"
        worker_log.write_text("KAPI RED: gurultu=3 (<=2)")
        progress = logs / "ham_out_video_a1.txt"
        progress.write_text("minimax_h3 executing segment 1/2")
        self.assertIn("Noise score 3", gate_diagnosis(self.root))
        self.assertIn("Generating motion", render_activity(self.root))
        (self.root / "linked-worker").hardlink_to(worker_log)
        (self.root / "linked-progress").hardlink_to(progress)
        self.assertIsNone(gate_diagnosis(self.root))
        self.assertEqual(render_activity(self.root), "Running the video engine")

    def submit(self):
        status, data = self.call("/api/jobs", {"prompt": "Clouds move", "mode": "render"})
        self.assertEqual(status, 201)
        return json.loads(data)["id"]

    def test_only_quality_rejected_render_has_a_review_source(self):
        directory = self.root / "job"
        output = directory / "runs" / "native" / "video.avi"
        output.parent.mkdir(parents=True)
        output.write_bytes(b"retained output")
        record = {"mode": "render", "status": "failed"}
        timing = directory / "timing.json"
        timing.write_text('{"wrapper_exit": 5}')
        self.assertEqual(preview_source(directory, record, "Gate rejected"), output)
        self.assertIsNone(preview_source(directory, record, None))
        timing.write_text('{"wrapper_exit": 1}')
        self.assertIsNone(preview_source(directory, record, "Gate rejected"))
        record.update(status="completed", detail=str(output))
        self.assertEqual(preview_source(directory, record, None), output)
        record["detail"] = str(self.root / "outside.avi")
        self.assertIsNone(preview_source(directory, record, None))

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
