import base64
import json
from contextlib import closing
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from services.product_identity import Identity, Provider, SecurityError


class TestProvider:
    issuer = "https://login.example.test"

    def authorization(self, state, nonce, verifier):
        self.state = state
        return self.issuer + "/authorize"

    def exchange(self, code, nonce, verifier):
        return self.claims


class IdentityTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.provider = TestProvider()
        self.identity = Identity(Path(temp.name).resolve() / "identity", "https://studio.example.test", self.provider,
                                 "operator", "mfa", "phishing-resistant")

    def login(self, subject="operator", email="operator@example.test", acr="phishing-resistant",
              invite=None, verified=True):
        self.provider.claims = {"sub": subject, "email": email, "acr": acr, "email_verified": verified,
                                "auth_time": int(time.time())}
        _, cookie = self.identity.begin(invite)
        return self.identity.complete("code", self.provider.state, cookie)

    def test_bootstrap_and_invitation_require_assurance_and_verified_address(self):
        for subject, acr in [("stranger", "phishing-resistant"), ("operator", "mfa")]:
            with self.assertRaises(SecurityError):
                self.login(subject=subject, acr=acr)
        admin = self.login()
        invite = self.identity.invite("Person@example.test", secret=admin)
        for address, verified in [("other@example.test", True), ("Person@example.test", False)]:
            with self.assertRaises(SecurityError):
                self.login("new", address, "mfa", invite, verified)
        user = self.login("new", "Person@EXAMPLE.TEST", "mfa", invite)
        with self.assertRaises(SecurityError):
            self.login("another-id", "Person@example.test", "mfa", invite)
        with self.assertRaises(SecurityError):
            self.identity.invite("more@example.test", secret=user)
        original = self.identity.session(user)
        later = self.identity.session(self.login("new", "new-address@example.test", "mfa"))
        self.assertEqual(later["account_id"], original["account_id"])
        self.assertEqual(later["role"], "member")

    def test_bound_transaction_and_single_use_callback(self):
        self.provider.claims = {"sub": "operator", "acr": "phishing-resistant",
                                "email": "operator@example.test", "email_verified": True, "auth_time": int(time.time())}
        _, cookie = self.identity.begin()
        with self.assertRaises(SecurityError):
            self.identity.complete("code", self.provider.state, "wrong-cookie")
        self.identity.complete("code", self.provider.state, cookie)
        with self.assertRaises(SecurityError):
            self.identity.complete("code", self.provider.state, cookie)

    def test_idle_and_absolute_session_expiration(self):
        with patch("services.product_identity.time.time", return_value=10000):
            browser = self.login()
            token = self.identity.issue_cli(browser)
        with patch("services.product_identity.time.time", return_value=11799):
            self.assertIsNotNone(self.identity.session(browser))
        with patch("services.product_identity.time.time", return_value=11800):
            self.assertIsNone(self.identity.session(browser))
            self.assertIsNotNone(self.identity.cli_session(token))
        with patch("services.product_identity.time.time", return_value=53200):
            self.assertIsNone(self.identity.cli_session(token))

    def test_provider_authentication_time_required_at_login(self):
        claims = {"sub": "operator", "email": "operator@example.test", "email_verified": True,
                  "acr": "phishing-resistant"}
        with patch("services.product_identity.time.time", return_value=10000):
            for extra in ({}, {"auth_time": True}, {"auth_time": "9999"},
                          {"auth_time": 9700}, {"auth_time": 10001}):
                self.provider.claims = claims | extra
                _, cookie = self.identity.begin()
                with self.subTest(extra=extra), self.assertRaises(SecurityError):
                    self.identity.complete("code", self.provider.state, cookie)

    def test_foreign_revoke_cli_scope_and_logout(self):
        admin = self.login()
        invite = self.identity.invite("member@example.test", secret=admin)
        user = self.login("member", "member@example.test", "mfa", invite)
        other_id = self.identity.session(admin)["id"]
        self.assertFalse(self.identity.revoke(user, other_id))
        token = self.identity.issue_cli(admin)
        self.assertEqual(self.identity.cli_session(token)["role"], "member")
        self.assertIsNone(self.identity.session(token))
        self.assertIsNone(self.identity.cli_session(admin))
        self.assertEqual({row["kind"] for row in self.identity.sessions(admin)}, {"cli", "browser"})
        self.identity.logout(admin, all_sessions=True)
        self.assertIsNone(self.identity.session(admin))
        self.assertIsNone(self.identity.cli_session(token))
        self.assertIsNotNone(self.identity.session(user))

    def test_operator_reset_during_provider_exchange_prevents_session_issuance(self):
        def exchange(*args):
            self.identity.invalidate_credentials()
            return self.provider.claims

        with patch.object(self.provider, "exchange", side_effect=exchange):
            with self.assertRaises(SecurityError):
                self.login()
        with self.identity.database() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
        self.assertIsNotNone(self.identity.session(self.login()))

    def test_suspension_and_recovery(self):
        admin = self.login()
        with self.assertRaises(SecurityError):
            self.identity.set_enabled(self.identity.session(admin)["account_id"], False)
        invite = self.identity.invite("user@example.test")
        user = self.login("member", "user@example.test", "mfa", invite)
        account = self.identity.session(user)["account_id"]
        token = self.identity.issue_cli(user)
        self.identity.set_enabled(account, False)
        self.assertIsNone(self.identity.session(user))
        self.assertIsNone(self.identity.cli_session(token))
        with self.assertRaises(SecurityError):
            self.login("member", "user@example.test", "mfa")
        self.identity.set_enabled(account, True)
        self.assertIsNone(self.identity.session(user))
        self.assertIsNotNone(self.identity.session(self.login("member", "user@example.test", "mfa")))
        self.identity.invalidate_credentials()
        self.assertIsNone(self.identity.session(admin))

    def test_interrupted_erasure_is_retried_by_maintenance(self):
        from adapters.store import ProductStore
        from core.domain import Request
        from services.product_broker import Broker

        invite = self.identity.invite("user@example.test")
        self.provider.claims = {"sub": "member", "acr": "mfa", "auth_time": int(time.time()),
                                "email": "user@example.test", "email_verified": True}
        _, cookie = self.identity.begin(invite)
        secret = self.identity.complete("code", self.provider.state, cookie)
        owner = self.identity.session(secret)["account_id"]
        root = self.identity.path.parent.parent
        ProductStore.initialize(root)
        store = ProductStore(root, owner)
        with closing(store.db):
            job_id = store.submit(Request("My private prompt"), "plan")
            artifacts = root / "artifacts"
            (artifacts / job_id).mkdir(parents=True)
            (artifacts / job_id / "prompt.txt").write_text("My private prompt", encoding="utf-8")
            self.identity.request_erasure(secret)
            self.assertIsNone(self.identity.session(secret))
            address = r"\\.\pipe\studio-test-" + uuid4().hex if os.name == "nt" else str(root / "erase.sock")
            key = root / "key"
            key.write_bytes(os.urandom(32))
            with patch.dict(os.environ, STUDIO_WORKER_SOCKET=address, STUDIO_WORKER_KEY=str(key),
                            STUDIO_WORKER_SID=""):
                broker = Broker(root, artifacts)
                try:
                    broker.maintenance_pass(self.identity)
                    broker.maintenance_pass(self.identity)
                finally:
                    broker.listener.close()
            self.assertFalse(self.identity.pending_erasures())
            self.assertIsNone(self.identity.account(owner))
            self.assertIsNone(store.status(job_id))
            self.assertFalse((artifacts / job_id).exists())


