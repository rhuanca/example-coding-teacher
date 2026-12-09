import asyncio
import re
import time
import unittest

from fastapi.testclient import TestClient

from coding_teacher import db, service
from coding_teacher.config import Config
from coding_teacher.passwords import hash_password
from coding_teacher.runner import ReviewRunner
from coding_teacher.web.app import create_app
from tests.support import (
    LADDER,
    AIFailed,
    FakeGenerator,
    FakeReviewer,
    make_suggest,
    memory_db,
)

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
        self.runner = ReviewRunner(self.conn, self.reviewer, "m", config.daily_llm_cap, LADDER)
        self.generator = FakeGenerator()
        self.app = create_app(config, self.conn, self.runner,
                              make_suggest(self.conn, self.generator, config.daily_llm_cap), LADDER)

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


class LadderWebTest(WebTestCase):
    """Phase B on the pages: the step on the path, the program, praise, 0 changes."""

    def setUp(self):
        super().setUp()
        self.dad = self.login("dad")

    def test_home_says_the_next_step(self):
        self.assertIn("Next step: L1 Basics · print and input · Predict",
                      self.dad.get("/parent").text)

    def test_suggest_for_a_chosen_skill_and_kind(self):
        self.post(self.dad, "/parent/drafts", "/parent", topic="trains", skill_id="elif",
                  kind="fix")
        target = self.generator.targets[0]
        self.assertEqual((target.skill_title, target.kind), ("elif", "fix"))
        page = self.dad.get("/parent").text
        self.assertIn("L2 Decisions · elif · Fix the bug", page)
        self.assertIn("The program that comes with it", page)
        self.assertIn("The bug (only you see this)", page)
        self.assertIn("Add all 2 as they are", page)

    def test_a_bad_skill_is_explained(self):
        self.post(self.dad, "/parent/drafts", "/parent", skill_id="nine")
        self.assertIn("That skill is not on the ladder.", self.dad.get("/parent").text)
        self.assertEqual(self.generator.calls, [])

    def test_add_all(self):
        self.post(self.dad, "/parent/drafts", "/parent")
        self.post(self.dad, "/parent/drafts/add-all", "/parent")
        self.assertEqual(service.open_drafts(self.conn), [])
        self.assertEqual(len(service.list_exercises(self.conn)), 2)
        self.assertIn("Added 2 exercises", self.dad.get("/parent").text)

    def test_adding_a_draft_keeps_the_parents_program(self):
        self.post(self.dad, "/parent/drafts", "/parent")
        draft = service.open_drafts(self.conn)[0]
        self.post(self.dad, f"/parent/drafts/{draft.id}/add", "/parent", title="t", body="b",
                  code="print(2)", answer="2")
        exercise = service.list_exercises(self.conn)[0]
        self.assertEqual((exercise.skill_id, exercise.kind, exercise.code, exercise.answer),
                         ("print_input", "predict", "print(2)", "2"))

    def test_manual_add_on_the_path(self):
        self.post(self.dad, "/parent/exercises", "/parent", title="Grades", body="Change it.",
                  skill_id="elif", kind="modify", code="x = 1\nprint(x)", answer="")
        exercise = service.list_exercises(self.conn)[0]
        self.assertEqual((exercise.skill_id, exercise.kind, exercise.code),
                         ("elif", "modify", "x = 1\nprint(x)"))
        self.assertIn("L2 Decisions · elif · Change it", self.dad.get("/parent").text)

    def test_manual_add_refuses_a_missing_program_or_bad_choice(self):
        self.post(self.dad, "/parent/exercises", "/parent", title="t", body="b", kind="fix")
        self.assertIn("A Fix the bug exercise is not complete: no program.",
                      self.dad.get("/parent").text)
        self.post(self.dad, "/parent/exercises", "/parent", title="t", body="b", kind="predict",
                  code="print(1)")
        self.assertIn("A Predict exercise is not complete: no answer.",
                      self.dad.get("/parent").text)
        self.post(self.dad, "/parent/exercises", "/parent", title="t", body="b", skill_id="nine")
        self.assertIn("Choose a skill and a kind from the lists.", self.dad.get("/parent").text)
        self.assertEqual(service.list_exercises(self.conn), [])

    def test_kid_sees_the_program_but_never_the_answer(self):
        ex = service.create_exercise(self.conn, "Grades", "Fix it.", skill_id="elif", kind="fix",
                                     code="if x == 1:\n    print('one')",
                                     answer="ANSWER-FOR-DAD", note="NOTE-FOR-DAD")
        kid_page = self.login("kid").get(f"/kid/exercise/{ex}").text
        self.assertIn("The program", kid_page)
        self.assertIn("print(&#39;one&#39;)", kid_page)
        self.assertNotIn("ANSWER-FOR-DAD", kid_page)
        self.assertNotIn("NOTE-FOR-DAD", kid_page)
        parent_page = self.dad.get(f"/parent/exercise/{ex}").text
        self.assertIn("ANSWER-FOR-DAD", parent_page)
        self.assertIn("NOTE-FOR-DAD", parent_page)

    def test_praise_and_no_change(self):
        self.runner._review_fn = FakeReviewer(changes=0)
        ex = service.create_exercise(self.conn, "Sum", "Add.")
        kid = self.login("kid")
        page = f"/kid/exercise/{ex}"
        self.post(kid, f"{page}/submit", page, code="print(3)")
        self.wait_for_review(ex)
        parent_page = self.dad.get(f"/parent/exercise/{ex}").text
        self.assertIn("The AI suggests no change", parent_page)
        self.assertIn("Line 3 adds the numbers correctly (1).", parent_page)
        self.post(self.dad, f"/parent/exercise/{ex}/send", f"/parent/exercise/{ex}",
                  praise="Line 1 prints the total.")
        kid_page = kid.get(page).text
        self.assertIn('<p class="praise">Line 1 prints the total.</p>', kid_page)
        self.assertNotIn("Change 1", kid_page)

    def test_praise_comes_before_the_changes(self):
        ex = service.create_exercise(self.conn, "Sum", "Add.")
        kid = self.login("kid")
        page = f"/kid/exercise/{ex}"
        self.post(kid, f"{page}/submit", page, code="print(3)")
        self.wait_for_review(ex)
        self.post(self.dad, f"/parent/exercise/{ex}/send", f"/parent/exercise/{ex}",
                  praise="Good line 1.", change=["Rename x.", ""])
        kid_page = kid.get(page).text
        self.assertLess(kid_page.index("Good line 1."), kid_page.index("Change 1 of 1"))
        self.assertIn("Good line 1.", self.dad.get(f"/parent/exercise/{ex}").text)


