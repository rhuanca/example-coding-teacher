"""The kid's pages: icons (static/icons.svg) beside the words they stand for."""

import asyncio
import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from coding_teacher import curriculum, service
from tests.support import LADDER, FakeReviewer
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
    """(the worksheet, his desk) of a code exercise page."""
    sheet = page[page.index('<article class="ws-sheet code-sheet">'):page.index('<div class="code-desk">')]
    answer = page[page.index('<div class="code-desk">'):page.index("</main>")]
    return sheet, answer


class WorksheetTest(WebTestCase):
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

    def test_a_task_without_numbered_steps_reads_as_before(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "Step 6: write it.\n    a. An if.",
                                     skill_id="elif", kind="make")
        sheet, _ = columns(kid.get(f"/kid/exercise/{ex}").text)
        self.assertNotIn("task-steps", sheet)
        self.assertIn('<p class="task-line">Step 6: write it.</p>', sheet)
        self.assertIn('<pre class="code task-code">a. An if.</pre>', sheet)

    def test_what_the_program_shows_is_framed_as_a_screen(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "T", "Do it.", skill_id="elif", kind="fix",
                                     code="print(1)")
        _, answer = columns(kid.get(f"/kid/exercise/{ex}").text)
        screen = answer[answer.index('<div class="screen">'):]
        self.assertIn("Screen</p>", screen)
        self.assertLess(screen.index('<pre class="console"'), screen.index('class="console-input"'),
                        "his input() answers are on the screen too")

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


class CodeWorksheetTest(WebTestCase):
    """Fix the bug, Change it, Make it: the worksheet on the left, his desk (code, screen,
    send) on the right."""

    BODY = "Fix the sum.\n1. Read the program.\n    total = 0\n2. Run it.\n    Help: look at total."

    def setUp(self):
        super().setUp()
        self.kid = self.login("kid")

    def make(self, kind="fix"):
        return service.create_exercise(self.conn, "The sum", self.BODY, skill_id="elif", kind=kind,
                                       code="total = 0")

    def page(self, ex):
        return self.kid.get(f"/kid/exercise/{ex}").text

    def send(self, ex, review=True):
        """He sends his code; with `review`, Dad answers with a message."""
        service.kid_submit(self.conn, ex, "total = 1", None)
        if review:
            asyncio.run(service.run_review(self.conn, FakeReviewer(), ex, "m", 50, LADDER))
            service.send_feedback(self.conn, ex, ["Rename it.", "Print it."])

    def test_the_sheet_the_head_the_task_the_steps_and_the_help_under_them(self):
        page = self.page(self.make())
        self.assertIn('<main class="wide">', page)
        self.assertLess(page.index("Back to Today</a>"), page.index('<article class="ws-sheet'),
                        "the way back is above the sheet")
        head = part(page, '<div class="ws-head">', "</div>")
        self.assertIn("Worksheet · Fix the bug", head)
        self.assertIn("<h1>The sum</h1>", head)
        self.assertEqual(page.count("<h1"), 1)
        sheet, desk = columns(page)
        self.assertNotIn('name="code"', sheet)
        self.assertIn('<textarea id="code" name="code"', desk)
        self.assertIn("Fix the sum.", part(sheet, "The task</h2>", "</section>"))
        steps = part(sheet, "Steps</h2>", "</ol>")
        self.assertEqual(steps.count("<li>"), 2)
        self.assertLess(steps.index("1."), steps.index("Read the program."))
        self.assertLess(steps.index("total = 0"), steps.index("2."), "a step's code stays with it")
        self.assertNotIn("look at total", steps)
        self.assertEqual(icons_on(steps), [], "a plain list: no pictures, no tick boxes")
        help_note = part(sheet, '<p class="ws-label">Help</p>', "</aside>")
        self.assertIn("<p>look at total.</p>", help_note)
        self.assertLess(sheet.index("</ol>"), sheet.index('<p class="ws-label">Help</p>'))

    def test_the_desk_his_code_with_run_then_the_screen_then_send(self):
        _, desk = columns(self.page(self.make()))
        form = part(desk, "<form", "</form>")
        order = [form.index(s) for s in ('<label for="code">Your code</label>', '<textarea id="code"',
                                         '<button type="button" class="run">', '<div class="screen">',
                                         '<details class="file-instead">', '<div class="send-bar">')]
        self.assertEqual(order, sorted(order))
        self.assertNotIn('<details class="file-instead" open', form, "closed until he opens it")
        bar = part(form, '<div class="send-bar">', "</button>")
        self.assertIn('<button type="submit" class="primary"', bar)
        self.assertTrue(bar.endswith("Send to Dad"))
        self.assertEqual(desk.count('class="primary"'), 1)

    def test_the_sending_note_says_how_many_times_he_sent(self):
        ex = self.make()

        def note():
            return " ".join(part(self.page(ex), '<p class="ws-label">Sending</p>', "</aside>").split())

        self.assertIn("You can send 3 times.", note())
        self.assertIn("The third time is final.", note())
        self.assertIn("You have not sent yet.", note())
        self.send(ex)
        self.assertIn("You sent 1 time. You can send 2 more times.", note())
        self.send(ex)
        self.assertIn("You sent 2 times. The next time is the final one.", note())
        self.assertIn("Send my final code</button>", self.page(ex))

    def test_waiting_and_finished_are_written_on_the_desk(self):
        ex = self.make()
        self.send(ex, review=False)
        sheet, desk = columns(self.page(ex))
        self.assertIn("You sent 1 time.", sheet)
        self.assertIn('<p class="card status">Dad will look at your code', desk)
        self.assertIn("<summary>The code you sent</summary>", desk)
        self.assertNotIn("<form", desk)
        self.conn.execute("UPDATE exercises SET status = 'done' WHERE id = ?", (ex,))
        self.conn.commit()
        page = self.page(ex)
        sheet, desk = columns(page)
        self.assertNotIn("Sending", sheet)
        self.assertIn("<strong>This exercise is finished.</strong> Well done.", desk)
        self.assertIn('<a class="button primary" href="/kid">Back to Today</a>', desk)
        self.assertEqual(page.count('class="button primary"') + page.count('class="primary"'), 1)


