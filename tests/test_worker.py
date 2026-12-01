import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from adapters.store import Store
from core.domain import Request
from adapters.worker_lock import worker_slot
from services.studio_workers import StudioWorkers


class OneShotWorker(unittest.TestCase):
    def test_studio_observes_worker_ownership_for_each_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workers = StudioWorkers(root, root / "artifacts", managed=False)
            with worker_slot(root, "render") as acquired:
                self.assertTrue(acquired)
                self.assertEqual(workers.snapshot(), {"plan": False, "render": True, "managed": False})
            self.assertFalse(workers.active("render"))

    def test_empty_queue_and_recovery_preserve_other_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = Store(root)
            try:
                render = store.submit(Request("A boat moves"), "render")
                plan = store.submit(Request("Waves break"), "plan")
                store.claim("plan")
                subprocess.run(
                    [sys.executable, "-m", "services.worker", "--once", "--mode", "plan"],
                    env=dict(os.environ, STATE_DIR=directory, ARTIFACT_DIR=str(root / "artifacts")),
                    check=True, timeout=15,
                )
                self.assertEqual(store.status(plan)["status"], "failed")
                self.assertEqual(store.status(render)["status"], "queued")
                self.assertFalse((root / "artifacts").exists())
            finally:
                store.db.close()
