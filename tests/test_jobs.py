import tempfile
import unittest
from pathlib import Path

from adapters.store import Store
from core.jobs import Request, process_next


class RecordingEngine:
    def __init__(self, fail=False):
        self.fail = fail

    def run(self, job, mode):
        if self.fail:
            raise RuntimeError("quality gate rejected output")
        return job.id


class Lifecycle(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name))
        self.addCleanup(self.store.db.close)

    def test_modes_and_gate_failure(self):
        render = self.store.submit(Request("A train moves"), "render")
        plan = self.store.submit(Request("Waves break"), "plan")
        self.assertTrue(process_next(self.store, RecordingEngine(), "plan"))
        self.assertEqual(self.store.status(plan)["status"], "planned")
        self.assertEqual(self.store.status(render)["status"], "queued")
        self.assertFalse(process_next(self.store, RecordingEngine(), "plan"))
        process_next(self.store, RecordingEngine(fail=True), "render")
        self.assertEqual(self.store.status(render)["status"], "failed")

    def test_crash_after_claim(self):
        id = self.store.submit(Request("Waves break"), "render")
        self.store.claim("render")
        self.store.recover("plan")
        self.assertEqual(self.store.status(id)["status"], "running")
        self.store.recover("render")
        self.assertEqual(self.store.status(id)["status"], "failed")
        self.assertIsNone(self.store.claim("render"))

    def test_invalid_frame_count(self):
        with self.assertRaises(ValueError):
            Request("A train moves", frames=57)

    def test_chat_history_search_and_shared_job_identity(self):
        video = self.store.submit(Request("A boat sails"), "render")
        chat = self.store.submit(Request("Harbour shots"), "plan")
        followup = self.store.submit(Request("Evening light"), "plan", chat)
        self.store.share(video, chat)
        self.store.share(video, chat)
        self.assertEqual([row["id"] for row in self.store.chat_jobs(chat)], [chat, followup, video])
        self.assertEqual(self.store.original_chat(video), video)
        history = self.store.chats("")
        self.assertEqual([row["id"] for row in history], [chat, video])
        self.assertEqual(self.store.chats("EVENING"), [history[0]])
        self.assertEqual((history[0]["title"], history[0]["mode"], history[0]["count"]),
                         ("Harbour shots", "plan", 3))
        with self.assertRaises(ValueError):
            self.store.submit(Request("Missing chat"), "render", "missing")
        self.assertEqual(len(self.store.recent(10)), 3)

    def test_cancel_preserves_claim_and_history(self):
        first = self.store.submit(Request("Clouds move"), "plan")
        second = self.store.submit(Request("Waves break"), "plan")
        self.assertEqual(self.store.cancel(first)["status"], "cancelled")
        self.assertEqual(self.store.claim("plan").id, second)
        self.assertEqual(self.store.cancel(second)["status"], "running")
        self.assertIsNone(self.store.claim("plan"))
        self.assertEqual([row["id"] for row in self.store.recent(1)], [second])
        self.assertEqual(self.store.recent(2)[1]["status"], "cancelled")
        self.assertIsNone(self.store.cancel("unknown"))
