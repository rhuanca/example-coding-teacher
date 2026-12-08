"""The app's own lock behind Cloudflare Access, and the Host allow-list."""

import json
import time
import unittest
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from coding_teacher.runner import ReviewRunner
from coding_teacher.web.access import HEADER, AccessDenied, AccessVerifier, certs_url
from coding_teacher.web.app import create_app
from tests.support import LADDER, FakeGenerator, FakeReviewer, make_suggest, memory_db
from tests.test_web import make_config

TEAM = "family.cloudflareaccess.com"
AUD = "aud-tag-for-tests"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(key=KEY, alg="RS256", **changes):
    now = int(time.time())
    claims = {"aud": [AUD], "iss": f"https://{TEAM}", "email": "dad@example.com",
              "iat": now, "exp": now + 600}
    claims.update(changes)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm=alg)


def verifier():
    return AccessVerifier(TEAM, AUD, key_for=lambda _token: KEY.public_key())


class VerifierTest(unittest.TestCase):
    def test_valid_assertion(self):
        self.assertEqual(verifier().verify(token()), "dad@example.com")

    def test_refused(self):
        now = int(time.time())
        cases = {
            "missing": None,
            "garbage": "not-a-jwt",
            "other application": token(aud=["someone-else"]),
            "other team": token(iss="https://evil.cloudflareaccess.com"),
            "expired": token(iat=now - 7200, exp=now - 3600),
            "no expiry": token(exp=None),
            "signed by another key": token(key=OTHER_KEY),
            "symmetric algorithm": jwt.encode(
                {"aud": [AUD], "iss": f"https://{TEAM}", "iat": now, "exp": now + 600},
                "x" * 32, algorithm="HS256"),
        }
        for name, value in cases.items():
            with self.subTest(name), self.assertRaises(AccessDenied), \
                    self.assertNoLogs("coding_teacher.web.access", "ERROR"):
                verifier().verify(value)

    def test_the_log_names_the_reason(self):
        with self.assertLogs("coding_teacher.web.access", "WARNING") as logs, \
                self.assertRaises(AccessDenied):
            verifier().verify(token(aud=["someone-else"]))
        self.assertIn("access token rejected: InvalidAudienceError", logs.output[0])



KID = "test-key-1"


def signed(key=KEY, kid=KID):
    now = int(time.time())
    claims = {"aud": [AUD], "iss": f"https://{TEAM}", "email": "dad@example.com",
              "iat": now, "exp": now + 600}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


def published_keys():
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    return {"keys": [{**jwk, "kid": KID, "alg": "RS256", "use": "sig"}]}


class PublishedKeysTest(unittest.TestCase):
    """The real key path: PyJWKClient with its download replaced."""

    def setUp(self):
        self.verifier = AccessVerifier(TEAM, AUD)

    def test_keys_come_from_the_team_domain(self):
        self.assertEqual(self.verifier.client.uri, f"https://{TEAM}/cdn-cgi/access/certs")
        self.assertEqual(certs_url(TEAM), self.verifier.client.uri)

    def test_valid_token_and_unknown_key(self):
        with mock.patch.object(jwt.PyJWKClient, "fetch_data", return_value=published_keys()):
            self.assertEqual(self.verifier.verify(signed()), "dad@example.com")
            with self.assertLogs("coding_teacher.web.access", "WARNING"), \
                    self.assertRaises(AccessDenied):
                self.verifier.verify(signed(key=OTHER_KEY, kid="unknown"))

    def test_download_failures_refuse_and_then_refuse_fast(self):
        for error in (jwt.PyJWKClientConnectionError("down"), ConnectionResetError("reset")):
            with self.subTest(error=type(error).__name__):
                verifier = AccessVerifier(TEAM, AUD)
                with mock.patch.object(jwt.PyJWKClient, "fetch_data",
                                       side_effect=error) as fetch:
                    with self.assertLogs("coding_teacher.web.access", "WARNING") as logs, \
                            self.assertRaises(AccessDenied):
                        verifier.verify(signed())
                    self.assertIn(type(error).__name__, logs.output[0])
                    calls = fetch.call_count
                    with self.assertRaises(AccessDenied):
                        verifier.verify(signed())
                    self.assertEqual(fetch.call_count, calls, "no second download right away")


class AppTestCase(unittest.TestCase):
    def app(self, access=None, **config):
        conn = memory_db()
        self.addCleanup(conn.close)
        runner = ReviewRunner(conn, FakeReviewer(), "m", 5, LADDER)
        return create_app(make_config(**config), conn, runner,
                          make_suggest(conn, FakeGenerator()), LADDER, access=access)

    def client(self, app, base_url="http://testserver"):
        client = TestClient(app, base_url=base_url, follow_redirects=False)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client


class AccessAppTest(AppTestCase):
    def setUp(self):
        app = self.app(verifier(), access_team_domain=TEAM, access_audience=AUD)
        self.client_ = self.client(app)

    def test_every_path_needs_the_assertion(self):
        for path in ["/", "/login", "/kid", "/parent", "/static/style.css"]:
            with self.subTest(path=path):
                r = self.client_.get(path)
                self.assertEqual(r.status_code, 403)
                self.assertIn("Cloudflare Access", r.text)
                self.assertEqual(r.headers["x-content-type-options"], "nosniff")

    def test_a_forged_assertion_is_refused(self):
        with self.assertLogs("coding_teacher.web.access", "WARNING"):
            r = self.client_.get("/login", headers={HEADER: token(key=OTHER_KEY)})
        self.assertEqual(r.status_code, 403)

    def test_the_real_assertion_opens_the_login_page(self):
        r = self.client_.get("/login", headers={HEADER: token()})
        self.assertEqual(r.status_code, 200)
        self.assertIn("password", r.text.lower())


class DefaultVerifierTest(AppTestCase):
    def test_settings_alone_turn_the_lock_on(self):
        # No verifier passed: the app builds its own from the settings. A request
        # without an assertion is refused before any key is downloaded.
        client = self.client(self.app(access_team_domain=TEAM, access_audience=AUD))
        self.assertEqual(client.get("/login").status_code, 403)

    def test_no_settings_no_lock(self):
        self.assertEqual(self.client(self.app()).get("/login").status_code, 200)

    def test_a_verifier_without_settings_is_a_mistake(self):
        with self.assertRaises(ValueError):
            self.app(verifier())


class AllowedHostTest(AppTestCase):
    def test_only_the_public_host_and_this_machine(self):
        app = self.app(public_url="https://teacher.example")
        self.assertEqual(self.client(app, "https://teacher.example").get("/login").status_code,
                         200)
        self.assertEqual(self.client(app, "http://127.0.0.1:8001").get("/login").status_code,
                         200)
        self.assertEqual(self.client(app, "https://evil.example").get("/login").status_code, 400)


if __name__ == "__main__":
    unittest.main()
