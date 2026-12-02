"""Owner-scoped product queue. The offline queue has a separate schema."""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import uuid

from core.domain import Job, Request


APPLICATION_ID = 0x46535451
IMPORT_OWNER = "!legacy-import"


def render_storage_budget():
    """Reserved peak and minimum free bytes. Zero disables render admission."""
    try:
        return (max(0, int(os.environ.get("FRAME_STUDIO_RENDER_PEAK_BYTES", 0))),
                max(0, int(os.environ.get("FRAME_STUDIO_DISK_RESERVE_BYTES", 0))))
    except ValueError:
        return 0, 0


class ResourceNotFound(ValueError):
    pass


class QueueFull(ValueError):
    pass


class IdempotencyConflict(ValueError):
    pass


class JobRunning(ValueError):
    pass


class AccountSuspended(PermissionError):
    pass


def _member_id(owner):
    if not isinstance(owner, str) or not owner or owner == IMPORT_OWNER:
        raise ValueError("A member account is required")
    return owner


def _connect(root):
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "jobs.sqlite", timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _product_db(root):
    db = _connect(root)
    if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
        db.close()
        raise ValueError("Initialize the product queue before opening it")
    return db


_SCHEMA = [
    """CREATE TABLE product_jobs (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('plan','render')),
        prompt TEXT NOT NULL, frames INTEGER NOT NULL, seed INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN
            ('queued','running','planned','completed','failed','cancelled')),
        detail TEXT NOT NULL DEFAULT '', claim_token TEXT, request_key TEXT, fingerprint TEXT,
        reserved_bytes INTEGER NOT NULL DEFAULT 0, finished_at INTEGER,
        UNIQUE(owner,id), UNIQUE(owner,request_key))""",
    """CREATE TABLE product_chats (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, UNIQUE(owner,id))""",
    """CREATE TABLE product_items (
        seq INTEGER PRIMARY KEY, chat_id TEXT NOT NULL, job_id TEXT NOT NULL, owner TEXT NOT NULL,
        FOREIGN KEY(owner,chat_id) REFERENCES product_chats(owner,id) ON DELETE CASCADE
            DEFERRABLE INITIALLY DEFERRED,
        FOREIGN KEY(owner,job_id) REFERENCES product_jobs(owner,id) ON DELETE CASCADE
            DEFERRABLE INITIALLY DEFERRED,
        UNIQUE(chat_id,job_id))""",
    "CREATE INDEX product_recent ON product_jobs(owner)",
    "CREATE INDEX product_queue ON product_jobs(mode,status,owner)",
    "CREATE INDEX product_history ON product_items(owner,chat_id,seq)",
    "CREATE INDEX product_original ON product_items(owner,job_id,seq)",
    "CREATE TABLE suspended_owners(owner TEXT PRIMARY KEY)",
    "CREATE TABLE product_turns(owner TEXT NOT NULL, mode TEXT NOT NULL, turn INTEGER NOT NULL, PRIMARY KEY(owner,mode))",
    "CREATE TABLE cleanup_queue(id TEXT PRIMARY KEY)",
]


