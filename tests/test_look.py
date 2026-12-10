"""The kid's pages: icons (static/icons.svg) beside the words they stand for."""

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from coding_teacher import curriculum, service, visuals
from tests.support import LADDER
from tests.test_web import WebTestCase

WEB = Path(curriculum.__file__).parent / "web"
SVG = "{http://www.w3.org/2000/svg}"


def sprite_ids() -> set[str]:
    root = ET.parse(WEB / "static" / "icons.svg").getroot()
    return {s.get("id") for s in root.iter(f"{SVG}symbol")}


def icons_on(page: str) -> list[str]:
    return re.findall(r'<use href="/static/icons\.svg#([\w-]*)"></use>', page)


class SpriteTest(unittest.TestCase):
    def test_every_icon_a_template_names_is_drawn(self):
        named = set()
        for template in (WEB / "templates").rglob("*.html"):
            named |= set(re.findall(r'icon\("([\w-]+)"\)', template.read_text()))
        self.assertTrue(named)
        self.assertLessEqual(named, sprite_ids())

    def test_icons_are_lines_in_the_text_colour(self):
        text = (WEB / "static" / "icons.svg").read_text()
        self.assertNotIn("<animate", text)
        self.assertNotIn("<script", text)
        self.assertNotIn("#", re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL),
                         "no fixed colours: the icons take the colour of the text")


class StepIconsTest(WebTestCase):
    def test_each_step_box_has_its_kind_icon_and_its_word(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "P", "Read it.", skill_id="elif", kind="predict",
                                     code="print(1)", answer="1")
        page = kid.get(f"/kid/exercise/{ex}").text
        boxes = page[page.index('<ol class="step-boxes"'):page.index("</ol>")]
        skill = next(s for lv in LADDER.levels for s in lv.skills if s.id == "elif")
        self.assertEqual(len(icons_on(boxes)), len(skill.steps))
        self.assertLessEqual(set(icons_on(boxes)), sprite_ids())
        for kind in skill.steps:
            self.assertIn(curriculum.KIND_LABELS[kind], boxes)
        self.assertIn('aria-hidden="true"', boxes, "a screen reader reads the word, not the icon")

    def test_every_kind_has_an_icon(self):
        # Render one exercise of each kind: the step box for it must draw a known icon.
        kid = self.login("kid")
        skills = [s for lv in LADDER.levels for s in lv.skills]
        for kind in curriculum.KINDS:
            with self.subTest(kind=kind):
                skill = next(s for s in skills if kind in s.steps)
                ex = service.create_exercise(self.conn, kind, "Do it.", skill_id=skill.id,
                                             kind=kind, code="print(1)", answer="1")
                page = kid.get(f"/kid/exercise/{ex}").text
                now = re.search(r'<li class="now">(.*?)</li>', page, re.DOTALL)
                self.assertIsNotNone(now)
                self.assertEqual(len(icons_on(now.group(1))), 1)
                self.assertLessEqual(set(icons_on(now.group(1))), sprite_ids())


def columns(page: str) -> tuple[str, str]:
    """(the worksheet, his answer) of an exercise page."""
    sheet = page[page.index('<div class="sheet">'):page.index('<div class="answer">')]
    answer = page[page.index('<div class="answer">'):page.index("Back to Today")]
    return sheet, answer