class DadsMessageTest(WebTestCase):
    """A message from the parent (here called Mum): a strip with which send it answers, the note,
    his code as he sent it with the marked lines, what to do next; the worksheet and desk below."""

    config_overrides = {"parent_name": "Mum"}
    CODE = "total = 0\nprint(total)\nprint('end')"

    def setUp(self):
        super().setUp()
        self.kid = self.login("kid")
        self.ex = service.create_exercise(self.conn, "The sum", "Fix the sum.", skill_id="elif",
                                          kind="fix", code="total = 1")

    def answer(self, praise="", changes=("Rename it.", "Print it."), aid=None):
        """He sends his code and Mum answers (the first change with `aid` as its picture)."""
        service.kid_submit(self.conn, self.ex, self.CODE, None)
        asyncio.run(service.run_review(self.conn, FakeReviewer(aid=aid), self.ex, "m", 50, LADDER))
        service.send_feedback(self.conn, self.ex, list(changes), praise, pictures=[True, False])
        return self.kid.get(f"/kid/exercise/{self.ex}").text

    def test_the_strip_then_the_note_and_his_code_then_what_to_do_next(self):
        self.assertNotIn("msg-strip", self.kid.get(f"/kid/exercise/{self.ex}").text)
        page = self.answer()
        landmarks = ['<div class="msg-strip">', '<section class="msg-note"', 'id="sent-code"',
                     'id="next-steps"', '<div class="code-book">']
        self.assertEqual([page.index(s) for s in landmarks], sorted(page.index(s) for s in landmarks))
        self.assertIn("Message from Mum · on your send 1 of 3", part(page, landmarks[0], landmarks[1]))
        self.assertEqual(page.count("<h1"), 1, "the title is in the strip, not again on the sheet")
        self.assertNotIn("<h3>The program</h3>", page, "his code as he sent it shows the program")
        self.assertEqual(page.count('class="primary"') + page.count('class="button primary"'), 1,
                         "one filled button: Send")

    def test_the_note_is_signed_with_the_parents_name(self):
        note = part(self.answer(), '<section class="msg-note"', "</section>")
        self.assertTrue(note.rstrip().endswith('<p class="msg-sign">Mum</p>'))
        self.assertNotIn("Dad", note)

    def test_the_lines_mum_marked_are_ringed_and_named_in_his_code(self):
        code = part(self.answer(aid={"kind": "highlight", "lines": [2]}), 'id="sent-code"', "</section>")
        lines = re.findall(r'<span class="(hl|)">(.*?)</span>\n', code)
        self.assertEqual([marked for marked, _ in lines], ["", "hl", ""])
        self.assertIn('<span class="ring">print(total)</span> <span class="look">&larr; line 2, look here',
                      lines[1][1])

    def test_what_to_do_next_counts_the_sends_left_and_leads_to_his_editor(self):
        page = self.answer()
        self.assertIn("<li>Send again. You have 2 sends left.</li>", page)
        self.assertIn('<a class="button" href="#your-code">Change my code</a>', page)
        self.assertIn('id="your-code"', part(page, '<div class="code-desk">', "</form>"),
                      "a plain link to the editor on this page: works without JavaScript")
        self.assertIn("<li>Send again. This is your last send: it is final.</li>", self.answer())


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


