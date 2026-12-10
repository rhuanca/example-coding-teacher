import unittest

from coding_teacher import visuals
from coding_teacher.visuals import clean_aid, clean_trace


class HighlightTest(unittest.TestCase):
    def test_lines_inside_the_code_only(self):
        aid = {"kind": "highlight", "lines": [3, 1, 3, 0, 99, True, "2"]}
        self.assertEqual(clean_aid(aid, "logic", 5), {"kind": "highlight", "lines": [1, 3]})

    def test_at_most_ten_lines(self):
        aid = {"kind": "highlight", "lines": list(range(1, 30))}
        self.assertEqual(len(clean_aid(aid, "logic", 40)["lines"]), visuals.MAX_MARKED_LINES)

    def test_no_line_left_is_no_picture(self):
        self.assertIsNone(clean_aid({"kind": "highlight", "lines": [9]}, "logic", 3))


class BeforeAfterTest(unittest.TestCase):
    def test_naming_and_formatting_only(self):
        aid = {"kind": "before_after", "before": "x = 1\n", "after": "total = 1"}
        self.assertEqual(clean_aid(aid, "naming", 5),
                         {"kind": "before_after", "before": "x = 1", "after": "total = 1"})
        for category in ("logic", "structure", "efficiency"):
            with self.subTest(category):
                self.assertIsNone(clean_aid(aid, category, 5), "never the fix of logic")

    def test_same_or_empty_is_no_picture(self):
        for before, after in (("x", "x"), ("", "y"), ("x", "  \n")):
            aid = {"kind": "before_after", "before": before, "after": after}
            self.assertIsNone(clean_aid(aid, "naming", 5))

    def test_long_blocks_are_cut(self):
        aid = {"kind": "before_after", "before": "\n".join("abcdefgh"), "after": "z"}
        self.assertEqual(len(clean_aid(aid, "formatting", 5)["before"].splitlines()), 6)


class TraceTest(unittest.TestCase):
    def test_rows_fit_the_columns(self):
        trace = clean_trace({"columns": ["n", "total"], "rows": [["1"], ["2", "3", "extra"], []]})
        self.assertEqual(trace, {"columns": ["n", "total"], "rows": [["1", ""], ["2", "3"]]})

    def test_limits(self):
        trace = clean_trace({"columns": list("abcdefg"),
                             "rows": [[str(i)] * 7 for i in range(20)]})
        self.assertEqual(len(trace["columns"]), visuals.MAX_TRACE_COLUMNS)
        self.assertEqual(len(trace["rows"]), visuals.MAX_TRACE_ROWS)

    def test_empty_is_none(self):
        for trace in (None, {}, {"columns": [], "rows": [["1"]]}, {"columns": ["n"], "rows": []},
                      {"columns": ["", "n"], "rows": [["1", "2"]]}):
            with self.subTest(trace=trace):
                self.assertIsNone(clean_trace(trace))

    def test_as_an_aid(self):
        aid = {"kind": "trace", "columns": ["n"], "rows": [["1"], ["2"]], "lines": [], "before": ""}
        self.assertEqual(clean_aid(aid, "logic", 3),
                         {"kind": "trace", "columns": ["n"], "rows": [["1"], ["2"]]})


class GridAndOtherTest(unittest.TestCase):
    def test_grid_is_cut_to_ten_by_ten(self):
        aid = {"kind": "grid", "rows": [["X"] * 12 for _ in range(12)]}
        rows = clean_aid(aid, "logic", 3)["rows"]
        self.assertEqual((len(rows), len(rows[0])), (10, 10))

    def test_none_and_unknown(self):
        for aid in (None, "x", visuals.empty_aid(), {"kind": "video"}):
            with self.subTest(aid=aid):
                self.assertIsNone(clean_aid(aid, "logic", 3))

    def test_cells_are_short_plain_text(self):
        trace = clean_trace({"columns": ["n"], "rows": [[" a\n  b " + "c" * 50]]})
        self.assertEqual(trace["rows"][0][0], ("a b " + "c" * 50)[:visuals.MAX_CELL])


# Task texts as the generator writes them (from the test run in sim/).
FIX_BODY = """\
This program should print one sentence about where a train goes, but it prints the number 4 in the wrong place.
1. Run the program and read what it prints.
    The train goes to 4 on platform 4.
2. Add this line before the last line, to see the value of the variable city:
    print(city)
3. Change one thing in the last line so it prints the sentence it should print."""

MAKE_BODY = """\
Write a program that asks for an age and prints the child price or the adult price.
Prices: a child ticket costs 5 euros. An adult ticket costs 10 euros.
1. Under Step 1: make a variable age that holds the number the user types.
    Help: int(input("Age: ")) asks a question and turns the answer into a number.
2. Under Step 2: write an if that checks if age is less than 12. Inside the if, print exactly this:
    Child ticket: 5 euros
3. Run the program two times: with age 8 and with age 30.
When it works, the program prints:
Run with age 8:
    Age: 8
    Child ticket: 5 euros
4. Send your program.
Help: the if line ends with a colon.

When it works, you see the price."""

PROJECT_BODY = """\
Add a question about a seat at the front.
Step 6: write your new lines under this comment, before Step 7.
    a. Write an if that checks if age is less than 12.
        Help: The line ends with a colon.
When all six are right, send your program."""


def items(parts):
    return [(i.kind, i.text) for i in parts]


