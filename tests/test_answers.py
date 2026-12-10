import unittest

from coding_teacher import answers
from coding_teacher.answers import (
    compare,
    lines_in_place,
    program_lines,
    shuffled_order,
)


class CompareTest(unittest.TestCase):
    def test_the_same_answer(self):
        result = compare("3\nhello  \n\n", "3\r\nhello\n")
        self.assertTrue(result.same)
        self.assertEqual(result.hint, "Your answer is the same as what Python prints.")

    def test_the_first_different_line_and_where_it_starts(self):
        result = compare("1\n10\n3", "1\n11\n3")
        self.assertEqual((result.line, result.column), (2, 1))
        self.assertEqual(result.hint, "The first difference is on line 2.")
        self.assertEqual([r[3] for r in result.rows()], [False, True, False])

    def test_fewer_lines(self):
        result = compare("1\n2", "1\n2\n3")
        self.assertEqual((result.line, result.column), (3, 0))
        self.assertEqual(result.hint, "Python prints 3 lines. You wrote 2 lines.")
        self.assertEqual(result.rows()[2], (3, "", "3", True))

    def test_different_line_and_different_count(self):
        result = compare("x\n2", "1")
        self.assertEqual(result.hint,
                         "Python prints 1 line. You wrote 2 lines. The first difference is on line 1.")

    def test_one_line_is_longer(self):
        self.assertEqual(compare("hello", "hello world").column, 5)

    def test_how_many_of_his_lines_are_the_same(self):
        self.assertEqual(compare("1\nx\n3\n4", "1\n2\n3").lines_same, 2)
        self.assertEqual(compare("1\n2", "1\n2").lines_same, 2)
        self.assertEqual(compare("2\n1", "1\n2").lines_same, 0, "the same text in another place")

    def test_never_says_wrong(self):
        for prediction in ("", "1", "1\n2\n3\n4"):
            hint = compare(prediction, "1\n2").hint.lower()
            for word in ("wrong", "mistake", "incorrect", "bad"):
                self.assertNotIn(word, hint)


class ParsonsTest(unittest.TestCase):
    def test_program_lines_keep_indentation_and_skip_blank_lines(self):
        self.assertEqual(program_lines("for n in x:\n    print(n)\n\nprint(1)  \n"),
                         ["for n in x:", "    print(n)", "print(1)"])

    def test_the_mixed_order_is_fixed_and_never_the_right_one(self):
        for count in range(2, 13):
            for seed in range(30):
                with self.subTest(count=count, seed=seed):
                    order = shuffled_order(count, seed)
                    self.assertEqual(sorted(order), list(range(count)))
                    self.assertNotEqual(order, list(range(count)))
                    self.assertEqual(order, shuffled_order(count, seed))
        self.assertEqual(shuffled_order(1, 5), [0])

    def test_lines_in_place(self):
        lines = ["a = 1", "b = 2", "print(a)"]
        self.assertEqual(lines_in_place([0, 1, 2], lines), 3)
        self.assertEqual(lines_in_place([1, 0, 2], lines), 1)
        self.assertEqual(lines_in_place([2, 2, 2], lines), 1)

    def test_two_lines_with_the_same_text_are_right_either_way(self):
        lines = ["x += 1", "x += 1", "print(x)"]
        self.assertEqual(lines_in_place([1, 0, 2], lines), 3)

    def test_three_tries(self):
        self.assertEqual(answers.PARSONS_TRIES, 3)


if __name__ == "__main__":
    unittest.main()
