import re
import time
import unittest

from fastapi.testclient import TestClient

from coding_teacher import db, service
from coding_teacher.config import Config
from coding_teacher.passwords import hash_password
from coding_teacher.runner import ReviewRunner
from coding_teacher.web.app import create_app
from tests.support import AIFailed, FakeGenerator, FakeReviewer, make_suggest, memory_db

PASSWORD = "dummy-pass"
PASSWORD_HASH = hash_password(PASSWORD)  # scrypt is slow; hash once for all tests


def make_config(**overrides) -> Config:
    values = dict(db_path=":memory:", session_secret="s" * 40, secure_cookies=False)
    values.update(overrides)
    return Config(**values)


class WebTestCase(unittest.TestCase):
    config_overrides: dict = {}

    def setUp(self):
        self.conn = memory_db()
        db.add_user(self.conn, "dad", "parent", PASSWORD_HASH)
        db.add_user(self.conn, "kid", "kid", PASSWORD_HASH)
        self.reviewer = FakeReviewer()
        config = make_config(**self.config_overrides)
        self.runner = ReviewRunner(self.conn, self.reviewer, "m", config.daily_llm_cap)
        self.generator = FakeGenerator()
        self.app = create_app(config, self.conn, self.runner,
                              make_suggest(self.conn, self.generator, config.daily_llm_cap))

    def tearDown(self):
        self.conn.close()

    def client(self) -> TestClient:
        client = TestClient(self.app, follow_redirects=False)
        client.__enter__()  # runs the lifespan, so background reviews have a loop
        self.addCleanup(client.__exit__, None, None, None)
        return client

    @staticmethod
    def csrf(client: TestClient, url: str) -> str:
        page = client.get(url, follow_redirects=True).text
        return re.search(r'name="_csrf" value="([^"]+)"', page).group(1)

    def login(self, username: str) -> TestClient:
        client = self.client()
        token = self.csrf(client, "/login")
        r = client.post("/login", data={"username": username, "password": PASSWORD, "_csrf": token})
        self.assertEqual(r.headers["location"], "/")
        return client

    def post(self, client: TestClient, url: str, page: str, **data):
        data["_csrf"] = self.csrf(client, page)
        return client.post(url, data=data)

    def wait_for_review(self, exercise_id: int) -> None:
        for _ in range(200):
            if service.get_exercise(self.conn, exercise_id).status != "reviewing":
                return
            time.sleep(0.01)
        self.fail("review did not finish")