def _initialize(root, *, migrate):
    with closing(_connect(root)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        application_id = db.execute("PRAGMA application_id").fetchone()[0]
        if application_id == APPLICATION_ID:
            _maintenance_tables(db)
            return
        tables = {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if application_id or tables - {"jobs", "chat_items"}:
            raise ValueError("Unrecognized queue schema; select an empty product state directory")
        if tables and not migrate:
            raise ValueError("Offline queue found. Use an empty directory or explicitly migrate it.")
        for statement in _SCHEMA:
            db.execute(statement)
        if "jobs" in tables:
            # Never turn legacy path-like IDs into product file lookups.
            for row in db.execute("SELECT id,prompt,frames,seed FROM jobs"):
                if not isinstance(row["id"], str) or not re.fullmatch("[0-9a-f]{32}", row["id"]):
                    raise ValueError("Invalid legacy job identifier; inspect the offline backup")
                Request(row["prompt"], row["frames"], row["seed"])
            db.execute("""INSERT INTO product_jobs(id,owner,mode,prompt,frames,seed,status,detail,finished_at)
                SELECT id,?,mode,prompt,frames,seed,status,detail,
                       CASE WHEN status NOT IN ('queued','running') THEN CAST(strftime('%s','now') AS INTEGER) END
                FROM jobs ORDER BY rowid""", (IMPORT_OWNER,))
        if "chat_items" in tables:
            if db.execute("""SELECT 1 FROM chat_items i LEFT JOIN product_jobs j ON j.id=i.job_id
                    WHERE j.id IS NULL OR length(i.chat_id)!=32 OR i.chat_id GLOB '*[^0-9a-f]*'
                    LIMIT 1""").fetchone():
                raise ValueError("Invalid legacy chat link; inspect the offline backup")
            db.execute("INSERT INTO product_chats SELECT DISTINCT chat_id,? FROM chat_items", (IMPORT_OWNER,))
            db.execute("INSERT INTO product_items SELECT seq,chat_id,job_id,? FROM chat_items", (IMPORT_OWNER,))
            db.execute("DROP TABLE chat_items")
        # Older releases can have jobs without a chat record.
        for row in db.execute("""SELECT id FROM product_jobs j WHERE NOT EXISTS
                (SELECT 1 FROM product_items i WHERE i.job_id=j.id)""").fetchall():
            db.execute("INSERT INTO product_chats VALUES(?,?)", (row[0], IMPORT_OWNER))
            db.execute("INSERT INTO product_items(chat_id,job_id,owner) VALUES(?,?,?)",
                       (row[0], row[0], IMPORT_OWNER))
        if "jobs" in tables:
            db.execute("DROP TABLE jobs")
        # Legacy clients cannot write or discover private rows even if started with older code.
        db.execute("""CREATE VIEW jobs AS SELECT id,mode,prompt,frames,seed,status,detail
                   FROM product_jobs WHERE 0""")
        db.execute("CREATE VIEW chat_items AS SELECT seq,chat_id,job_id FROM product_items WHERE 0")
        db.execute(f"PRAGMA application_id={APPLICATION_ID}")
        _maintenance_tables(db)


def _maintenance_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS artifact_sizes (
        job_id TEXT PRIMARY KEY REFERENCES product_jobs(id) ON DELETE CASCADE, bytes INTEGER NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS erased_owners(owner TEXT PRIMARY KEY)")


class ProductStore:
    @staticmethod
    def initialize(root):
        _initialize(root, migrate=False)

    @staticmethod
    def migrate(root):
        _initialize(root, migrate=True)

    @staticmethod
    def assign(root, owner):
        _member_id(owner)
        with closing(_product_db(root)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            count = db.execute("SELECT COUNT(*) FROM product_jobs WHERE owner=?", (IMPORT_OWNER,)).fetchone()[0]
            if not count:
                raise ValueError("No unassigned imported jobs")
            # Migration is performed offline. A running legacy job no longer has a live claim.
            db.execute("""UPDATE product_jobs SET status='failed',detail='Worker interrupted',
                       finished_at=CAST(strftime('%s','now') AS INTEGER) WHERE owner=? AND status='running'""", (IMPORT_OWNER,))
            db.execute("""UPDATE product_jobs SET finished_at=CAST(strftime('%s','now') AS INTEGER)
                       WHERE owner=? AND finished_at IS NOT NULL""", (IMPORT_OWNER,))
            for table in ("product_jobs", "product_chats", "product_items"):
                db.execute(f"UPDATE {table} SET owner=? WHERE owner=?", (owner, IMPORT_OWNER))
            return count

    @staticmethod
    def worker(root, artifacts=None):
        return ProductWorkerStore(root, artifacts)

    def __init__(self, root: Path, owner_id: str):
        self.owner = _member_id(owner_id)
        self.db = _product_db(root)

    def _check_active(self):
        if self.db.execute("SELECT 1 FROM suspended_owners WHERE owner=?", (self.owner,)).fetchone():
            raise AccountSuspended("Account access has been suspended")

    def suspend(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("INSERT OR IGNORE INTO suspended_owners VALUES(?)", (self.owner,))
            self.db.execute("""UPDATE product_jobs SET status='cancelled',finished_at=CAST(strftime('%s','now') AS INTEGER)
                           WHERE owner=? AND status='queued'""", (self.owner,))

    def resume(self):
        with self.db:
            self.db.execute("DELETE FROM suspended_owners WHERE owner=?", (self.owner,))

    def erase(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("INSERT OR IGNORE INTO suspended_owners VALUES(?)", (self.owner,))
            self.db.execute("INSERT OR IGNORE INTO erased_owners VALUES(?)", (self.owner,))
            self.db.execute("""INSERT OR IGNORE INTO cleanup_queue SELECT id FROM product_jobs
                           WHERE owner=? AND status!='running'""", (self.owner,))
            self.db.execute("DELETE FROM product_jobs WHERE owner=? AND status!='running'", (self.owner,))
            self.db.execute("DELETE FROM product_turns WHERE owner=?", (self.owner,))
            _remove_empty_chats(self.db)

    def usage(self):
        row = self.db.execute("""SELECT count(*),coalesce(sum(s.bytes),0) FROM product_jobs j
            LEFT JOIN artifact_sizes s ON j.id=s.job_id WHERE j.owner=?""", (self.owner,)).fetchone()
        return {"jobs": row[0], "bytes": row[1]}

    def require_chat(self, chat_id):
        if not isinstance(chat_id, str) or not self.db.execute(
            "SELECT 1 FROM product_chats WHERE id=? AND owner=?", (chat_id, self.owner)
        ).fetchone():
            raise ResourceNotFound("Resource not found")

    def submit(self, request, mode, chat_id=None, idempotency_key=None):
        if mode not in ("plan", "render"):
            raise ValueError("Invalid job mode")
        if idempotency_key is not None and (not isinstance(idempotency_key, str) or
                not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", idempotency_key)):
            raise ValueError("Invalid idempotency key")
        if chat_id is not None and not isinstance(chat_id, str):
            raise ValueError("Invalid chat identifier")
        fingerprint = hashlib.sha256(json.dumps(
            [request.prompt, request.frames, request.seed, mode, chat_id]).encode()).hexdigest()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._check_active()
            if idempotency_key is not None:
                previous = self.db.execute("""SELECT id,fingerprint FROM product_jobs
                    WHERE owner=? AND request_key=?""", (self.owner, idempotency_key)).fetchone()
                if previous:
                    if previous["fingerprint"] != fingerprint:
                        raise IdempotencyConflict("This request key already identifies another submission")
                    return previous["id"]
            if chat_id is not None:
                self.require_chat(chat_id)
            queued = self.db.execute("""SELECT COUNT(*),COUNT(CASE WHEN owner=? AND mode=? THEN 1 END)
                FROM product_jobs WHERE status='queued' AND owner!=?""", (self.owner, mode, IMPORT_OWNER)).fetchone()
            global_limit = int(os.environ.get("FRAME_STUDIO_QUEUE_LIMIT", 64))
            if queued[0] >= global_limit or queued[1] >= (2 if mode == "render" else 8):
                raise QueueFull("The queue is full. Try again after a job starts.")
            job_id = uuid.uuid4().hex
            self.db.execute("""INSERT INTO product_jobs(id,owner,mode,prompt,frames,seed,request_key,fingerprint)
                VALUES(?,?,?,?,?,?,?,?)""", (job_id, self.owner, mode, request.prompt, request.frames,
                                              request.seed, idempotency_key, fingerprint))
            if chat_id is None:
                chat_id = job_id
                self.db.execute("INSERT INTO product_chats VALUES(?,?)", (chat_id, self.owner))
            self.db.execute("INSERT INTO product_items(chat_id,job_id,owner) VALUES(?,?,?)",
                            (chat_id, job_id, self.owner))
        return job_id

    def chats(self, search):
        prompt_join = "JOIN product_jobs j ON j.owner=i.owner AND j.id=i.job_id" if search else ""
        match = "HAVING MAX(instr(lower(j.prompt), lower(?))) > 0" if search else ""
        rows = self.db.execute(f"""
            WITH history AS (
                SELECT i.chat_id, MIN(i.seq) AS first_seq, MAX(i.seq) AS last_seq, COUNT(*) AS count
                FROM product_items i {prompt_join}
                WHERE i.owner=? GROUP BY i.chat_id {match}
            )
            SELECT h.chat_id AS id, j.prompt AS title, j.mode, j.frames, h.count
            FROM history h JOIN product_items i ON i.seq=h.first_seq
            JOIN product_jobs j ON j.owner=i.owner AND j.id=i.job_id
            ORDER BY h.last_seq DESC""", (self.owner, search) if search else (self.owner,))
        return [dict(row) for row in rows]

    def chat_jobs(self, chat_id):
        self.require_chat(chat_id)
        return [dict(row) for row in self.db.execute("""SELECT j.id,j.mode,j.prompt,j.frames,j.seed,j.status,j.detail
            FROM product_jobs j JOIN product_items i ON j.id=i.job_id AND j.owner=i.owner
            WHERE i.owner=? AND i.chat_id=? ORDER BY i.seq""", (self.owner, chat_id))]

    def original_chat(self, job_id):
        row = self.db.execute("SELECT chat_id FROM product_items WHERE owner=? AND job_id=? ORDER BY seq LIMIT 1",
                              (self.owner, job_id)).fetchone()
        if row is None:
            raise ResourceNotFound("Resource not found")
        return row[0]

    def share(self, job_id, chat_id):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._check_active()
            if not self.status(job_id):
                raise ResourceNotFound("Resource not found")
            if chat_id is None:
                chat_id = uuid.uuid4().hex
                self.db.execute("INSERT INTO product_chats VALUES(?,?)", (chat_id, self.owner))
            else:
                self.require_chat(chat_id)
            self.db.execute("INSERT OR IGNORE INTO product_items(chat_id,job_id,owner) VALUES(?,?,?)",
                            (chat_id, job_id, self.owner))
        return chat_id

    def status(self, job_id):
        row = self.db.execute("""SELECT id,mode,status,frames,seed,detail FROM product_jobs
            WHERE owner=? AND id=?""", (self.owner, job_id)).fetchone()
        return dict(row) if row else None

    def recent(self, limit):
        return [dict(row) for row in self.db.execute("""SELECT id,mode,status,prompt,frames,seed,detail
            FROM product_jobs WHERE owner=? ORDER BY rowid DESC LIMIT ?""", (self.owner, limit))]

    def cancel(self, job_id):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._check_active()
            self.db.execute("""UPDATE product_jobs SET status='cancelled',finished_at=CAST(strftime('%s','now') AS INTEGER)
                WHERE owner=? AND id=? AND status='queued'""", (self.owner, job_id))
            return self.status(job_id)

    def delete(self, job_id):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._check_active()
            job = self.status(job_id)
            if not job:
                raise ResourceNotFound("Resource not found")
            if job["status"] == "running":
                raise JobRunning("Wait until the job finishes before deleting it")
            self.db.execute("INSERT INTO cleanup_queue VALUES(?)", (job_id,))
            self.db.execute("DELETE FROM product_jobs WHERE owner=? AND id=?", (self.owner, job_id))
            _remove_empty_chats(self.db)


def _remove_empty_chats(db):
    db.execute("""DELETE FROM product_chats WHERE NOT EXISTS
        (SELECT 1 FROM product_items WHERE owner=product_chats.owner AND chat_id=product_chats.id)""")


class ProductWorkerStore:
    def __init__(self, root, artifacts):
        self.db = _product_db(root)
        self.artifacts = artifacts

    def claim(self, mode):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("""SELECT j.* FROM product_jobs j LEFT JOIN product_turns t
                ON t.owner=j.owner AND t.mode=j.mode WHERE j.status='queued' AND j.mode=? AND j.owner!=?
                AND NOT EXISTS (SELECT 1 FROM suspended_owners s WHERE s.owner=j.owner)
                ORDER BY coalesce(t.turn,0), j.rowid LIMIT 1""", (mode, IMPORT_OWNER)).fetchone()
            if row is None:
                return None
            peak = 0
            if mode == "render":
                peak, reserve = render_storage_budget()
                if peak <= 0 or reserve <= 0 or self.artifacts is None:
                    return None
                reserved = self.db.execute("SELECT coalesce(sum(reserved_bytes),0) FROM product_jobs").fetchone()[0]
                if shutil.disk_usage(self.artifacts).free < peak + reserve + reserved:
                    return None
            token = secrets.token_hex(32)
            self.db.execute("UPDATE product_jobs SET status='running',claim_token=?,reserved_bytes=? WHERE id=?",
                            (token, peak, row["id"]))
            self.db.execute("""INSERT OR REPLACE INTO product_turns(owner,mode,turn)
                SELECT ?,?,coalesce(max(turn),0)+1 FROM product_turns WHERE mode=?""", (row["owner"], mode, mode))
        return Job(row["id"], Request(row["prompt"], row["frames"], row["seed"]), token)

    def finish(self, id, status, detail, claim_token=None):
        size = 0
        if self.artifacts and re.fullmatch("[a-f0-9]{32}", id):
            base = self.artifacts / id
            if base.resolve() == base and base.is_dir():
                for directory, folders, files in os.walk(base):
                    parent = Path(directory)
                    folders[:] = [name for name in folders if (parent / name).resolve() == parent / name]
                    for name in files:
                        try:
                            size += (parent / name).lstat().st_size
                        except FileNotFoundError:
                            pass
        with self.db:
            changed = bool(self.db.execute("""UPDATE product_jobs SET status=?,detail=?,claim_token=NULL,
                reserved_bytes=0,finished_at=CAST(strftime('%s','now') AS INTEGER) WHERE id=? AND status='running' AND claim_token=?
                AND (?='failed' OR (mode='render' AND ?='completed') OR (mode='plan' AND ?='planned'))""",
                (status, detail, id, claim_token, status, status, status)).rowcount)
            if changed:
                self.db.execute("INSERT OR REPLACE INTO artifact_sizes VALUES(?,?)", (id, size))
            return changed

    def recover(self, mode):
        with self.db:
            self.db.execute("""UPDATE product_jobs SET status='failed',detail='Worker interrupted',claim_token=NULL,
                reserved_bytes=0,finished_at=CAST(strftime('%s','now') AS INTEGER) WHERE status='running' AND mode=? AND owner!=?""",
                (mode, IMPORT_OWNER))

    def pending_modes(self):
        return [row[0] for row in self.db.execute("""SELECT DISTINCT mode FROM product_jobs
            WHERE status IN ('queued','running') AND owner!=?""", (IMPORT_OWNER,))]

    def expire(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("""INSERT OR IGNORE INTO cleanup_queue SELECT id FROM product_jobs
                WHERE owner IN (SELECT owner FROM erased_owners) AND status!='running'""")
            self.db.execute("""INSERT OR IGNORE INTO cleanup_queue SELECT id FROM product_jobs
                WHERE owner!=? AND finished_at <= CAST(strftime('%s','now') AS INTEGER) - 86400 * CASE status WHEN 'failed' THEN 7 ELSE 30 END""",
                (IMPORT_OWNER,))
            self.db.execute("DELETE FROM product_jobs WHERE id IN (SELECT id FROM cleanup_queue)")
            _remove_empty_chats(self.db)

    def pending_cleanup(self):
        return [row[0] for row in self.db.execute("SELECT id FROM cleanup_queue ORDER BY rowid LIMIT 100")]

    def finish_cleanup(self, job_id):
        with self.db:
            self.db.execute("DELETE FROM cleanup_queue WHERE id=?", (job_id,))