class TaskPartsTest(unittest.TestCase):
    def test_steps_with_their_code_lines(self):
        task = visuals.task_parts(FIX_BODY)
        self.assertEqual(items(task.intro), [("text", FIX_BODY.splitlines()[0])])
        self.assertEqual([(s.number, s.icon) for s in task.steps],
                         [(1, "play"), (2, "pencil"), (3, "wrench")])
        self.assertEqual(task.steps[0].text, "Run the program and read what it prints.")
        self.assertEqual(items(task.steps[1].items), [("code", "print(city)")])
        self.assertEqual(task.after, [])

    def test_help_lines_text_between_steps_and_what_comes_after(self):
        task = visuals.task_parts(MAKE_BODY)
        self.assertEqual(len(task.intro), 2)
        self.assertEqual([s.icon for s in task.steps], ["pencil", "pencil", "play", "envelope"],
                         '"Under Step 1: make" is a make step')
        self.assertEqual(items(task.steps[0].items),
                         [("help", 'int(input("Age: ")) asks a question and turns the answer into a number.')])
        self.assertEqual(items(task.steps[2].items),
                         [("text", "When it works, the program prints:"), ("text", "Run with age 8:"),
                          ("code", "Age: 8\nChild ticket: 5 euros")],
                         "lines between two steps stay with the step before")
        self.assertEqual(items(task.steps[3].items), [("help", "the if line ends with a colon.")])
        self.assertEqual(items(task.after), [("text", "When it works, you see the price.")])

    def test_the_help_lines_in_order_for_the_margin(self):
        self.assertEqual(visuals.task_parts(MAKE_BODY).help_lines,
                         ['int(input("Age: ")) asks a question and turns the answer into a number.',
                          "the if line ends with a colon."])
        self.assertEqual(visuals.task_parts("Help: read slowly.\n1. Read it.").help_lines,
                         ["read slowly."])
        self.assertEqual(visuals.task_parts(FIX_BODY).help_lines, [])

    def test_no_numbered_steps_shows_the_text_as_it_is(self):
        self.assertIsNone(visuals.task_parts(PROJECT_BODY))
        self.assertIsNone(visuals.task_parts("Just one sentence."))
        self.assertIsNone(visuals.task_parts(""))

    def test_an_indented_number_is_not_a_step(self):
        task = visuals.task_parts("Do it.\n1. Read.\n    2. not a step")
        self.assertEqual(len(task.steps), 1)
        self.assertEqual(items(task.steps[0].items), [("code", "2. not a step")])

    def test_windows_line_ends(self):
        task = visuals.task_parts("Do it.\r\n1. Read the program.\r\n2. Run it.")
        self.assertEqual([s.text for s in task.steps], ["Read the program.", "Run it."])

    def test_a_verb_without_a_picture_gets_the_number_only(self):
        self.assertIsNone(visuals.step_icon("Copy the program."))
        self.assertIsNone(visuals.step_icon(""))
        self.assertEqual(visuals.step_icon("Press Run."), "play")



class VariableBoxesTest(unittest.TestCase):
    def test_plain_values_in_order_as_he_writes_them(self):
        code = 'cars = 6\nplatform = -4\nname = "Oslo"\nok = True\nnums = [1, 2.5, "a"]\npair = (1,)'
        self.assertEqual(visuals.variable_boxes(code),
                         [("cars", "6"), ("platform", "-4"), ("name", '"Oslo"'), ("ok", "True"),
                          ("nums", '[1, 2.5, "a"]'), ("pair", "(1,)")])

    def test_the_first_value_of_a_name_that_changes(self):
        code = "count = 0\nfor n in [1, 2]:\n    count = count + n\ncount = 99"
        self.assertEqual(visuals.variable_boxes(code), [("count", "0")])

    def test_a_start_that_needs_running_gets_no_box(self):
        code = ('age = int(input())\nage = 3\nmsg = f"{age}"\ntotal = 1 + 2\nnothing = None\n'
                "nested = [[1]]\na = b = 1\nx, y = 1, 2\nn: int = 5\ncount = count + 1")
        self.assertEqual(visuals.variable_boxes(code), [], "only name = <plain value> at the top")

    def test_lines_inside_a_loop_or_a_function_are_not_the_start(self):
        code = "def f():\n    inner = 1\nfor i in range(3):\n    seen = i\nif True:\n    flag = 1"
        self.assertEqual(visuals.variable_boxes(code), [])

    def test_quotes_inside_text(self):
        code = """a = "it's"\nb = 'say "hi"'\n""" + r'c = "new\nline"'
        boxes = dict(visuals.variable_boxes(code))
        self.assertEqual(boxes["a"], """"it's\"""")
        self.assertEqual(boxes["b"], """'say "hi"'""", "Python's own way when it has quotes inside")
        self.assertEqual(boxes["c"], r"""'new\nline'""", "and when it has a line break")

    def test_long_values_and_many_names_are_left_out(self):
        code = 'long = "' + "x" * 30 + '"\n' + "\n".join(f"v{i} = {i}" for i in range(12))
        boxes = visuals.variable_boxes(code)
        self.assertNotIn("long", dict(boxes))
        self.assertEqual(len(boxes), visuals.MAX_BOXES)

    def test_broken_code_gives_no_boxes(self):
        self.assertEqual(visuals.variable_boxes("if x"), [])
        self.assertEqual(visuals.variable_boxes(""), [])
        self.assertEqual(visuals.variable_boxes("x = 1\0"), [])

if __name__ == "__main__":
    unittest.main()