class AccessTest(WebTestCase):
    def test_no_signup_route(self):
        paths = [getattr(r, "path", "") for r in self.app.routes]
        self.assertFalse([p for p in paths if re.search(r"sign|regist|user", p)], paths)

    def test_anonymous_goes_to_login(self):
        client = self.client()
        for url in ["/", "/kid", "/parent", "/kid/badge", "/parent/exercise/1"]:
            with self.subTest(url=url):
                self.assertEqual(client.get(url).headers["location"], "/login")

    def test_kid_cannot_open_parent_pages(self):
        client = self.login("kid")
        self.assertEqual(client.get("/parent").status_code, 403)
        r = client.post("/parent/exercises", data={"title": "t", "body": "b"})
        self.assertEqual(r.status_code, 403)

    def test_parent_cannot_open_kid_pages(self):
        self.assertEqual(self.login("dad").get("/kid").status_code, 403)

    def test_post_without_csrf_is_refused(self):
        client = self.login("dad")
        r = client.post("/parent/exercises", data={"title": "t", "body": "b"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(service.list_exercises(self.conn), [])

    def test_login_with_wrong_password(self):
        client = self.client()
        token = self.csrf(client, "/login")
        r = client.post("/login", data={"username": "kid", "password": "nope", "_csrf": token})
        self.assertEqual(r.headers["location"], "/login")
        self.assertIn("not right", client.get("/login").text)
        self.assertEqual(client.get("/kid").headers["location"], "/login")

    def test_changed_password_works_without_restart(self):
        client = self.client()  # the app is already running
        db.set_password(self.conn, "kid", hash_password("dummy-new1"))
        for password, where in (("dummy-pass", "/login"), ("dummy-new1", "/")):
            token = self.csrf(client, "/login")
            r = client.post("/login", data={"username": "kid", "password": password, "_csrf": token})
            self.assertEqual(r.headers["location"], where, password)

    def test_login_locks_after_five_failures(self):
        client = self.client()
        for _ in range(5):
            token = self.csrf(client, "/login")
            client.post("/login", data={"username": "kid", "password": "x", "_csrf": token})
        token = self.csrf(client, "/login")
        client.post("/login", data={"username": "kid", "password": PASSWORD, "_csrf": token})
        self.assertIn("Too many tries", client.get("/login").text)
        self.assertEqual(client.get("/kid").headers["location"], "/login")

    def test_logout(self):
        client = self.login("kid")
        self.post(client, "/logout", "/kid")
        self.assertEqual(client.get("/kid").headers["location"], "/login")

    def test_role_is_checked_before_the_form(self):
        # A kid's valid CSRF token on a parent POST, and a stranger's upload:
        # both are refused by the role check, before the form matters.
        kid = self.login("kid")
        token = self.csrf(kid, "/kid")
        r = kid.post("/parent/exercises", data={"title": "t", "body": "b", "_csrf": token})
        self.assertEqual(r.status_code, 403)
        r = self.client().post("/kid/exercise/1/submit",
                               files={"file": ("a.py", b"x" * 100_000, "text/x-python")})
        self.assertEqual(r.headers["location"], "/login")

    def test_security_headers(self):
        r = self.client().get("/login")
        self.assertIn("default-src 'self'", r.headers["content-security-policy"])
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")

    def test_api_docs_are_off(self):
        client = self.client()
        for url in ["/docs", "/redoc", "/openapi.json"]:
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 404)


class ThrottleTest(unittest.TestCase):
    def test_unknown_names_do_not_pile_up(self):
        from coding_teacher.web.auth import LoginThrottle

        throttle = LoginThrottle()
        for i in range(100):
            throttle.is_locked(f"name{i}")
        self.assertEqual(throttle._failures, {})


class SecureCookieTest(WebTestCase):
    config_overrides = {"secure_cookies": True}

    def test_session_cookie_flags(self):
        client = self.client()
        r = client.get("/login")
        cookie = r.headers["set-cookie"].lower()
        for flag in ["httponly", "secure", "samesite=lax"]:
            self.assertIn(flag, cookie)


class FlowTest(WebTestCase):
    def test_full_two_round_flow(self):
        dad, kid = self.login("dad"), self.login("kid")

        r = self.post(dad, "/parent/exercises", "/parent", title="Sum", body="Add 1 and 2.")
        self.assertEqual(r.headers["location"], "/parent", "back to the list, ready for another")
        self.assertIn("Added &#34;Sum&#34;", dad.get("/parent").text)
        ex = service.list_exercises(self.conn)[0].id
        today = kid.get("/kid").text
        self.assertIn("Sum", today)
        self.assertIn("New exercise", today)

        page = f"/kid/exercise/{ex}"
        self.post(kid, f"{page}/submit", page, code="x = 1 + 2\nprint(x)")
        self.assertIn("is looking at your code", kid.get(page).text)
        self.wait_for_review(ex)

        parent_page = dad.get(f"/parent/exercise/{ex}").text
        self.assertIn("Put lines 1-3 in a function (1).", parent_page)
        self.assertIn("Ready for you", dad.get("/parent").text)

        self.assertEqual(kid.get("/kid/badge").text, "")
        self.post(dad, f"/parent/exercise/{ex}/send", f"/parent/exercise/{ex}",
                  change=["Use a function.", "Rename x to total."])
        self.assertEqual(kid.get("/kid/badge").text, "1 new message")

        kid_page = kid.get(page).text
        self.assertIn("Change 1 of 2", kid_page)
        self.assertIn("Rename x to total.", kid_page)
        self.assertNotIn("why 1", kid_page, "the kid never sees the AI's notes")
        self.assertEqual(kid.get("/kid/badge").text, "", "opening the page marks it seen")

        self.post(kid, f"{page}/submit", page, code="def main():\n    total = 3\n")
        self.wait_for_review(ex)
        self.post(dad, f"/parent/exercise/{ex}/send", f"/parent/exercise/{ex}",
                  change=["Print the total.", ""])
        self.assertIn("Send your final code", kid.get(page).text)

        self.post(kid, f"{page}/submit", page, code="def main():\n    print(3)\n")
        done_page = kid.get(page).text
        self.assertIn("This exercise is finished", done_page)
        self.assertIn("you already did these", done_page, "old changes are put away")
        self.assertEqual(len(self.reviewer.calls), 2)
        self.assertEqual(service.get_exercise(self.conn, ex).status, "done")

    def test_file_upload(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "B")
        page = f"/kid/exercise/{ex}"
        kid.post(f"{page}/submit", data={"_csrf": self.csrf(kid, page), "code": ""},
                 files={"file": ("../../sum.py", b"print(1)\n", "text/x-python")})
        self.wait_for_review(ex)
        sub = service.submissions_for(self.conn, ex)[0]
        self.assertEqual((sub.code, sub.filename), ("print(1)\n", "sum.py"))

    def test_too_big_and_empty_code_refused(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "B")
        page = f"/kid/exercise/{ex}"
        r = self.post(kid, f"{page}/submit", page, code="x" * 20_001)
        self.assertEqual(r.status_code, 400)
        self.assertIn("too long", r.text)
        r = self.post(kid, f"{page}/submit", page, code="   ")
        self.assertIn("There is no code yet", r.text)
        self.assertEqual(service.submissions_for(self.conn, ex), [])

    def test_refused_code_is_kept_in_the_box(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "B")
        page = f"/kid/exercise/{ex}"
        r = kid.post(f"{page}/submit", data={"_csrf": self.csrf(kid, page), "code": "my_code = 1"},
                     files={"file": ("a.py", b"\xff\xfe", "text/x-python")})
        self.assertIn("not a Python text file", r.text)
        self.assertIn("my_code = 1</textarea>", r.text)

    def test_file_with_bom_is_cleaned(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "B")
        page = f"/kid/exercise/{ex}"
        kid.post(f"{page}/submit", data={"_csrf": self.csrf(kid, page)},
                 files={"file": ("a.py", b"\xef\xbb\xbfprint(1)\n", "text/x-python")})
        self.wait_for_review(ex)
        self.assertEqual(service.submissions_for(self.conn, ex)[0].code, "print(1)\n")

    def test_kid_cannot_submit_while_waiting(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "B")
        service.kid_submit(self.conn, ex, "x = 1", None)  # now reviewing
        page = f"/kid/exercise/{ex}"
        self.post(kid, f"{page}/submit", page, code="y = 2")
        self.assertIn("already sent", kid.get(page).text)
        self.assertEqual(len(service.submissions_for(self.conn, ex)), 1)

    def test_kid_code_is_escaped(self):
        dad, kid = self.login("dad"), self.login("kid")
        ex = service.create_exercise(self.conn, "T", "B")
        page = f"/kid/exercise/{ex}"
        self.post(kid, f"{page}/submit", page, code="print('<script>alert(1)</script>')")
        self.wait_for_review(ex)
        html = dad.get(f"/parent/exercise/{ex}").text
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)

    def test_parent_ask_again_and_mark_done(self):
        dad = self.login("dad")
        ex = service.create_exercise(self.conn, "T", "B")
        service.kid_submit(self.conn, ex, "x = 1", None)
        self.client()  # lifespan picks up the exercise left in `reviewing`
        self.wait_for_review(ex)
        self.assertEqual(len(self.reviewer.calls), 1, "restart re-queued the review")
        url = f"/parent/exercise/{ex}"
        self.post(dad, f"{url}/review-again", url)
        self.wait_for_review(ex)
        self.assertEqual(len(self.reviewer.calls), 2)
        self.post(dad, f"{url}/done", url)
        self.assertEqual(service.get_exercise(self.conn, ex).status, "done")

    def test_unknown_exercise_is_404(self):
        self.assertEqual(self.login("kid").get("/kid/exercise/999").status_code, 404)



