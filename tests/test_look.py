"""The kid's pages: icons (static/icons.svg) beside the words they stand for."""

import json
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
        for kind in ("fix", "modify"):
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

    def test_every_step_picture_is_drawn(self):
        self.assertLessEqual(set(visuals.VERB_ICONS.values()), sprite_ids())

    def test_other_pages_keep_the_narrow_column(self):
        self.assertIn('<main class="">', self.login("kid").get("/kid/path").text)


def part(page: str, start: str, end: str) -> str:
    return page[page.index(start):page.index(end, page.index(start))]


def parts(page: str) -> list[str]:
    """The numbered part headings of a worksheet, as "1. The program"."""
    return [f"{n} {title}" for n, title in re.findall(
        r'<h2 id="part-[\w-]+"><span class="ws-number">(\d+\.)</span>(.*?)</h2>', page)]


class PredictWorksheetTest(WebTestCase):
    """Predict is a printed worksheet: a ruled head, numbered parts, notes in the margin."""

    BODY = "Read the program.\n1. Read each line.\n    Help: print shows one line.\n2. Write what it prints."

    def setUp(self):
        super().setUp()
        self.kid = self.login("kid")

    def make(self, answer="1\n2", trace=None):
        ex = service.create_exercise(self.conn, "Two lines", self.BODY, skill_id="elif",
                                     kind="predict", code="n = 1\nprint(n)\nprint(2)", answer=answer)
        if trace:
            task = json.dumps({"code": "n = 1\nprint(n)\nprint(2)", "answer": answer, "trace": trace})
            self.conn.execute("UPDATE exercises SET task_json = ? WHERE id = ?", (task, ex))
            self.conn.commit()
        return ex

    def page(self, ex):
        return self.kid.get(f"/kid/exercise/{ex}").text

    def answer(self, ex, prediction):
        self.post(self.kid, f"/kid/exercise/{ex}/predict", f"/kid/exercise/{ex}",
                  prediction=prediction)
        return self.page(ex)

    def test_the_head_says_what_where_and_the_steps(self):
        page = self.page(self.make())
        self.assertLess(page.index("Back to Today</a>"), page.index('<article class="ws-sheet">'),
                        "the way back is above the sheet")
        head = part(page, '<div class="ws-head">', '<div class="ws-task">')
        self.assertIn("<h1>Predict: Two lines</h1>", head)
        self.assertEqual(page.count("<h1"), 1)
        self.assertIn("Predict (now)", head)

    def test_before_he_answers_the_program_then_his_answer(self):
        page = self.page(self.make())
        self.assertEqual(parts(page), ["1. The program", "2. Your answer"])
        task = part(page, '<div class="ws-task">', "</div>")
        self.assertIn("<p>Read the program.</p>", task)
        self.assertIn('<li value="1">Read each line.', task)
        self.assertNotIn("print shows one line", task, "the help is in the margin")
        self.assertNotIn("var-box", page)
        program = part(page, 'id="part-1"', "</section>")
        self.assertIn("print(n)", program)
        margin = part(page, '<aside class="ws-margin">', "</aside>")
        self.assertIn('<p class="ws-label">Help</p>', margin)
        self.assertIn("<p>print shows one line.</p>", margin)
        self.assertIn("Words and an example", margin)
        self.assertIn('href="/kid/words"', margin)
        answer = part(page, 'id="result"', "</section>")
        self.assertLess(answer.index("Screen</p>"), answer.index('<textarea id="prediction"'))
        self.assertIn("Show me what Python prints", answer)
        self.assertNotIn("This exercise is finished", page)

    def test_after_he_answers_a_table_line_by_line_with_same_or_different(self):
        page = self.answer(self.make(), "1\n3")
        self.assertEqual(parts(page), ["1. The program", "2. Your answer and what Python printed",
                                       "3. Now run the program"])
        table = part(page, '<table class="compare">', "</table>")
        self.assertEqual(re.findall(r'<th scope="col">(.*?)</th>', table),
                         ["Line", "You wrote", "Python printed", "Same?"])
        rows = re.findall(r"<tr(.*?)</tr>", table, flags=re.DOTALL)[1:]
        self.assertEqual(len(rows), 2)
        self.assertIn("Same</td>", rows[0])
        self.assertNotIn("first-difference", rows[0])
        self.assertTrue(rows[1].startswith(' class="first-difference"'))
        self.assertIn("Different</td>", rows[1])
        self.assertEqual(icons_on(rows[0]) + icons_on(rows[1]), ["same", "different"])
        self.assertIn('<span class="diff">3</span>', rows[1])
        with self.subTest("all the same"):
            page = self.answer(self.make(), "1\n2")
            note = part(page, '<p class="ws-label">Note</p>', "</aside>")
            self.assertIn("Your answer is the same as what Python prints.", note)
            self.assertNotIn("Different", page)
            self.assertNotIn("first-difference", page)

    def test_the_margin_note_counts_the_same_lines_and_names_the_first_difference(self):
        page = self.answer(self.make(), "1\n3")
        note = part(page, '<p class="ws-label">Note</p>', "</aside>")
        self.assertIn("1 of your 2 lines are the same as Python.", note)
        self.assertIn("The first difference is on line 2.", note)
        self.assertIn("Line 2 is marked in yellow.", note)

    def test_how_the_values_change_is_part_3_when_there_is_a_table(self):
        page = self.answer(self.make(trace={"columns": ["n"], "rows": [["1"]]}), "1\n3")
        self.assertEqual(parts(page)[2:], ["3. How the values change", "4. Now run the program"])
        self.assertIn('<table class="trace">', part(page, 'id="part-3"', "</section>"))

    def test_finished_a_rule_and_one_filled_button_back_to_today(self):
        page = self.answer(self.make(), "1\n3")
        end = part(page, '<div class="ws-end">', "</div>")
        self.assertIn("<strong>This exercise is finished.</strong> You do not need to send "
                      "anything to Dad.", end)
        self.assertIn('<a class="button primary" href="/kid">Back to Today</a>', end)
        self.assertEqual(page.count('class="button primary"') + page.count('class="primary"'), 1)


