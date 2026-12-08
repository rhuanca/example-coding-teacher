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


if __name__ == "__main__":
    unittest.main()
