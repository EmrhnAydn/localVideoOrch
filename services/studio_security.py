"""Browser session and CLI authentication at the studio HTTP boundary."""
from http.cookies import SimpleCookie, CookieError
import hmac
from urllib.parse import parse_qs, urlsplit
from threading import Lock
from time import monotonic

from adapters.product_store import render_storage_budget


class RequestLimits:
    """Bound expensive actions per minute without persisting browser identifiers."""
    def __init__(self):
        self.minute = None
        self.counts = {}
        self.lock = Lock()

    def allow(self, key, maximum):
        with self.lock:
            minute = int(monotonic() // 60)
            if self.minute != minute:
                self.counts.clear()
                self.minute = minute
            if key not in self.counts and len(self.counts) >= 8192:
                return False
            count = self.counts.get(key, 0)
            if count >= maximum:
                return False
            self.counts[key] = count + 1
            return True


class StudioSecurity:
    def throttle(self, key, maximum):
        if self.server.request_limits.allow(key, maximum):
            return False
        self.json_reply(429, {"error": "Too many requests. Try again in a minute."})
        return True

    def cookie(self, key):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        return cookies[key].value if key in cookies else ""

    def session_cookie(self, key, value, age):
        self.send_header("Set-Cookie", f"{key}={value}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age={age}")

    def redirect(self, location, cookies=()):
        self.send_response(303)
        self.send_header("Location", location)
        for key, value, age in cookies:
            self.session_cookie(key, value, age)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def authorize(self, method, path):
        """Return True only when the request may proceed to application routes."""
        if not self.identity:
            if method == "GET" and path == "/api/session":
                self.json_reply(200, {"mode": "local", "user": None, "csrf": ""})
                return False
            return True
        from services.product_identity import SecurityError
        if method == "GET" and path in {"/auth/login", "/auth/callback"}:
            # The configured reverse proxy overwrites X-Real-IP. Cap total work independently.
            source = self.headers.get("X-Real-IP", self.client_address[0])
            if self.throttle(("login", source), 30) or self.throttle(("all-logins",), 200):
                return False
            query = parse_qs(urlsplit(self.path).query)
            try:
                if path == "/auth/login":
                    url, transaction = self.identity.begin(query.get("invite", [None])[0])
                    self.redirect(url, [("__Host-studio-login", transaction, 600)])
                else:
                    secret = self.identity.complete(query.get("code", [""])[0],
                                                    query.get("state", [""])[0], self.cookie("__Host-studio-login"))
                    self.redirect("/", [("__Host-studio-login", "", 0), ("__Host-studio", secret, 43200)])
            except SecurityError:
                self.redirect("/?signin=failed", [("__Host-studio-login", "", 0)])
            return False
        self.secret = self.cookie("__Host-studio")
        bearer = self.headers.get("Authorization", "")
        self.cli = bool(bearer)
        if self.cli:
            token = bearer.removeprefix("Bearer ") if bearer.startswith("Bearer ") else ""
            self.principal = self.identity.cli_session(token)
            if self.principal and path == "/auth/logout" and method == "POST":
                self.identity.logout_cli(token)
                self.json_reply(200, {})
                return False
        else:
            self.principal = self.identity.session(self.secret)
        if method == "GET" and path == "/api/session":
            user = {"name": self.principal["email"], "role": self.principal["role"]} if self.principal else None
            session = {"mode": "product", "user": user, "csrf": self.principal.get("csrf", "") if user else ""}
            if user:
                session["render_enabled"] = all(render_storage_budget())
            self.json_reply(200, session)
            return False
        if not self.principal:
            self.json_reply(401, {"error": "Sign in to open your workspace."})
            return False
        category = ("media" if path.endswith(("/video", "/preview")) else
                    "mutation" if method == "POST" else "query")
        if self.throttle((self.principal["account_id"], category),
                         {"media": 240, "mutation": 50, "query": 300}[category]):
            return False
        if self.cli and not (path == "/api/jobs" or path.startswith("/api/jobs/")):
            self.json_reply(403, {"error": "Open Account in the Studio to manage security."})
            return False
        if method == "POST" and not self.cli:
            if (self.headers.get("Origin") != self.identity.origin or
                    not hmac.compare_digest(self.headers.get("X-CSRF-Token", "").encode(),
                                            self.principal["csrf"].encode())):
                self.json_reply(403, {"error": "Refresh this page and try again."})
                return False
            self.principal = self.identity.session(self.secret, touch=True)
            if not self.principal:
                self.json_reply(401, {"error": "Sign in again to continue."})
                return False
        return True

    def account_action(self, method, path, payload):
        if path == "/api/sessions" and method == "GET":
            rows = self.identity.sessions(self.secret)
            self.json_reply(200, [dict(row, last_active=row["last_seen"]) for row in rows])
        elif path == "/auth/logout" and method == "POST":
            self.identity.logout(self.secret)
            self.clear_session()
        elif path == "/api/sessions/revoke" and method == "POST":
            if payload == {"all": True}:
                self.identity.logout(self.secret, all_sessions=True)
                self.clear_session()
            elif isinstance(payload.get("id"), str):
                self.identity.revoke(self.secret, payload["id"])
                self.json_reply(200, {})
            else:
                raise ValueError("Choose a session")
        elif path == "/api/cli-token" and method == "POST":
            self.json_reply(201, {"token": self.identity.issue_cli(self.secret)})
        elif path == "/api/invitations" and method == "POST":
            if self.principal["role"] != "admin":
                self.json_reply(403, {"error": "Administrator access required"})
            else:
                token = self.identity.invite(payload.get("email"), secret=self.secret)
                self.json_reply(201, {"url": self.identity.origin + "/auth/login?invite=" + token})
        elif path == "/api/account/delete" and method == "POST":
            if payload.get("confirm") is not True:
                raise ValueError("Confirm account deletion")
            owner = self.identity.request_erasure(self.secret)
            with self.repository(owner) as store:
                store.erase()
            self.identity.finish_erasure(owner)
            self.clear_session()
        else:
            return False
        return True

    def clear_session(self):
        self.send_response(200)
        self.session_cookie("__Host-studio", "", 0)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")