class OrderWorksheetTest(WebTestCase):
    """Order the lines: the same worksheet head, the lines to order as part 1."""

    def setUp(self):
        super().setUp()
        self.kid = self.login("kid")
        self.ex = service.create_exercise(self.conn, "Count", "Put the lines in order.",
                                          skill_id="while_loop", kind="parsons",
                                          code="a = 1\nb = 2\nprint(a)", answer="1")
        self.url = f"/kid/exercise/{self.ex}"

    def order(self, places):
        self.kid.post(f"{self.url}/order",
                      data={"_csrf": self.csrf(self.kid, self.url), "place": places})
        return self.kid.get(self.url).text

    def test_the_head_and_the_lines_to_order(self):
        page = self.kid.get(self.url).text
        self.assertIn("<h1>Order the lines: Count</h1>", page)
        self.assertIn("Order the lines (now)", page)
        self.assertEqual(parts(page), ["1. Put the lines in order"])
        self.assertIn("<p>Put the lines in order.</p>", part(page, '<div class="ws-task">', "</div>"))
        self.assertEqual(part(page, 'id="result"', "</section>").count('name="place"'), 3)

    def test_after_a_try_the_margin_says_how_many_are_in_place(self):
        page = self.order(["1", "0", "2"])
        note = part(page, '<p class="ws-label">Note</p>', "</aside>")
        self.assertIn("1 of 3 lines are in the right place. Check again.", note)
        self.assertIn("You have 2 tries left.", note)

    def test_solved_shows_the_program_and_the_finished_footer(self):
        page = self.order(["0", "1", "2"])
        self.assertEqual(parts(page), ["1. All lines are in the right place"])
        self.assertIn('<a class="button primary" href="/kid">Back to Today</a>',
                      part(page, '<div class="ws-end">', "</div>"))


