from pathlib import Path
import os
import sqlite3
import uuid

from core.domain import Job, Request


class Store:
    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root / "jobs.sqlite", timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, mode TEXT NOT NULL, prompt TEXT NOT NULL,
            frames INTEGER NOT NULL, seed INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued', detail TEXT NOT NULL DEFAULT ''
        )""")

    def submit(self, request: Request, mode: str) -> str:
        id = uuid.uuid4().hex
        with self.db:
            self.db.execute("INSERT INTO jobs(id,mode,prompt,frames,seed) VALUES(?,?,?,?,?)",
                            (id, mode, request.prompt, request.frames, request.seed))
        return id

    def claim(self, mode: str) -> Job | None:
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute(
                "SELECT * FROM jobs WHERE status='queued' AND mode=? ORDER BY rowid LIMIT 1",
                (mode,)).fetchone()
            if row is None:
                return None
            self.db.execute("UPDATE jobs SET status='running' WHERE id=?", (row["id"],))
        return Job(row["id"], Request(row["prompt"], row["frames"], row["seed"]))

    def finish(self, id: str, status: str, detail: str):
        with self.db:
            self.db.execute("UPDATE jobs SET status=?, detail=? WHERE id=? AND status='running'",
                            (status, detail, id))

    def recover(self, mode: str):
        with self.db:
            self.db.execute("""UPDATE jobs SET status='failed', detail='Worker interrupted'
                               WHERE mode=? AND status='running'""", (mode,))

    def status(self, id: str):
        row = self.db.execute("SELECT id,mode,status,frames,seed,detail FROM jobs WHERE id=?",
                              (id,)).fetchone()
        return dict(row) if row else None

    def recent(self, limit: int):
        rows = self.db.execute("""SELECT id,mode,status,prompt,frames,seed,detail
                                  FROM jobs ORDER BY rowid DESC LIMIT ?""", (limit,))
        return [dict(row) for row in rows]

    def cancel(self, id: str):
        with self.db:
            self.db.execute("""UPDATE jobs SET status='cancelled'
                               WHERE id=? AND status='queued'""", (id,))
            return self.status(id)


def state_root():
    default = Path(__file__).resolve().parents[1] / ".state" if os.name == "nt" else Path("/state")
    return Path(os.environ.get("STATE_DIR", default))
