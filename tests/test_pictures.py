"""Service and pages: pictures in the messages and value tables (Phase E)."""

import asyncio
import json
import unittest

from coding_teacher import service
from coding_teacher.generator import Generated, Idea
from tests.support import (
    HIGHLIGHT,
    LADDER,
    FakeGenerator,
    FakeReviewer,
    make_suggest,
    memory_db,
)
from tests.test_web import WebTestCase

TRACE = {"columns": ["n"], "rows": [["1"], ["2"]]}


class PictureServiceTest(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        self.ex = service.create_exercise(self.conn, "Sum", "Add.", skill_id="elif")
        service.kid_submit(self.conn, self.ex, "x = 1\nprint(x)", None)
        asyncio.run(service.run_review(self.conn, FakeReviewer(aid=HIGHLIGHT), self.ex, "m", 5,
                                       LADDER))
        self.drafts = [s["draft_for_kid"] for s in service.latest_review(self.conn, self.ex).suggestions]

    def test_the_review_keeps_the_picture(self):
        self.assertEqual(service.latest_review(self.conn, self.ex).suggestions[0]["aid"], HIGHLIGHT)

    def test_pictures_are_sent_by_default(self):
        service.send_feedback(self.conn, self.ex, self.drafts)
        self.assertEqual(service.feedback_for(self.conn, self.ex)[0].visuals, [HIGHLIGHT, None])

    def test_an_unchecked_picture_is_not_sent(self):
        service.send_feedback(self.conn, self.ex, self.drafts, pictures=[False, True])
        self.assertEqual(service.feedback_for(self.conn, self.ex)[0].visuals, [None, None])

    def test_pictures_follow_their_change_when_one_is_dropped(self):
        service.send_feedback(self.conn, self.ex, ["", self.drafts[1]])
        feedback = service.feedback_for(self.conn, self.ex)[0]
        self.assertEqual((feedback.changes, feedback.visuals), ([self.drafts[1]], [None]))


class TraceGenerator(FakeGenerator):
    async def __call__(self, target, past_titles, recent_messages, topic):
        self.calls.append((past_titles, recent_messages, topic))
        self.targets.append(target)
        idea = Idea("Guess", "Read it.", "Note.", "n = 1\nprint(n)", "1", TRACE)
        return Generated(idea, idea, "fake", 1, 1)


class TraceServiceTest(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        asyncio.run(make_suggest(self.conn, TraceGenerator())("", skill_id="elif", kind="predict"))
        self.first, self.second = service.open_drafts(self.conn)

    def test_the_value_table_goes_with_the_exercise(self):
        self.assertEqual(self.first.trace, TRACE)
        ex = service.get_exercise(self.conn, service.add_draft(self.conn, self.first.id))
        self.assertEqual(ex.trace, TRACE)
        stored = self.conn.execute("SELECT task_json FROM exercises").fetchone()[0]
        self.assertEqual(json.loads(stored)["trace"], TRACE)

    def test_the_parent_can_drop_it(self):
        ex = service.add_draft(self.conn, self.second.id, keep_trace=False)
        self.assertIsNone(service.get_exercise(self.conn, ex).trace)


class PictureWebTest(WebTestCase):
    CODE = "x = 1\nprint(x)"

    def setUp(self):
        super().setUp()
        self.reviewer.aid = HIGHLIGHT
        self.dad, self.kid = self.login("dad"), self.login("kid")
        self.ex = service.create_exercise(self.conn, "Sum", "Add.", skill_id="elif")
        page = f"/kid/exercise/{self.ex}"
        self.post(self.kid, f"{page}/submit", page, code=self.CODE)
        self.wait_for_review(self.ex)

    def send(self, **data):
        url = f"/parent/exercise/{self.ex}"
        self.post(self.dad, f"{url}/send", url, change=["Look at x.", "Rename x."], **data)
        return self.kid.get(f"/kid/exercise/{self.ex}").text

    def test_the_parent_sees_the_picture_and_a_checkbox(self):
        page = self.dad.get(f"/parent/exercise/{self.ex}").text
        self.assertIn("Look at line 1.", page)
        self.assertIn('name="picture" value="0" checked', page)
        self.assertNotIn('name="picture" value="1"', page, "the second change has no picture")

    def test_a_checked_picture_reaches_the_kid(self):
        page = self.send(picture=["0"])
        self.assertIn("Look at line 1.", page)
        self.assertIn('<span class="hl">', page)
        self.assertIn("look here", page)

    def test_an_unchecked_picture_does_not(self):
        page = self.send()
        self.assertNotIn("Look at line 1.", page)
        self.assertNotIn("look here", page)


class TraceWebTest(WebTestCase):
    def setUp(self):
        super().setUp()
        self.kid = self.login("kid")

    def make(self, kind):
        ex = service.create_exercise(self.conn, "Guess", "Read it.", skill_id="elif", kind=kind,
                                     code="n = 1\nprint(n)", answer="1")
        task = json.dumps({"code": "n = 1\nprint(n)", "answer": "1", "trace": TRACE})
        self.conn.execute("UPDATE exercises SET task_json = ? WHERE id = ?", (task, ex))
        self.conn.commit()
        return ex

    def test_predict_shows_the_table_only_after_answering(self):
        ex = self.make("predict")
        page = f"/kid/exercise/{ex}"
        self.assertNotIn("How the values change", self.kid.get(page).text, "it would give it away")
        self.post(self.kid, f"{page}/predict", page, prediction="1")
        self.assertIn("How the values change when the program runs", self.kid.get(page).text)

    def test_fix_folds_it_as_help(self):
        page = self.kid.get(f"/kid/exercise/{self.make('fix')}").text
        self.assertIn("<summary>Help: how the values change</summary>", page)


if __name__ == "__main__":
    unittest.main()