def main_of(page: str) -> str:
    return page[page.index("<main"):page.index("</main>")]


class BookPagesTest(WebTestCase):
    """My path (the book's contents) and Words I know (a vocabulary page): a sheet with a ruled
    head under the link back to Today, as on an exercise."""

    def setUp(self):
        super().setUp()
        self.kid = self.login("kid")

    def test_the_way_back_is_above_the_sheet_and_the_title_is_on_it(self):
        service.create_exercise(self.conn, "T", "B", skill_id="print_input")
        for href in ("/kid/path", "/kid/words"):
            with self.subTest(page=href):
                main = main_of(self.kid.get(href).text)
                self.assertLess(main.index("Back to Today</a>"), main.index("<article"))
                self.assertNotIn("Back to Today", main[main.index("<article"):],
                                 "the way back is at the top only")
                self.assertEqual(main.count("<h1"), 1)
                self.assertLess(main.index("<article"), main.index("<h1"))
                self.assertGreater(main.index("</article>"), main.rindex("</h2>"),
                                   "every part is on the sheet")

    def test_my_path_lists_every_level_in_order_with_its_state_in_words(self):
        service.mark_skills(self.conn, LADDER, [s.id for s in LADDER.level("L1").skills], "known")
        levels = re.findall(r"<h2[^>]*>Level (\d+) · [^<]+<span[^>]*>· ([^<]+)</span></h2>",
                            self.kid.get("/kid/path").text)
        self.assertEqual([int(n) for n, _ in levels], list(range(1, len(LADDER.levels) + 1)))
        self.assertEqual([state for _, state in levels],
                         ["done", "you are here"] + ["later"] * (len(LADDER.levels) - 2))

    def test_only_the_level_he_is_on_is_open_with_the_steps_of_the_skill_now(self):
        service.mark_skills(self.conn, LADDER, [s.id for s in LADDER.level("L1").skills], "known")
        page = self.kid.get("/kid/path").text
        self.assertEqual(page.count('<ul class="rows">'), 1, "one level is open")
        order = [page.index(s) for s in ("· you are here", '<ul class="rows">',
                                         'aria-label="Steps for this skill"', "Level 3 ·")]
        self.assertEqual(order, sorted(order), "the open list is under the level he is on")

    def test_words_i_know_one_entry_per_skill_name_sentence_words_example(self):
        service.create_exercise(self.conn, "T", "B", skill_id="print_input")
        skill = next(s for s in LADDER.level("L1").skills if s.id == "print_input")
        page = main_of(self.kid.get("/kid/words").text)
        entry = part(page, 'id="print_input"', "</article>")
        order = [entry.index(s) for s in (skill.title, skill.can_do, "Words: <code>",
                                          "What is your name?")]
        self.assertEqual(order, sorted(order))
        self.assertLess(page.index("Level 1: Basics"), page.index('id="print_input"'))

    def test_words_i_know_with_no_skill_yet_says_so_on_the_sheet(self):
        main = main_of(self.kid.get("/kid/words").text)
        self.assertLess(main.index("<h1"), main.index("You have not started a skill yet."))
        self.assertNotIn("<h2", main)


if __name__ == "__main__":
    unittest.main()