class ParentPagesTest(WebTestCase):
    """Phase C: Plan, History, Progress and "solved on his own?"."""

    def setUp(self):
        super().setUp()
        self.dad = self.login("dad")

    def reviewed_make(self, skill_id="elif"):
        ex = service.create_exercise(self.conn, "Grades", "Write it.", skill_id=skill_id)
        service.kid_submit(self.conn, ex, "x = 1", None)
        asyncio.run(service.run_review(self.conn, FakeReviewer(), ex, "m", 50, LADDER))
        return ex

    def test_menu_on_every_parent_page(self):
        for url in ("/parent", "/parent/plan", "/parent/history", "/parent/progress"):
            with self.subTest(url=url):
                page = self.dad.get(url).text
                for link in ('href="/parent/plan"', 'href="/parent/history"',
                             'href="/parent/progress"'):
                    self.assertIn(link, page)

    def test_kid_cannot_open_the_parent_pages(self):
        kid = self.login("kid")
        for url in ("/parent/plan", "/parent/history", "/parent/progress"):
            with self.subTest(url=url):
                self.assertEqual(kid.get(url).status_code, 403)

    def test_plan_shows_levels_skills_and_the_next_step(self):
        page = self.dad.get("/parent/plan").text
        self.assertIn("L1 Basics · now", page)
        self.assertIn("I can choose between more than two cases with elif.", page)
        self.assertIn("Next step: L1 Basics · print and input · Predict", page)
        self.assertIn("[ ] Predict", page)

    def test_mark_a_level_known_then_unmark_a_skill(self):
        self.post(self.dad, "/parent/plan/mark", "/parent/plan", id="L1", mark="known")
        page = self.dad.get("/parent/plan").text
        self.assertIn("Marked L1 Basics as known.", page)
        self.assertIn("L2 Decisions · now", page)
        self.assertIn("Knows it (you marked it)", page)
        self.post(self.dad, "/parent/plan/mark", "/parent/plan", id="variables", mark="none")
        self.assertEqual(len(service.skill_marks(self.conn)[0]), 5)

    def test_skip_to_make(self):
        self.post(self.dad, "/parent/plan/mark", "/parent/plan", id="print_input",
                  mark="skip_to_make")
        self.assertIn("Next step: L1 Basics · print and input · Make it",
                      self.dad.get("/parent/plan").text)

    def test_bad_marks_are_refused(self):
        for data in ({"id": "nine", "mark": "known"}, {"id": "elif", "mark": "maybe"}):
            with self.subTest(data=data):
                self.post(self.dad, "/parent/plan/mark", "/parent/plan", **data)
                self.assertIn("Choose a skill or level", self.dad.get("/parent/plan").text)
        self.assertEqual(service.skill_marks(self.conn), (set(), set()))

    def test_marking_needs_csrf(self):
        r = self.dad.post("/parent/plan/mark", data={"id": "L1", "mark": "known"})
        self.assertEqual(r.status_code, 403)

    def test_done_asks_on_his_own_prefilled(self):
        ex = self.reviewed_make()
        page = self.dad.get(f"/parent/exercise/{ex}").text
        self.assertIn("Did he solve it on his own?", page)
        self.assertIn('value="yes" checked', page)
        self.post(self.dad, f"/parent/exercise/{ex}/done", f"/parent/exercise/{ex}", on_own="no")
        exercise = service.get_exercise(self.conn, ex)
        self.assertEqual((exercise.status, exercise.on_own), ("done", False))
        self.assertIn('value="no" checked', self.dad.get(f"/parent/exercise/{ex}").text)

    def test_done_without_an_answer_is_refused(self):
        ex = self.reviewed_make()
        self.post(self.dad, f"/parent/exercise/{ex}/done", f"/parent/exercise/{ex}")
        self.assertEqual(service.get_exercise(self.conn, ex).status, "awaiting_parent")

    def test_final_version_waits_on_home_until_answered(self):
        ex = self.reviewed_make()
        service.mark_done(self.conn, ex)  # as the kid's final version does
        self.assertIn("finished: did he solve it on his own?", self.dad.get("/parent").text)
        self.post(self.dad, f"/parent/exercise/{ex}/on-own", f"/parent/exercise/{ex}",
                  on_own="yes")
        self.assertTrue(service.get_exercise(self.conn, ex).on_own)
        self.assertNotIn("did he solve it on his own?", self.dad.get("/parent").text)

    def test_on_own_refused_where_not_asked(self):
        ex = service.create_exercise(self.conn, "Pasted", "B")
        self.post(self.dad, f"/parent/exercise/{ex}/on-own", f"/parent/exercise/{ex}",
                  on_own="yes")
        self.assertIn("does not ask", self.dad.get(f"/parent/exercise/{ex}").text)

    def test_history_and_home_split_open_and_finished(self):
        done = self.reviewed_make()
        service.send_feedback(self.conn, done, ["Rename x.", ""], "Good.")
        service.mark_done(self.conn, done)
        service.set_on_own(self.conn, done, True)
        open_ex = service.create_exercise(self.conn, "Still open", "B")
        home = self.dad.get("/parent").text
        self.assertIn(f'/parent/exercise/{open_ex}"', home)
        self.assertNotIn(f'/parent/exercise/{done}"', home)
        history = self.dad.get("/parent/history").text
        self.assertIn(f'/parent/exercise/{done}"', history)
        self.assertIn("<td>structure</td>", history)
        self.assertIn("<td>yes</td>", history)
        self.assertNotIn("Still open", history)

    def test_progress_page(self):
        ex = self.reviewed_make()
        service.send_feedback(self.conn, ex, ["Rename x.", "Name it."])
        service.mark_done(self.conn, ex)
        service.set_on_own(self.conn, ex, True)
        page = self.dad.get("/parent/progress").text
        self.assertIn("On his own: 1 of 1", page)
        self.assertIn('<meter id="own-L2" min="0" max="1" value="1">', page)
        self.assertIn("<td>structure</td>", page)
        self.assertIn("No reviews yet.", page)
        self.assertIn("Week of", page)

    def test_empty_pages(self):
        self.assertIn("No finished exercises yet.", self.dad.get("/parent/history").text)
        page = self.dad.get("/parent/progress").text
        self.assertIn("No Make-it exercises finished yet.", page)
        self.assertIn("No changes sent yet.", page)