class SuggestionWebTest(WebTestCase):
    def test_suggest_then_add_edited_and_discard(self):
        client = self.login("dad")
        r = self.post(client, "/parent/drafts", "/parent", topic="lists")
        self.assertEqual(r.headers["location"], "/parent#notice")
        self.assertEqual(self.generator.calls[0][2], "lists")
        page = client.get("/parent").text
        self.assertIn("The AI suggested 2 exercises", page)
        self.assertIn("Suggestion 1 of 2", page)
        self.assertIn("Why (only you see this): Practises loops (1).", page)
        self.assertIn("Suggest 2 more", page)
        first, second = service.open_drafts(self.conn)

        self.post(client, f"/parent/drafts/{first.id}/add", "/parent",
                  title="Evens", body="My own words.")
        exercise = service.list_exercises(self.conn)[0]
        self.assertEqual((exercise.title, exercise.body_md), ("Evens", "My own words."))
        self.assertIn("Added &#34;Evens&#34;", client.get("/parent").text)

        self.post(client, f"/parent/drafts/{second.id}/discard", "/parent")
        self.assertEqual(service.open_drafts(self.conn), [])
        page = client.get("/parent").text
        self.assertIn("Discarded &#34;Longest word 1&#34;", page)
        self.assertIn("No suggestions waiting.", page)

    def test_used_draft_is_refused(self):
        client = self.login("dad")
        self.post(client, "/parent/drafts", "/parent")
        draft = service.open_drafts(self.conn)[0]
        self.post(client, f"/parent/drafts/{draft.id}/discard", "/parent")
        r = self.post(client, f"/parent/drafts/{draft.id}/add", "/parent", title="t", body="b")
        self.assertEqual(r.status_code, 303)
        self.assertIn("already added or discarded", client.get("/parent").text)
        self.assertEqual(service.list_exercises(self.conn), [])

    def test_failure_is_shown(self):
        self.generator.fail_with = AIFailed("The AI service is busy.")
        client = self.login("dad")
        self.post(client, "/parent/drafts", "/parent")
        self.assertIn("The AI service is busy.", client.get("/parent").text)

    def test_kid_cannot_suggest(self):
        client = self.login("kid")
        r = client.post("/parent/drafts", data={"topic": "x"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.generator.calls, [])

    def test_csrf_needed(self):
        client = self.login("dad")
        r = client.post("/parent/drafts", data={"topic": "x"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.generator.calls, [])


class TaskTextTest(WebTestCase):
    def test_indented_lines_show_as_code(self):
        ex = service.create_exercise(self.conn, "T", "1. Copy this list:\n    nums = [1, 2]\n\nIt prints:\n    3")
        page = self.login("kid").get(f"/kid/exercise/{ex}").text
        self.assertIn('<p class="task-line">1. Copy this list:</p>', page)
        self.assertIn('<pre class="code task-code">nums = [1, 2]</pre>', page)
        self.assertIn('<pre class="code task-code">3</pre>', page)


class SuggestionCapTest(WebTestCase):
    config_overrides = {"daily_llm_cap": 0}

    def test_button_hidden_at_the_cap(self):
        page = self.login("dad").get("/parent").text
        self.assertNotIn("Suggest 2 exercises", page)
        self.assertIn("No AI calls left today.", page)


if __name__ == "__main__":
    unittest.main()
