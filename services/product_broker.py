"""Authenticated, local-only job transport. Messages are length-bounded JSON."""
from contextlib import closing
import argparse
import json
import logging
from multiprocessing import AuthenticationError
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import time
from threading import BoundedSemaphore, Lock, Thread

from adapters.store import ProductStore
from adapters.worker_lock import worker_slot
from core.domain import Job, Request
from services.worker_transport import authenticate, connection, listener


def configuration():
    address = os.environ["STUDIO_WORKER_SOCKET"]
    if os.name == "nt":
        if not address.startswith("\\\\.\\pipe\\") or "/" in address or "\\" in address[9:]:
            raise ValueError("Choose a local Windows named pipe")
    elif not Path(address).is_absolute():
        raise ValueError("Choose an absolute Unix socket path")
    key = Path(os.environ["STUDIO_WORKER_KEY"]).read_bytes()
    if len(key) != 32:
        raise ValueError("Worker key file must contain 32 random bytes")
    return address, key


def receive(conn):
    return json.loads(conn.recv_bytes(65536))


def send(conn, data):
    conn.send_bytes(json.dumps(data).encode())


class Broker:
    def __init__(self, root, artifacts):
        self.root, self.artifacts = root, artifacts
        address, key = configuration()
        self.listener = listener(address)
        self.key = key
        self.connections = BoundedSemaphore(16)
        self.active = set()
        self.lock = Lock()

    def snapshot(self):
        with self.lock:
            return {mode: mode in self.active for mode in ("plan", "render")} | {"managed": False}

    def listen(self):
        while True:
            try:
                conn = self.listener.accept()
            except (EOFError, ConnectionError):
                continue
            except OSError:
                return
            self.dispatch(conn)

    def dispatch(self, conn):
        if not self.connections.acquire(blocking=False):
            conn.close()
            return
        Thread(target=self.authenticate_and_process, args=(conn,), daemon=True).start()

    def authenticate_and_process(self, conn):
        try:
            with closing(conn):
                authenticate(conn, self.key, server=True)
                self.process(conn)
        except (AuthenticationError, OSError, EOFError, ValueError):
            pass
        finally:
            self.connections.release()

    def process(self, conn):
        with conn:
            try:
                if not conn.poll(10):
                    return
                mode = receive(conn)
                if mode not in ("plan", "render"):
                    return
                with worker_slot(self.root, mode) as available:
                    if not available:
                        send(conn, None)
                        return
                    queue = ProductStore.worker(self.root, artifacts=self.artifacts)
                    with closing(queue.db):
                        queue.recover(mode)
                        job = queue.claim(mode)
                        if job is None:
                            send(conn, None)
                            return
                        with self.lock:
                            self.active.add(mode)
                        try:
                            send(conn, {"id": job.id, "request": vars(job.request)})
                            if not conn.poll(24 * 3600):
                                return
                            status, detail = receive(conn)
                            if status not in ("failed", "planned" if mode == "plan" else "completed"):
                                return
                            if not isinstance(detail, str) or len(detail) > 8192:
                                return
                            queue.finish(job.id, status, detail, claim_token=job.claim_token)
                            send(conn, True)
                        finally:
                            with self.lock:
                                self.active.discard(mode)
            except (EOFError, OSError, ValueError, TypeError):
                return

    def maintain(self, identity):
        while True:
            try:
                self.maintenance_pass(identity)
            except Exception:
                # Leave the durable work item for the next maintenance pass.
                logging.getLogger(__name__).exception("Product storage maintenance failed")
            time.sleep(60)

    def reconcile_erasures(self, identity):
        for owner in identity.pending_erasures():
            store = ProductStore(self.root, owner)
            with closing(store.db):
                store.erase()
            identity.finish_erasure(owner)

    def maintenance_pass(self, identity):
        self.reconcile_erasures(identity)
        queue = ProductStore.worker(self.root, artifacts=self.artifacts)
        with closing(queue.db):
            queue.expire()
            for job_id in queue.pending_cleanup():
                try:
                    self.cleanup(job_id)
                except (OSError, ValueError):
                    logging.getLogger(__name__).warning("Artifact cleanup pending for %s", job_id)
                else:
                    queue.finish_cleanup(job_id)

    def cleanup(self, job_id):
        if not re.fullmatch("[a-f0-9]{32}", job_id):
            raise ValueError("Invalid cleanup record")
        directory = self.artifacts / job_id
        if directory.resolve() != directory:
            raise ValueError("Unexpected artifact link")
        if directory.exists():
            shutil.rmtree(directory)
        previews = self.root / "previews"
        for clip in previews.glob(job_id + "-*.mp4"):
            clip.unlink(missing_ok=True)


def run_once(engine, mode):
    address, key = configuration()
    with connection(address, key) as conn:
        send(conn, mode)
        payload = receive(conn)
        if payload is None:
            return False
        if not isinstance(payload, dict) or not re.fullmatch("[a-f0-9]{32}", str(payload.get("id", ""))):
            raise ValueError("Invalid worker job identifier")
        job = Job(payload["id"], Request(**payload["request"]))
        try:
            detail = engine.run(job, mode)
            status = "planned" if mode == "plan" else "completed"
        except Exception as error:
            status, detail = "failed", str(error)
        if mode == "render":
            prepare_preview(job.id, status, detail)
        send(conn, [status, str(detail)[:8192]])
        receive(conn)
        return True


def prepare_preview(job_id, status, detail):
    """Convert media under worker privileges before releasing the render slot."""
    from services.studio_activity import gate_diagnosis
    from services.studio_playback import PlaybackCache, preview_source
    directory = Path(os.environ["ARTIFACT_DIR"]).resolve() / job_id
    if directory.resolve() != directory:
        return
    playback = PlaybackCache(directory / "previews")
    if not playback.ffmpeg:
        return
    record = {"mode": "render", "status": status, "detail": detail}
    try:
        source = preview_source(directory, record, gate_diagnosis(directory) if status == "failed" else None)
        if source:
            playback.prepare(job_id, source)
    except (OSError, ValueError, subprocess.SubprocessError):
        return


def main():
    parser = argparse.ArgumentParser(description="Generate a private shared worker key")
    parser.add_argument("key_file", type=Path)
    args = parser.parse_args()
    with os.fdopen(os.open(args.key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(secrets.token_bytes(32))


if __name__ == "__main__":
    main()