class KidPagesTest(WebTestCase):
    """Phase D: the kid answers Predict and Order the lines, sees his path, and can
    move an exercise to tomorrow."""

    PROGRAM = "total = 0\nfor n in [1, 2]:\n    total += n\nprint(total)"

    def setUp(self):
        super().setUp()
        self.notes = []

        async def note(text):
            self.notes.append(text)

        self.runner.on_note = note
        self.kid = self.login("kid")

    def make(self, kind, **extra):
        values = dict(skill_id="elif", kind=kind, code=self.PROGRAM, answer="3")
        values.update(extra)
        return service.create_exercise(self.conn, f"A {kind}", "Read it.", **values)

    def page(self, ex):
        return self.kid.get(f"/kid/exercise/{ex}").text

    def wait_for_notes(self, count):
        for _ in range(200):
            if len(self.notes) >= count:
                return
            time.sleep(0.01)
        self.fail(f"expected {count} notes, got {self.notes}")

    def test_where_on_the_path(self):
        page = self.page(self.make("fix", answer="bug"))
        self.assertIn("Decisions · elif", page)
        self.assertIn("Fix the bug (now)", page)
        self.assertIn("Today you practise: I can choose between more than two cases with elif.",
                      page)
        self.assertIn("Words and an example", page)
        self.assertIn("<code>elif</code>", page)

    def test_fix_starts_with_the_program_in_the_box(self):
        page = self.page(self.make("fix", answer="bug"))
        self.assertIn('aria-describedby="code-hint">total = 0', page)

    def test_predict(self):
        ex = self.make("predict")
        page = self.page(ex)
        self.assertIn("What will it print?", page)
        self.assertNotIn("Send your code", page)
        self.assertNotIn(">3<", page, "the answer is not on the page before he answers")
        self.post(self.kid, f"/kid/exercise/{ex}/predict", f"/kid/exercise/{ex}", prediction="4")
        page = self.page(ex)
        self.assertIn("Your answer and what Python prints", page)
        self.assertIn('<span class="diff">4</span>', page)
        self.assertIn('<span class="diff">3</span>', page)
        self.assertIn("The first difference is on line 1.", page)
        self.assertIn("This exercise is finished", page)
        self.post(self.kid, f"/kid/exercise/{ex}/ran", f"/kid/exercise/{ex}", same="no")
        self.assertIn("You ran the program on your computer", self.page(ex))
        self.wait_for_notes(1)
        self.assertIn("printed something different", self.notes[0])
        parent = self.login("dad").get(f"/parent/exercise/{ex}").text
        self.assertIn("he says it printed something else", parent)

    def test_empty_prediction(self):
        ex = self.make("predict")
        self.post(self.kid, f"/kid/exercise/{ex}/predict", f"/kid/exercise/{ex}", prediction=" ")
        self.assertIn("Write what you think the program prints.", self.page(ex))

    def test_order_the_lines(self):
        ex = self.make("parsons")
        page = self.page(ex)
        self.assertIn("Put the lines in order", page)
        self.assertEqual(page.count('name="place"'), 4)
        self.assertNotIn("Paste your code here", page)
        r = self.kid.post(f"/kid/exercise/{ex}/order",
                          data={"_csrf": self.csrf(self.kid, f"/kid/exercise/{ex}"),
                                "place": ["1", "0", "2", "3"]})
        self.assertEqual(r.status_code, 303)
        page = self.page(ex)
        self.assertIn("2 of 4 lines are in the right place. Check again.", page)
        self.assertIn("You have 2 tries left.", page)
        self.kid.post(f"/kid/exercise/{ex}/order",
                      data={"_csrf": self.csrf(self.kid, f"/kid/exercise/{ex}"),
                            "place": ["0", "1", "2", "3"]})
        self.assertIn("All lines are in the right place", self.page(ex))
        self.assertEqual(service.get_exercise(self.conn, ex).status, "done")

    def test_a_bad_order_form_is_refused(self):
        ex = self.make("parsons")
        self.kid.post(f"/kid/exercise/{ex}/order",
                      data={"_csrf": self.csrf(self.kid, f"/kid/exercise/{ex}"),
                            "place": ["x", "0"]})
        self.assertIn("Choose a line for every place.", self.page(ex))

    def test_not_today_and_only_one_today(self):
        first, second, third = self.make("fix", answer="b"), self.make("predict"), self.make("make", code="", answer="")
        today = self.kid.get("/kid").text
        self.assertIn("Only one today", today)
        self.post(self.kid, f"/kid/exercise/{first}/not-today", "/kid")
        today = self.kid.get("/kid").text
        self.assertIn("is moved to tomorrow. That is OK.", today)
        self.assertNotIn(f"/kid/exercise/{first}\"", today)
        self.post(self.kid, "/kid/one-today", "/kid")
        today = self.kid.get("/kid").text
        self.assertIn(f"/kid/exercise/{second}\"", today)
        self.assertNotIn(f"/kid/exercise/{third}\"", today)
        self.wait_for_notes(2)
        self.assertIn("moved it to tomorrow", self.notes[0])
        self.assertIn("Moved to tomorrow: A make", self.notes[1])

    def test_my_path(self):
        service.mark_skills(self.conn, LADDER, ["print_input", "variables", "for_range",
                                                "if_else", "simple_and", "basic_lists"], "known")
        page = self.kid.get("/kid/path").text
        self.assertIn("You are on level 2 of 10: Decisions.", page)
        self.assertIn('Level 1 · Basics <span class="state">· done', page)
        self.assertIn('Level 2 · Decisions <span class="state">· you are here', page)
        self.assertIn('Level 3 · Repeat until <span class="state">· later', page)
        self.assertEqual(page.count('<span class="word">Now</span>'), 1, "one thing is next")
        self.assertIn("Put values inside text with an f-string.", page, "plain words, not the title")
        self.assertIn("Choose between more than two cases with elif.", page)
        self.assertIn("Predict (now)", page, "the step boxes under the Now skill")
        self.assertNotIn("[next]", page)
        self.assertIn("Project: Ticket price calculator", page)
        self.assertIn("You start it after the 4 things above.", page)
        self.assertIn("I can make a list and go through it with for.", page)
        self.assertIn('<details class="can-do" open>\n    <summary>Level 1 · Basics · 6 things',
                      page)
        self.assertNotIn("Things I made", page, "no finished project yet")
        self.assertIn('href="/kid/path" aria-current="page"', page)
        for word in ("%", "streak", "points"):
            self.assertNotIn(word, page)

    def test_coming_next(self):
        page = self.kid.get("/kid").text
        self.assertIn("Coming next: print and input", page)
        self.assertIn("What is your name?", page)

    def test_kid_cannot_answer_for_another_role(self):
        ex = self.make("predict")
        dad = self.login("dad")
        r = dad.post(f"/kid/exercise/{ex}/predict", data={"prediction": "3"})
        self.assertEqual(r.status_code, 403)


class WaitingTextTest(WebTestCase):
    config_overrides = {"waiting_text": "Dad reads this in the evening."}

    def test_the_waiting_text_is_the_parents(self):
        ex = service.create_exercise(self.conn, "Sum", "Add.")
        service.kid_submit(self.conn, ex, "x = 1", None)
        self.conn.execute("UPDATE exercises SET status = 'awaiting_parent' WHERE id = ?", (ex,))
        self.conn.commit()
        kid = self.login("kid")
        self.assertIn("Dad reads this in the evening.", kid.get("/kid").text)
        self.assertIn("Dad reads this in the evening.", kid.get(f"/kid/exercise/{ex}").text)


if __name__ == "__main__":
    unittest.main()
