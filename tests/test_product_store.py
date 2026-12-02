import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from adapters.product_store import (AccountSuspended, IdempotencyConflict, JobRunning, ProductStore,
                                    QueueFull, ResourceNotFound)
from adapters.store import Store
from core.domain import Request


class ProductQueue(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        ProductStore.initialize(self.root)
        self.a = self.member("alice")
        self.b = self.member("bob")
        self.worker = ProductStore.worker(self.root, artifacts=self.root)
        self.addCleanup(self.worker.db.close)

    def member(self, owner):
        store = ProductStore(self.root, owner)
        self.addCleanup(store.db.close)
        return store

    def test_ownership_including_hidden_chat_counts(self):
        private = self.a.submit(Request("secret"), "plan")
        public = self.b.submit(Request("other"), "plan")
        self.assertEqual(self.a.chats("other"), [])
        self.assertEqual([r["id"] for r in self.b.recent(100)], [public])
        self.assertIsNone(self.b.status(private))
        self.assertIsNone(self.b.cancel(private))
        for call in (lambda: self.b.chat_jobs(private), lambda: self.b.original_chat(private),
                     lambda: self.b.share(private, public), lambda: self.a.share(private, public),
                     lambda: self.b.submit(Request("join"), "plan", private), lambda: self.b.delete(private)):
            with self.assertRaises(ResourceNotFound):
                call()
        with self.assertRaises(sqlite3.IntegrityError), self.a.db:
            self.a.db.execute("INSERT INTO product_items(owner,job_id,chat_id) VALUES(?,?,?)", ("bob", private, public))

    def test_history_search_keeps_first_job_and_counts_every_item(self):
        chat = self.a.submit(Request("Harbour shots"), "plan")
        other = self.a.submit(Request("Open water"), "render")
        self.a.submit(Request("Evening light"), "render", chat)
        self.b.submit(Request("Evening elsewhere"), "plan")
        history = self.a.chats("")
        self.assertEqual([row["id"] for row in history], [chat, other])
        self.assertEqual(self.a.chats("EVENING"), [history[0]])
        self.assertEqual((history[0]["title"], history[0]["mode"], history[0]["count"]),
                         ("Harbour shots", "plan", 2))

    def test_concurrent_retries_and_limits(self):
        def submit(key):
            store = ProductStore(self.root, "bob")
            try:
                return store.submit(Request("rain"), "render", idempotency_key=key)
            except QueueFull:
                return None
            finally:
                store.db.close()
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(submit, ["retry"] * 4))
            self.assertEqual(len(set(ids)), 1)
            self.assertIsNotNone(ids[0])
            self.assertEqual(sum(x is not None for x in pool.map(submit, ["a", "b", "c"])), 1)
        with self.assertRaises(IdempotencyConflict):
            self.b.submit(Request("different"), "render", idempotency_key="retry")
        self.assertIsNotNone(self.a.submit(Request("other"), "render", idempotency_key="retry"))

    def test_suspend_claim_fairness_and_fencing(self):
        first = self.a.submit(Request("first"), "plan")
        second = self.a.submit(Request("second"), "plan")
        third = self.b.submit(Request("third"), "plan")
        claim = self.worker.claim("plan")
        self.assertEqual(claim.id, first)
        with self.assertRaises(JobRunning):
            self.a.delete(first)
        self.assertFalse(self.worker.finish(first, "planned", "ok", "wrong"))
        self.assertFalse(self.worker.finish(first, "completed", "wrong mode", claim.claim_token))
        self.assertTrue(self.worker.finish(first, "planned", "ok", claim.claim_token))
        self.assertEqual(self.worker.claim("plan").id, third)
        self.a.suspend()
        self.assertEqual(self.a.status(second)["status"], "cancelled")
        with self.assertRaises(AccountSuspended):
            self.a.submit(Request("more"), "plan")
        self.assertIsNone(self.worker.claim("plan"))
        self.a.resume()
        self.worker.recover("plan")
        self.assertEqual(self.b.status(third)["status"], "failed")
        self.assertFalse(self.worker.finish(third, "planned", "stale", claim.claim_token))

    def test_delete_expiry_and_disk_budget(self):
        job = self.a.submit(Request("expensive"), "render")
        with patch.dict(os.environ, FRAME_STUDIO_RENDER_PEAK_BYTES="1000", FRAME_STUDIO_DISK_RESERVE_BYTES=str(10**18)):
            self.assertIsNone(self.worker.claim("render"))
        with patch.dict(os.environ, FRAME_STUDIO_RENDER_PEAK_BYTES="1000", FRAME_STUDIO_DISK_RESERVE_BYTES="1000"):
            claim = self.worker.claim("render")
        self.assertTrue(self.worker.finish(job, "failed", "oops", claim.claim_token))
        with self.a.db:
            self.a.db.execute("UPDATE product_jobs SET finished_at=0 WHERE id=?", (job,))
        self.worker.expire()
        self.assertEqual(self.a.chats(""), [])
        self.assertIsNone(self.a.status(job))
        self.assertEqual(self.worker.pending_cleanup(), [job])
        self.worker.finish_cleanup(job)
        self.assertEqual(self.worker.pending_cleanup(), [])
        queued = self.a.submit(Request("queued"), "plan")
        self.a.delete(queued)
        self.assertEqual(self.worker.pending_cleanup(), [queued])

    def test_legacy_must_be_explicitly_imported_and_assigned_once(self):
        root = self.root / "old"
        old = Store(root)
        job = old.submit(Request("private history"), "plan")
        link = old.share(job, None)
        old.db.close()
        with self.assertRaises(ValueError):
            ProductStore.initialize(root)
        ProductStore.migrate(root)
        with self.assertRaises(ValueError):
            Store(root)
        worker = ProductStore.worker(root)
        self.addCleanup(worker.db.close)
        store = ProductStore(root, "alice")
        self.addCleanup(store.db.close)
        self.assertIsNone(worker.claim("plan"))
        self.assertEqual(store.recent(10), [])
        with self.assertRaises(sqlite3.OperationalError):
            store.db.execute("UPDATE jobs SET status='failed'")
        self.assertEqual(ProductStore.assign(root, "alice"), 1)
        self.assertEqual(store.chat_jobs(link)[0]["id"], job)
        self.assertEqual(worker.claim("plan").id, job)
        with self.assertRaises(ValueError):
            ProductStore.assign(root, "bob")