class WorksheetTest(WebTestCase):
    def test_the_task_is_on_the_sheet_and_his_code_beside_it(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "Add a line.", skill_id="elif", kind="fix",
                                     code="total = 0")
        page = kid.get(f"/kid/exercise/{ex}").text
        self.assertIn('<main class="wide">', page)
        sheet, answer = columns(page)
        today = service.local_today()
        self.assertIn(f"<span>Worksheet</span> <span>{today:%A} {today.day} {today:%B}</span>", sheet)
        self.assertIn("Your task", sheet)
        self.assertIn("Add a line.", sheet)
        self.assertNotIn('name="code"', sheet)
        self.assertIn('<textarea id="code" name="code"', answer)
        self.assertIn("Send my code", answer)

    def test_predict_answers_beside_the_program(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "P", "Read it.", skill_id="elif", kind="predict",
                                     code="print(1)", answer="1")
        sheet, answer = columns(kid.get(f"/kid/exercise/{ex}").text)
        self.assertIn("print(1)", sheet)
        self.assertIn("What will it print?", answer)

    def test_one_program_to_change_not_two_side_by_side(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "Fix it.", skill_id="elif", kind="fix",
                                     code="total = 0")
        sheet, _ = columns(kid.get(f"/kid/exercise/{ex}").text)
        self.assertIn('The program is in the box "Your code". Change it there.', sheet)
        start = sheet.index("<summary>The program at the start (to read)</summary>")
        closed = sheet[start:sheet.index("</details>", start)]
        self.assertIn("total = 0", closed)
        self.assertNotIn("total = 0", sheet.replace(closed, ""))

    def test_his_code_comes_first_the_rules_and_the_file_before_send(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "Fix it.", skill_id="elif", kind="fix",
                                     code="total = 0")
        _, answer = columns(kid.get(f"/kid/exercise/{ex}").text)
        self.assertLess(answer.index("<h2>Your code</h2>"), answer.index("<textarea"))
        self.assertIn('<label for="code" class="visually-hidden">Your code</label>', answer)
        order = [answer.index(s) for s in ('class="ide"', '<details class="file-instead">',
                                           "up to 3 times", "Send my code")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("<details class=\"file-instead\" open", answer, "closed until he opens it")

    def test_the_steps_are_cards_with_a_number_and_a_picture(self):
        kid = self.login("kid")
        body = "Fix the sum.\n1. Read the program.\n    total = 0\n2. Run it.\n    Help: look at total."
        ex = service.create_exercise(self.conn, "T", body, skill_id="elif", kind="fix", code="x = 1")
        sheet, _ = columns(kid.get(f"/kid/exercise/{ex}").text)
        steps = sheet[sheet.index('<ol class="task-steps">'):sheet.index("</ol>", sheet.index("task-steps"))]
        self.assertEqual(steps.count('<li class="task-step">'), 2)
        self.assertEqual(icons_on(steps), ["eye", "play", "bulb"])
        self.assertIn('<span class="step-number">1</span>', steps)
        self.assertIn('<pre class="code task-code">total = 0</pre>', steps)
        self.assertIn("<strong>Help:</strong> look at total.", steps)
        self.assertIn('<p class="task-para">Fix the sum.</p>', sheet)

    def test_a_task_without_numbered_steps_reads_as_before(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "Step 6: write it.\n    a. An if.",
                                     skill_id="elif", kind="make")
        sheet, _ = columns(kid.get(f"/kid/exercise/{ex}").text)
        self.assertNotIn("task-steps", sheet)
        self.assertIn('<p class="task-line">Step 6: write it.</p>', sheet)
        self.assertIn('<pre class="code task-code">a. An if.</pre>', sheet)

    def test_variables_as_boxes_beside_the_program(self):
        kid = self.login("kid")
        code = 'cars = 6\nname = "Oslo"\nprint(f"{name} {cars}")'
        for kind in ("predict", "fix", "modify"):
            with self.subTest(kind=kind):
                ex = service.create_exercise(self.conn, "T", "Do it.", skill_id="elif", kind=kind,
                                             code=code, answer="Oslo 6")
                sheet, _ = columns(kid.get(f"/kid/exercise/{ex}").text)
                self.assertIn("At the start:", sheet)
                self.assertIn('<li class="var-box"><span class="var-name">cars</span>'
                              '<span class="visually-hidden"> holds </span>'
                              '<code class="var-value">6</code></li>', sheet)
                self.assertIn('<code class="var-value">&#34;Oslo&#34;</code>', sheet)

    def test_no_boxes_where_they_would_give_away_or_have_nothing_to_show(self):
        kid = self.login("kid")
        for kind in ("parsons", "make"):
            with self.subTest(kind=kind):
                ex = service.create_exercise(self.conn, "T", "Do it.", skill_id="elif", kind=kind,
                                             code="cars = 6\nprint(cars)", answer="6")
                self.assertNotIn("var-box", kid.get(f"/kid/exercise/{ex}").text)
        ex = service.create_exercise(self.conn, "T", "Do it.", skill_id="elif", kind="fix",
                                     code="print(int(input()))")
        self.assertNotIn("At the start:", kid.get(f"/kid/exercise/{ex}").text, "no box, no label")

    def test_what_the_program_shows_is_framed_as_a_screen(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "Do it.", skill_id="elif", kind="fix",
                                     code="print(1)")
        _, answer = columns(kid.get(f"/kid/exercise/{ex}").text)
        screen = answer[answer.index('<div class="screen">'):]
        self.assertIn("Screen</p>", screen)
        self.assertLess(screen.index('<pre class="console"'), screen.index('class="console-input"'),
                        "his input() answers are on the screen too")

    def test_predict_is_written_on_a_screen_and_python_answers_on_one(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "P", "Read it.", skill_id="elif", kind="predict",
                                     code="print(1)\nprint(2)", answer="1\n2")
        _, answer = columns(kid.get(f"/kid/exercise/{ex}").text)
        screen = answer[answer.index('<div class="screen">'):]
        self.assertLess(screen.index("Screen</p>"), screen.index('<textarea id="prediction"'))
        token = self.csrf(kid, f"/kid/exercise/{ex}")
        kid.post(f"/kid/exercise/{ex}/predict", data={"_csrf": token, "prediction": "1\n3"})
        _, answer = columns(kid.get(f"/kid/exercise/{ex}").text)
        table = answer[answer.index('<table class="compare">'):answer.index("</table>")]
        self.assertEqual(table.count('class="on-screen"'), 3, "the heading and both rows")
        self.assertIn("What Python prints", table)

    def test_every_step_picture_is_drawn(self):
        self.assertLessEqual(set(visuals.VERB_ICONS.values()), sprite_ids())

    def test_other_pages_keep_the_narrow_column(self):
        self.assertIn('<main class="">', self.login("kid").get("/kid/path").text)


class TodayGridTest(WebTestCase):
    def setUp(self):
        super().setUp()
        self.kid = self.login("kid")

    def set_status(self, ex, status):
        self.conn.execute("UPDATE exercises SET status = ?, done_at = CURRENT_TIMESTAMP "
                          "WHERE id = ?", (status, ex))
        self.conn.commit()

    def today(self):
        return self.kid.get("/kid").text

    def test_today_is_wide_and_the_cards_are_in_a_grid(self):
        service.create_exercise(self.conn, "Sum", "Add.")
        page = self.today()
        self.assertIn('<main class="wide">', page)
        grid = page[page.index('<div class="today-grid">'):]
        self.assertIn('<section class="card exercise-card">', grid)

    def test_each_card_says_its_kind_with_its_icon(self):
        for kind in curriculum.KINDS:
            service.create_exercise(self.conn, f"A {kind}", "Do it.", kind=kind, code="print(1)",
                                    answer="1")
        page = self.today()
        for kind, label in curriculum.KIND_LABELS.items():
            with self.subTest(kind=kind):
                card = page[page.index(f"<h2>A {kind}</h2>") - 400:page.index(f"<h2>A {kind}</h2>")]
                self.assertIn('<p class="kind">', card)
                self.assertIn(label, card)
                self.assertTrue(icons_on(card), "the kind has its picture")

    def test_messages_from_dad_come_first_and_the_cards_are_numbered(self):
        service.create_exercise(self.conn, "New one", "Add.")
        message = service.create_exercise(self.conn, "With message", "Add.")
        self.set_status(message, "feedback_sent")
        page = self.today()
        chips = re.findall(r'<p class="chip">(.*?)</p>', page)
        self.assertEqual([re.sub(r"<svg.*?</svg>", "", c) for c in chips],
                         ["Message from Dad", "New"], "the state in words, Dad's message first")
        self.assertIn("envelope", chips[0])
        self.assertEqual(re.findall(r'<span class="number">(\d+)</span>', page), ["1", "2"])
        self.assertIn("Start with number 1.", page)

    def test_one_card_has_no_number(self):
        service.create_exercise(self.conn, "Only one", "Add.")
        page = self.today()
        self.assertNotIn('class="number"', page)
        self.assertNotIn("Start with number 1.", page)

    def test_sent_ones_wait_in_their_own_row(self):
        sent = service.create_exercise(self.conn, "Sent one", "Add.")
        service.create_exercise(self.conn, "Open one", "Add.")
        self.set_status(sent, "awaiting_parent")
        page = self.today()
        waiting = page[page.index('<section class="waiting">'):]
        self.assertIn("Waiting for Dad", waiting)
        self.assertIn("<h3>Sent one</h3>", waiting)
        self.assertIn("See my code", waiting)
        self.assertLess(page.index("<h2>Open one</h2>"), page.index("Waiting for Dad"))
        self.assertNotIn('class="number"', page, "one card to do: no number")

    def test_finished_ones_are_in_their_own_row_after_the_open_ones(self):
        done = service.create_exercise(self.conn, "Done one", "Add.")
        service.create_exercise(self.conn, "Open one", "Add.")
        self.set_status(done, "done")
        page = self.today()
        self.assertLess(page.index("<h2>Open one</h2>"), page.index("Finished today"))
        finished = page[page.index('<section class="finished">'):]
        self.assertIn("<h3>Done one</h3>", finished, "under the Finished today heading")
        self.assertIn('class="today-grid small-cards"', finished)
        self.assertIn("Look again", finished)

    def test_no_finished_row_when_nothing_is_finished(self):
        service.create_exercise(self.conn, "Open one", "Add.")
        self.assertNotIn("Finished today", self.today())

    def test_only_one_today_is_above_the_cards_and_coming_next_below(self):
        service.create_exercise(self.conn, "First", "Add.")
        service.create_exercise(self.conn, "Second", "Add.")
        page = self.today()
        self.assertLess(page.index("Only one today"), page.index("<h2>First</h2>"))
        self.assertLess(page.index("<h2>Second</h2>"), page.index("Coming next:"))


class BookFrameTest(WebTestCase):
    """The kid's pages are an exercise book: a cover strip with a name label and index tabs."""

    TABS = (("/kid", "Today"), ("/kid/path", "My path"), ("/kid/words", "Words I know"))

    def header(self, page: str) -> str:
        return page[page.index("<header"):page.index("</header>")]

    def test_the_kid_sees_the_cover_label_and_three_tabs(self):
        kid = self.login("kid")
        header = self.header(kid.get("/kid").text)
        self.assertIn("Exercise book", header)
        self.assertIn("Python at home", header)
        tabs = re.findall(r'<a class="tab" href="([^"]+)"[^>]*>([^<]+)</a>', header)
        self.assertEqual(tabs, list(self.TABS))

    def test_the_open_tab_is_marked_current(self):
        kid = self.login("kid")
        for href, word in self.TABS:
            with self.subTest(page=href):
                header = self.header(kid.get(href).text)
                current = re.findall(r'href="([^"]+)" aria-current="page">([^<]+)<', header)
                self.assertEqual(current, [(href, word)])

    def test_the_badge_and_log_out_stay_in_the_strip(self):
        kid = self.login("kid")
        header = self.header(kid.get("/kid").text)
        self.assertIn('id="badge"', header)
        self.assertIn('action="/logout"', header)
        self.assertIn(">Log out</button>", header)

    def test_the_parent_and_the_login_page_have_no_book_frame(self):
        home = self.login("dad").get("/parent").text
        self.assertIn('class="home" href="/parent" aria-current="page">Home</a>', home)
        for page in (home, self.client().get("/login").text):
            self.assertNotIn("Python at home", page)

    def test_on_an_exercise_today_looks_open_but_is_not_the_current_page(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "P", "Read it.", skill_id="elif", kind="predict",
                                     code="print(1)", answer="1")
        header = self.header(kid.get(f"/kid/exercise/{ex}").text)
        self.assertIn('<a class="tab open" href="/kid">Today</a>', header)
        self.assertNotIn("aria-current", header)
        self.assertNotIn("open", self.header(kid.get("/kid/path").text))

if __name__ == "__main__":
    unittest.main()