class OIDCTests(unittest.TestCase):
    def setUp(self):
        try:
            import jwt
            from cryptography.hazmat.primitives.asymmetric import rsa
            from requests_oauthlib import OAuth2Session
        except ImportError:
            self.skipTest("Install requirements-product.txt for signed provider tests")
        self.jwt = jwt
        self.provider = Provider("https://studio.example.test", TestProvider.issuer, "client", "secret",
                                 "mfa", "phishing-resistant")
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        data = {"issuer": TestProvider.issuer, "authorization_endpoint": TestProvider.issuer + "/authorize",
                "token_endpoint": TestProvider.issuer + "/token", "jwks_uri": TestProvider.issuer + "/keys"}
        def metadata(url, **kwargs):
            from unittest.mock import Mock
            result = Mock()
            result.json.return_value = {"keys": [dict(jwk, kid="first", use="sig")]} if url.endswith("/keys") else data
            return result
        discovery = patch.object(self.provider.requests, "get", side_effect=metadata)
        discovery.start()
        self.addCleanup(discovery.stop)
        from requests import Response
        def token_response(request, **kwargs):
            self.token_request = request
            response = Response()
            response.status_code = 200
            response.request = request
            response.url = request.url
            response._content = json.dumps({"id_token": self.encoded, "access_token": "access",
                                            "token_type": "Bearer"}).encode()
            return response
        send = patch.object(OAuth2Session, "send", side_effect=token_response)
        send.start()
        self.addCleanup(send.stop)

    def exchange(self, **overrides):
        import time
        claims = dict(iss=TestProvider.issuer, sub="123", aud="client", nonce="nonce",
                      iat=int(time.time()), exp=int(time.time()) + 60)
        self.encoded = self.jwt.encode(dict(claims, **overrides), self.key, algorithm="RS256", headers={"kid":"first"})
        return self.provider.exchange("code", "nonce", "verifier")

    def test_s256_and_signed_callback(self):
        url = self.provider.authorization("state", "nonce", "verifier")
        params = parse_qs(urlsplit(url).query)
        challenge = base64.urlsafe_b64encode(sha256(b"verifier").digest()).decode().rstrip("=")
        self.assertEqual(params["code_challenge"], [challenge])
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(params["max_age"], ["0"])
        self.assertEqual(params["redirect_uri"], ["https://studio.example.test/auth/callback"])
        self.assertEqual(self.exchange()["sub"], "123")
        self.assertEqual(parse_qs(self.token_request.body)["code_verifier"], ["verifier"])

    def test_invalid_claims(self):
        for override in ({"aud": "another"}, {"iss": "https://other.test"}, {"exp": 1},
                         {"nonce": "bad"}, {"aud": ["client", "other"]}, {"azp": "other"}):
            with self.subTest(override=override), self.assertRaises((SecurityError, self.jwt.InvalidTokenError)):
                self.exchange(**override)