class TodayTimetableTest(WebTestCase):
    """Today is a timetable on one sheet: the lessons to do in a table, what is handed in under
    it, a hard day and what comes next in a side column."""

    def setUp(self):
        super().setUp()
        self.kid = self.login("kid")

    def set_status(self, ex, status):
        self.conn.execute("UPDATE exercises SET status = ?, done_at = CURRENT_TIMESTAMP "
                          "WHERE id = ?", (status, ex))
        self.conn.commit()

    def today(self):
        return self.kid.get("/kid").text

    @staticmethod
    def part(page: str, start: str, end: str) -> str:
        return page[page.index(start):page.index(end, page.index(start))]

    def table(self, page: str) -> str:
        return self.part(page, '<table class="timetable">', "</table>")

    def rows(self, page: str) -> list[str]:
        return re.findall(r"<tr>(.*?)</tr>", self.table(page), flags=re.DOTALL)[1:]

    def titles(self, html: str) -> list[str]:
        return re.findall(r'<span class="title">(.*?)</span>', html)

    def test_the_title_and_the_date_are_on_the_sheet(self):
        service.create_exercise(self.conn, "Sum", "Add.")
        page = self.today()
        self.assertIn('<main class="wide">', page)
        sheet = self.part(page, '<section class="sheet today-sheet"', "<table")
        self.assertIn('<h1 id="today-title">Today</h1>', sheet)
        day = service.local_today()
        self.assertIn(f'{day.strftime("%A")} {day.day} {day.strftime("%B")}', sheet)
        self.assertEqual(page.count("<h1"), 1)

    def test_the_notice_is_under_the_title_on_the_sheet(self):
        ex = service.create_exercise(self.conn, "Sum", "Add.")
        service.create_exercise(self.conn, "Stays", "Add.")
        self.post(self.kid, f"/kid/exercise/{ex}/not-today", "/kid")
        page = self.today()
        self.assertIn('id="notice"', self.part(page, '<h1 id="today-title">', "<table"))

    def test_the_table_has_a_caption_and_four_columns(self):
        service.create_exercise(self.conn, "Sum", "Add.")
        table = self.table(self.today())
        self.assertIn("<caption", table)
        self.assertEqual(re.findall(r'<th scope="col">(.*?)</th>', table),
                         ["No.", "Kind", "Exercise", "What to do"])
        self.assertIn('<th scope="row" class="exercise-cell">', table, "the exercise names the row")

    def test_each_row_says_its_kind_with_its_icon(self):
        for kind in curriculum.KINDS:
            service.create_exercise(self.conn, f"A {kind}", "Do it.", kind=kind, code="print(1)",
                                    answer="1")
        rows = self.rows(self.today())
        for kind, label in curriculum.KIND_LABELS.items():
            with self.subTest(kind=kind):
                row = next(r for r in rows if f"A {kind}<" in r)
                cell = self.part(row, '<td class="kind-cell">', "</td>")
                self.assertIn(label, cell)
                self.assertTrue(icons_on(cell), "the kind has its picture")

    def test_messages_from_dad_come_first_and_the_rows_are_numbered(self):
        service.create_exercise(self.conn, "New one", "Add.")
        message = service.create_exercise(self.conn, "With message", "Add.")
        self.set_status(message, "feedback_sent")
        page = self.today()
        rows = self.rows(page)
        self.assertEqual([self.titles(r) for r in rows], [["With message"], ["New one"]])
        self.assertEqual([re.search(r'<td class="number">(\d+)</td>', r)[1] for r in rows],
                         ["1", "2"])
        self.assertIn("Message from Dad", rows[0])
        self.assertIn("envelope", rows[0])
        self.assertIn("Read Dad&#39;s message", rows[0])
        self.assertIn("New exercise", rows[1])
        self.assertIn(">Start</a>", rows[1])
        self.assertIn("Not today", rows[1])

    def test_one_filled_button_on_the_page_the_first_lessons(self):
        service.create_exercise(self.conn, "First", "Add.")
        service.create_exercise(self.conn, "Second", "Add.")
        page = self.today()
        self.assertEqual(page.count('class="button primary"'), 1)
        self.assertIn('class="button primary"', self.rows(page)[0])

    def test_the_number_of_lessons_is_written_in_words(self):
        service.create_exercise(self.conn, "A", "Add.")
        with self.subTest("one lesson: singular, no hard-day box"):
            page = self.today()
            self.assertIn("One lesson today. There is no clock", page)
            self.assertNotIn("top to bottom", page)
            self.assertNotIn("A hard day?", page)
        service.create_exercise(self.conn, "B", "Add.")
        service.create_exercise(self.conn, "C", "Add.")
        with self.subTest("three lessons"):
            self.assertIn("Three lessons today. Go from top to bottom.", self.today())

    def test_no_exercises_says_so_and_has_no_table(self):
        with self.subTest("no exercises"):
            page = self.today()
            self.assertIn("There are no exercises right now. Dad will add new ones.", page)
            self.assertNotIn("<table", page)
            self.assertNotIn("Handed in", page)
        sent = service.create_exercise(self.conn, "Sent one", "Add.")
        self.set_status(sent, "awaiting_parent")
        with self.subTest("all handed in"):
            page = self.today()
            self.assertNotIn("<table", page)
            self.assertIn("No lessons to do now. Everything is handed in.", page)

    def test_handed_in_holds_what_waits_for_dad_and_what_is_finished(self):
        sent = service.create_exercise(self.conn, "Sent one", "Add.")
        done = service.create_exercise(self.conn, "Done one", "Add.")
        service.create_exercise(self.conn, "Open one", "Add.")
        self.set_status(sent, "awaiting_parent")
        self.set_status(done, "done")
        page = self.today()
        self.assertEqual([self.titles(r) for r in self.rows(page)], [["Open one"]])
        handed_in = self.part(page, '<section class="handed-in"', "</section>")
        self.assertEqual(self.titles(handed_in), ["Sent one", "Done one"], "waiting, then finished")
        self.assertIn("See my code", handed_in)
        self.assertIn("Look again", handed_in)
        self.assertLess(page.index("</table>"), page.index("Handed in"))

    def test_a_project_says_so_in_the_kind_column(self):
        service.create_exercise(self.conn, "Build the game", "Build it.", project_level="L3")
        cell = self.part(self.rows(self.today())[0], '<td class="kind-cell">', "</td>")
        self.assertIn("Project", cell)
        self.assertIn("flag", icons_on(cell))

    def test_only_one_today_and_coming_next_are_in_the_side_column(self):
        service.create_exercise(self.conn, "First", "Add.")
        service.create_exercise(self.conn, "Second", "Add.")
        page = self.today()
        side = page[page.index('<aside class="today-side">'):page.index("</aside>")]
        self.assertIn("A hard day?", side)
        self.assertIn('action="/kid/one-today"', side)
        self.assertIn("Only one today", side)
        self.assertIn("Coming next: print and input", side)
        self.assertLess(page.index("</table>"), page.index('<aside class="today-side">'))

    def test_a_hard_day_keeps_lesson_1(self):
        # Lesson 1 is Dad's message, though the new one is older.
        service.create_exercise(self.conn, "New one", "Add.")
        message = service.create_exercise(self.conn, "With message", "Add.")
        self.set_status(message, "feedback_sent")
        self.assertIn("Do lesson 1 only: With message.", self.today())
        self.post(self.kid, "/kid/one-today", "/kid")
        self.assertEqual([self.titles(r) for r in self.rows(self.today())], [["With message"]])

    def test_work_with_dad_is_not_the_lesson_that_stays(self):
        sent = service.create_exercise(self.conn, "Sent one", "Add.")
        service.create_exercise(self.conn, "First", "Add.")
        service.create_exercise(self.conn, "Second", "Add.")
        self.set_status(sent, "awaiting_parent")
        self.assertIn("Do lesson 1 only: First.", self.today())
        self.post(self.kid, "/kid/one-today", "/kid")
        self.assertEqual([self.titles(r) for r in self.rows(self.today())], [["First"]])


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
