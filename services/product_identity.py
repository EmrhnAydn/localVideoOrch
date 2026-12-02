"""Private Studio identity store and confidential OpenID Connect client."""
import base64
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import secrets
import sqlite3
import time
from urllib.parse import urlsplit
from uuid import uuid4


class SecurityError(ValueError):
    """An identity operation was refused."""


FRESH_AUTH_SECONDS = 300


def digest(value):
    return sha256((value or "").encode()).hexdigest()


def mailbox(value):
    if not isinstance(value, str) or len(value) > 254 or value.count("@") != 1:
        raise SecurityError("Enter a valid email address.")
    local, domain = value.split("@")
    if not local or not domain or any(ord(c) < 33 or c.isspace() for c in value):
        raise SecurityError("Enter a valid email address.")
    return local + "@" + domain.casefold()


def https_url(value, *, origin=False):
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None or
            url.password is not None or url.query or url.fragment or
            (origin and url.path not in {"", "/"})):
        raise SecurityError("Configure an HTTPS address without credentials or query parameters.")
    return value.rstrip("/") if origin else value


class Provider:
    def __init__(self, origin, issuer, client_id, client_secret, member_acr, admin_acr):
        try:
            import jwt
            import requests
            from requests_oauthlib import OAuth2Session
        except ImportError as exc:
            raise SecurityError("Install requirements-product.txt to enable private accounts.") from exc
        self.jwt = jwt
        self.requests = requests
        self.client = OAuth2Session
        self.issuer = https_url(issuer)
        self.client_id = client_id
        self.client_secret = client_secret
        self.callback = origin + "/auth/callback"
        self.assurance = " ".join(dict.fromkeys([admin_acr, member_acr]))

    def metadata(self):
        url = self.issuer.rstrip("/") + "/.well-known/openid-configuration"
        response = self.requests.get(url, timeout=5, allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        if data["issuer"] != self.issuer:
            raise SecurityError("Provider discovery failed.")
        for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            https_url(data[name])
        return data

    def authorization(self, state, nonce, verifier):
        challenge = base64.urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
        with self.client(self.client_id, redirect_uri=self.callback, scope=["openid", "email"]) as client:
            url, _ = client.authorization_url(
                self.metadata()["authorization_endpoint"], state=state, nonce=nonce,
                code_challenge=challenge, code_challenge_method="S256", acr_values=self.assurance,
                max_age="0", prompt="login")
            return url

    def exchange(self, code, nonce, verifier):
        data = self.metadata()
        with self.client(self.client_id, redirect_uri=self.callback) as client:
            client.max_redirects = 0
            tokens = client.fetch_token(data["token_endpoint"], code=code, code_verifier=verifier,
                                        client_secret=self.client_secret, timeout=10)
        encoded = tokens["id_token"]
        header = self.jwt.get_unverified_header(encoded)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise SecurityError("Unsupported provider signing key.")
        response = self.requests.get(data["jwks_uri"], timeout=5, allow_redirects=False)
        response.raise_for_status()
        keys = self.jwt.PyJWKSet.from_dict(response.json())
        key = keys[header["kid"]]
        if key.key_type != "RSA" or key.public_key_use not in (None, "sig"):
            raise SecurityError("Invalid provider signing key.")
        claims = self.jwt.decode(encoded, key.key, algorithms=["RS256"], issuer=self.issuer,
                                 audience=self.client_id,
                                 options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]})
        if (claims["nonce"] != nonce or not isinstance(claims["sub"], str) or not claims["sub"] or
                claims.get("azp", self.client_id) != self.client_id or
                (isinstance(claims["aud"], list) and len(claims["aud"]) > 1 and "azp" not in claims)):
            raise SecurityError("Provider response could not be verified.")
        return claims


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, issuer TEXT NOT NULL, subject TEXT NOT NULL, email TEXT NOT NULL,
    role TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, UNIQUE(issuer, subject)
);
CREATE TABLE IF NOT EXISTS invitations (digest TEXT PRIMARY KEY, email TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS transactions (
    cookie TEXT PRIMARY KEY, state TEXT NOT NULL, nonce TEXT NOT NULL, verifier TEXT NOT NULL,
    invitation TEXT NOT NULL, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY, id TEXT UNIQUE NOT NULL, account_id TEXT NOT NULL REFERENCES accounts(id),
    kind TEXT NOT NULL, created INTEGER NOT NULL, last_seen INTEGER NOT NULL, expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS session_account ON sessions(account_id);
CREATE TABLE IF NOT EXISTS recent_auth (
    session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE, authenticated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS account_erasure (account_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS audit_events (
    seq INTEGER PRIMARY KEY, occurred INTEGER NOT NULL, actor TEXT, action TEXT NOT NULL, object_id TEXT
);
"""


class Identity:
    def __init__(self, directory, origin, provider, admin_subject, member_acr, admin_acr):
        self.origin = https_url(origin, origin=True)
        self.provider = provider
        self.admin_subject = admin_subject
        self.admin_acr = admin_acr
        self.member_acr = member_acr
        directory = Path(directory)
        if not directory.is_absolute():
            raise SecurityError("STUDIO_IDENTITY_DIR must be an absolute private directory.")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name != "nt" and directory.stat().st_mode & 0o077:
            raise SecurityError("Restrict STUDIO_IDENTITY_DIR to the Studio service account (mode 0700).")
        self.path = directory / "identity.sqlite"
        with self.database() as db:
            db.executescript(SCHEMA)

    @classmethod
    def from_env(cls):
        names = ("ORIGIN", "IDENTITY_DIR", "OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET",
                 "OIDC_ADMIN_SUBJECT", "OIDC_MEMBER_ACR", "OIDC_ADMIN_ACR")
        values = {name: os.environ.get("STUDIO_" + name, "").strip() for name in names}
        secret_file = os.environ.get("STUDIO_OIDC_CLIENT_SECRET_FILE")
        if secret_file:
            if values["OIDC_CLIENT_SECRET"]:
                raise SecurityError("Configure only one OIDC client secret source.")
            values["OIDC_CLIENT_SECRET"] = Path(secret_file).read_text(encoding="utf-8").strip()
        missing = ["STUDIO_" + name for name in names if not values[name]]
        if missing:
            raise SecurityError("Configure " + ", ".join(missing) + " before starting private Studio.")
        origin = https_url(values["ORIGIN"], origin=True)
        member, admin = values["OIDC_MEMBER_ACR"], values["OIDC_ADMIN_ACR"]
        if member == admin or any(c.isspace() for c in member + admin):
            raise SecurityError("Configure distinct single ACR values for member and administrator MFA.")
        provider = Provider(origin, values["OIDC_ISSUER"], values["OIDC_CLIENT_ID"],
                            values["OIDC_CLIENT_SECRET"], member, admin)
        return cls(values["IDENTITY_DIR"], origin, provider, values["OIDC_ADMIN_SUBJECT"], member, admin)

    @contextmanager
    def database(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def audit(db, actor, action, object_id=None):
        db.execute("INSERT INTO audit_events(occurred,actor,action,object_id) VALUES(?,?,?,?)",
                   (int(time.time()), actor, action, object_id))

    def begin(self, invite=None):
        cookie, state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
        try:
            url = self.provider.authorization(state, nonce, verifier)
        except Exception as exc:
            raise SecurityError("Sign-in is unavailable. Try again shortly.") from exc
        now = int(time.time())
        with self.database() as db:
            db.execute("DELETE FROM transactions WHERE expires<=?", (now,))
            db.execute("DELETE FROM sessions WHERE expires<=? OR (kind='browser' AND last_seen<=?)",
                       (now, now - 1800))
            db.execute("DELETE FROM invitations WHERE expires<=?", (now,))
            db.execute("DELETE FROM audit_events WHERE occurred<?", (now - 90 * 86400,))
            if db.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] >= 256:
                raise SecurityError("Too many pending sign-ins. Try again shortly.")
            db.execute("INSERT INTO transactions VALUES(?,?,?,?,?,?)",
                       (digest(cookie), digest(state), nonce, verifier, digest(invite), now + 300))
        return url, cookie

    def complete(self, code, state, transaction_cookie):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            tx = db.execute("SELECT * FROM transactions WHERE cookie=? AND state=? AND expires>?",
                            (digest(transaction_cookie), digest(state), time.time())).fetchone()
            if tx:
                # Consume the callback state, but keep the transaction revocable during provider I/O.
                db.execute("UPDATE transactions SET state='' WHERE cookie=?", (tx["cookie"],))
        try:
            if not tx or not code:
                raise SecurityError("Start a new sign-in.")
            claims = self.provider.exchange(code, tx["nonce"], tx["verifier"])
            return self._admit(claims, tx)
        except Exception as exc:
            with self.database() as db:
                if tx:
                    db.execute("DELETE FROM transactions WHERE cookie=?", (tx["cookie"],))
                self.audit(db, None, "login_refused")
            raise SecurityError("Sign-in was unsuccessful. Check your invitation and sign-in method.") from exc

    def _admit(self, claims, tx):
        subject = claims["sub"]
        authenticated = claims.get("auth_time")
        if type(authenticated) is not int or not 0 <= int(time.time()) - authenticated < FRESH_AUTH_SECONDS:
            raise SecurityError("Fresh provider authentication required.")
        email = claims.get("email")
        verified = claims.get("email_verified") is True and isinstance(email, str) and bool(email.strip())
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            consumed = db.execute("DELETE FROM transactions WHERE cookie=? AND state='' AND expires>?",
                                  (tx["cookie"], time.time()))
            if consumed.rowcount != 1:
                raise SecurityError("Start a new sign-in.")
            account = db.execute("SELECT * FROM accounts WHERE issuer=? AND subject=?",
                                 (self.provider.issuer, subject)).fetchone()
            admin = subject == self.admin_subject
            permitted = {self.admin_acr} if admin else {self.admin_acr, self.member_acr}
            if claims.get("acr") not in permitted or (account and not account["enabled"]):
                raise SecurityError("Access refused.")
            role = "admin" if admin else "member"
            if account:
                account_id = account["id"]
                if account["role"] != role:
                    db.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
                db.execute("UPDATE accounts SET role=?, email=? WHERE id=?",
                           (role, email if verified else account["email"], account_id))
            else:
                if not verified:
                    raise SecurityError("A verified email is required.")
                if not admin:
                    used = db.execute("DELETE FROM invitations WHERE digest=? AND email=? AND expires>?",
                                      (tx["invitation"], mailbox(email), time.time()))
                    if used.rowcount != 1:
                        raise SecurityError("Invitation required.")
                account_id = uuid4().hex
                db.execute("INSERT INTO accounts(id,issuer,subject,email,role) VALUES(?,?,?,?,?)",
                           (account_id, self.provider.issuer, subject, email, role))
            self.audit(db, account_id, "login")
            secret = self._issue(db, account_id, "browser")
            db.execute("""INSERT INTO recent_auth SELECT id,? FROM sessions WHERE digest=?""",
                       (authenticated, digest(secret)))
            return secret

    def request_erasure(self, secret):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            actor = self._require_fresh(db, secret)
            if actor["role"] == "admin":
                raise SecurityError("Sign out and sign back in to verify this member account.")
            owner = actor["account_id"]
            self._schedule_erasure(db, owner, actor["email"], owner)
            return owner

    def reapply_deletion(self, account_id):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            account = db.execute("SELECT email,role,subject FROM accounts WHERE id=? AND issuer=?",
                                 (account_id, self.provider.issuer)).fetchone()
            if not account or account["role"] != "member" or account["subject"] == self.admin_subject:
                raise SecurityError("Select an existing member account in the restored snapshot.")
            self._schedule_erasure(db, account_id, account["email"], "host-operator")

    def _schedule_erasure(self, db, owner, email, actor):
        db.execute("UPDATE accounts SET enabled=0 WHERE id=?", (owner,))
        db.execute("DELETE FROM sessions WHERE account_id=?", (owner,))
        db.execute("INSERT OR IGNORE INTO account_erasure VALUES(?)", (owner,))
        db.execute("DELETE FROM invitations WHERE email=?", (mailbox(email),))
        self.audit(db, actor, "account_deletion_requested", owner)

    def pending_erasures(self):
        with self.database() as db:
            return [row[0] for row in db.execute("SELECT account_id FROM account_erasure")]

    def finish_erasure(self, account_id):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("DELETE FROM account_erasure WHERE account_id=?", (account_id,)).rowcount:
                db.execute("DELETE FROM accounts WHERE id=? AND enabled=0", (account_id,))
                self.audit(db, account_id, "account_deleted")

    @staticmethod
    def _issue(db, account_id, kind):
        secret = secrets.token_urlsafe(32)
        now = int(time.time())
        db.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?,?)",
                   (digest(secret), uuid4().hex, account_id, kind, now, now, now + 43200))
        return secret

    def _lookup(self, db, secret, kind):
        if not isinstance(secret, str) or not 0 < len(secret) <= 128:
            return None
        now = int(time.time())
        return db.execute("""
            SELECT s.id,s.account_id,a.email,a.role FROM sessions s JOIN accounts a ON a.id=s.account_id
            WHERE s.digest=? AND s.kind=? AND s.expires>? AND (s.kind='cli' OR s.last_seen>?)
            AND a.enabled=1 AND a.issuer=? AND (a.role<>'admin' OR a.subject=?)""",
            (digest(secret), kind, now, now - 1800, self.provider.issuer, self.admin_subject)).fetchone()

    def session(self, secret, touch=False):
        with self.database() as db:
            row = self._lookup(db, secret, "browser")
            if not row:
                return None
            if touch:
                db.execute("UPDATE sessions SET last_seen=? WHERE id=?", (int(time.time()), row["id"]))
            return dict(row, csrf=digest("csrf:" + secret))

    def cli_session(self, token):
        with self.database() as db:
            row = self._lookup(db, token, "cli")
            return dict(row, role="member") if row else None

    def issue_cli(self, secret):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            actor = self._require_fresh(db, secret)
            self.audit(db, actor["account_id"], "cli_issued")
            return self._issue(db, actor["account_id"], "cli")

    def _require(self, db, secret):
        actor = self._lookup(db, secret, "browser")
        if not actor:
            raise SecurityError("Please sign in again.")
        return actor

    def _require_fresh(self, db, secret):
        actor = self._require(db, secret)
        now = int(time.time())
        if not db.execute(
            "SELECT 1 FROM recent_auth WHERE session_id=? AND authenticated_at>? AND authenticated_at<=?",
            (actor["id"], now - FRESH_AUTH_SECONDS, now),
        ).fetchone():
            raise SecurityError("Sign out and sign back in to verify this action.")
        return actor

    def sessions(self, secret):
        with self.database() as db:
            actor = self._require(db, secret)
            now = int(time.time())
            rows = db.execute("""SELECT id,kind,created,last_seen FROM sessions WHERE account_id=?
                AND expires>? AND (kind='cli' OR last_seen>?) ORDER BY created DESC,id""",
                (actor["account_id"], now, now - 1800))
            return [dict(row, current=row["id"] == actor["id"]) for row in rows]

    def revoke(self, secret, session_id):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            actor = self._require(db, secret)
            changed = db.execute("DELETE FROM sessions WHERE id=? AND account_id=?",
                                 (session_id, actor["account_id"])).rowcount
            if changed:
                self.audit(db, actor["account_id"], "session_revoked", session_id)
            return bool(changed)

    def logout(self, secret, all_sessions=False):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            actor = self._lookup(db, secret, "browser")
            if actor:
                if all_sessions:
                    db.execute("DELETE FROM sessions WHERE account_id=?", (actor["account_id"],))
                else:
                    db.execute("DELETE FROM sessions WHERE id=?", (actor["id"],))
                self.audit(db, actor["account_id"], "logout_all" if all_sessions else "logout")

    def logout_cli(self, token):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            actor = self._lookup(db, token, "cli")
            if actor:
                db.execute("DELETE FROM sessions WHERE id=?", (actor["id"],))
                self.audit(db, actor["account_id"], "cli_revoked")

    def invite(self, email, *, secret=None):
        email = mailbox(email)
        token = secrets.token_urlsafe(32)
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            actor_id = "host-operator"
            if secret is not None:
                actor = self._require_fresh(db, secret)
                if actor["role"] != "admin":
                    raise SecurityError("Administrator access required.")
                actor_id = actor["account_id"]
            db.execute("DELETE FROM invitations WHERE email=?", (email,))
            db.execute("INSERT INTO invitations VALUES(?,?,?)", (digest(token), email, int(time.time()) + 86400))
            self.audit(db, actor_id, "invited")
        return token

    def set_enabled(self, account_id, enabled):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
            if not row or (not enabled and row["role"] == "admin"):
                raise SecurityError("Select an existing member account.")
            if enabled and db.execute("SELECT 1 FROM account_erasure WHERE account_id=?", (account_id,)).fetchone():
                raise SecurityError("Deletion is already in progress.")
            db.execute("UPDATE accounts SET enabled=? WHERE id=?", (int(enabled), account_id))
            db.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
            self.audit(db, "host-operator", "enabled" if enabled else "suspended", account_id)

    def account(self, account_id):
        with self.database() as db:
            row = db.execute("SELECT id,email,role,enabled FROM accounts WHERE id=? AND issuer=?",
                             (account_id, self.provider.issuer)).fetchone()
            return dict(row) if row else None

    def accounts(self):
        with self.database() as db:
            rows = db.execute("SELECT id,email,role,enabled FROM accounts WHERE issuer=? ORDER BY email",
                              (self.provider.issuer,))
            return [dict(row) for row in rows]

    def record_event(self, actor_id, action, object_id=None):
        with self.database() as db:
            self.audit(db, actor_id, action, object_id)

    def audit_history(self, limit=100):
        with self.database() as db:
            return [dict(row) for row in db.execute(
                "SELECT occurred,actor,action,object_id FROM audit_events ORDER BY seq DESC LIMIT ?", (limit,))]

    def invalidate_credentials(self):
        with self.database() as db:
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM transactions")
            db.execute("DELETE FROM invitations")
            self.audit(db, "host-operator", "credentials_invalidated")
