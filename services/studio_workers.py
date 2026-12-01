"""Launch one native worker for queued work; external deployments use the same locks."""
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
from threading import Event, Thread

from adapters.store import Store
from adapters.worker_lock import worker_slot


class StudioWorkers:
    def __init__(self, root, artifacts, managed):
        self.root = root
        self.artifacts = artifacts
        self.managed = managed
        self.stop = Event()
        self.children = {}
        self.thread = Thread(target=self.watch, daemon=True)

    def active(self, mode):
        with worker_slot(self.root, mode) as available:
            return not available

    def snapshot(self):
        return {mode: self.active(mode) for mode in ("plan", "render")} | {"managed": self.managed}

    def watch(self):
        store = Store(self.root)
        try:
            while not self.stop.is_set():
                try:
                    for mode in store.pending_modes():
                        child = self.children.get(mode)
                        if child and child.poll() is None:
                            continue
                        if not self.active(mode):
                            self.children[mode] = subprocess.Popen(
                                [sys.executable, "-m", "services.worker", "--once", "--mode", mode],
                                cwd=Path(__file__).resolve().parents[1],
                                env=dict(os.environ, STATE_DIR=str(self.root), ARTIFACT_DIR=str(self.artifacts)),
                            )
                except (OSError, sqlite3.Error) as error:
                    print(f"Worker dispatch: {error}", file=sys.stderr, flush=True)
                self.stop.wait(1)
        finally:
            store.db.close()
