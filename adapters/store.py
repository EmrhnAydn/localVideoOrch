from pathlib import Path
import os
import sqlite3
import uuid

from core.domain import Job, Request
from adapters.product_store import (APPLICATION_ID, AccountSuspended, IdempotencyConflict, JobRunning,
                                    ProductStore, QueueFull, ResourceNotFound)


class Store:
    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root / "jobs.sqlite", timeout=10)
        if self.db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID:
            self.db.close()
            raise ValueError("This is a product queue. Sign in through Frame Studio.")
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, mode TEXT NOT NULL, prompt TEXT NOT NULL,
            frames INTEGER NOT NULL, seed INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued', detail TEXT NOT NULL DEFAULT ''
        )""")

        if not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='chat_items'").fetchone():
            self.db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS chat_items (
                    seq INTEGER PRIMARY KEY, chat_id TEXT NOT NULL, job_id TEXT NOT NULL,
                    UNIQUE(chat_id, job_id));
                CREATE TRIGGER IF NOT EXISTS job_chat AFTER INSERT ON jobs BEGIN
                    INSERT INTO chat_items(chat_id,job_id) VALUES (NEW.id,NEW.id);
                END;
                INSERT OR IGNORE INTO chat_items(chat_id,job_id)
                    SELECT id,id FROM jobs WHERE NOT EXISTS
                    (SELECT 1 FROM chat_items WHERE job_id=jobs.id) ORDER BY jobs.rowid;
                COMMIT;
            """)

    def submit(self, request: Request, mode: str, chat_id=None) -> str:
        id = uuid.uuid4().hex
        with self.db:
            self.db.execute("INSERT INTO jobs(id,mode,prompt,frames,seed) VALUES(?,?,?,?,?)",
                            (id, mode, request.prompt, request.frames, request.seed))
            if chat_id is not None:
                self.require_chat(chat_id)
                self.db.execute("UPDATE chat_items SET chat_id=? WHERE job_id=?", (chat_id, id))
        return id

    def require_chat(self, chat_id):
        if not isinstance(chat_id, str) or not self.db.execute(
            "SELECT 1 FROM chat_items WHERE chat_id=? LIMIT 1", (chat_id,)
        ).fetchone():
            raise ValueError("Chat not found")

    def chats(self, search):
        match = "HAVING MAX(instr(lower(j.prompt), lower(?))) > 0" if search else ""
        rows = self.db.execute(f"""
            WITH history AS (
                SELECT i.chat_id, MAX(i.seq) AS last_seq, COUNT(*) AS count
                FROM chat_items i JOIN jobs j ON j.id=i.job_id
                GROUP BY i.chat_id {match}
            )
            SELECT h.chat_id AS id, j.prompt AS title, j.mode, j.frames, h.count
            FROM history h JOIN jobs j ON j.id=(
                SELECT job_id FROM chat_items WHERE chat_id=h.chat_id ORDER BY seq LIMIT 1
            )
            ORDER BY h.last_seq DESC""", (search,) if search else ())
        return [dict(row) for row in rows]

    def chat_jobs(self, chat_id):
        self.require_chat(chat_id)
        return [dict(row) for row in self.db.execute("""
            SELECT j.* FROM jobs j JOIN chat_items i ON i.job_id=j.id
            WHERE i.chat_id=? ORDER BY i.seq""", (chat_id,))]

    def original_chat(self, job_id):
        row = self.db.execute("SELECT chat_id FROM chat_items WHERE job_id=? ORDER BY seq LIMIT 1",
                              (job_id,)).fetchone()
        return row[0] if row else None

    def share(self, job_id, chat_id):
        with self.db:
            if chat_id is None:
                chat_id = uuid.uuid4().hex
            else:
                self.require_chat(chat_id)
            self.db.execute("INSERT OR IGNORE INTO chat_items(chat_id,job_id) VALUES(?,?)",
                            (chat_id, job_id))
        return chat_id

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

    def pending_modes(self):
        return [row[0] for row in self.db.execute(
            "SELECT DISTINCT mode FROM jobs WHERE status IN ('queued', 'running') "
            "AND mode IN ('plan', 'render')")]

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
