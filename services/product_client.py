"""Member CLI transport. Credentials are bound to an exact HTTPS origin."""
from getpass import getpass
import os
from uuid import uuid4

from services.product_identity import https_url


class ProductClient:
    def __init__(self, origin, *, timeout=20):
        try:
            import keyring
            import requests
        except ImportError as exc:
            raise ValueError("Install requirements-product.txt for the private Studio CLI.") from exc
        self.origin = https_url(origin, origin=True)
        self.keys = keyring
        self.service = "Frame Studio " + self.origin
        self.http = requests.Session()
        self.http.trust_env = False
        self.http.verify = os.environ.get("STUDIO_CA_BUNDLE") or True
        self.timeout = timeout
        self.token = None

    def call(self, path, body=None, **headers):
        try:
            token = self.token or self.keys.get_password(self.service, "member")
        except self.keys.errors.KeyringError as exc:
            raise ValueError("Could not read the Studio credential from the OS credential store.") from exc
        if not token:
            raise ValueError("Run the login command to connect this CLI to your workspace.")
        response = self.http.request("GET" if body is None else "POST", self.origin + path,
                                     headers={"Authorization": "Bearer " + token, **headers},
                                     json=body, timeout=self.timeout, allow_redirects=False)
        if response.status_code == 404:
            return None
        if not 200 <= response.status_code < 300:
            raise ValueError(f"Studio refused the request (HTTP {response.status_code}).")
        return response.json()

    def login(self):
        print(f"Open {self.origin} and choose Account, then create a CLI credential.")
        self.token = getpass("Paste CLI credential (hidden): ").strip()
        if not self.token or not self.call("/api/session").get("user"):
            raise ValueError("Credential expired or invalid.")
        self.keys.set_password(self.service, "member", self.token)

    def logout(self):
        self.call("/auth/logout", {})
        self.keys.delete_password(self.service, "member")

    def submit(self, request, mode):
        return self.call("/api/jobs", dict(vars(request), mode=mode),
                         **{"Idempotency-Key": uuid4().hex})["id"]

    def recent(self, limit):
        return self.call(f"/api/jobs?limit={limit}")

    def status(self, job_id):
        return self.call("/api/jobs/" + self.identifier(job_id))

    def cancel(self, job_id):
        job_id = self.identifier(job_id)
        return self.call("/api/jobs/" + job_id + "/cancel", {})

    @staticmethod
    def identifier(value):
        import re
        if not re.fullmatch("[0-9a-f]{32}", value):
            raise ValueError("Invalid job ID")
        return value
