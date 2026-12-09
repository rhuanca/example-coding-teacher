import unittest
from datetime import date, timedelta

from coding_teacher import curriculum as c
from coding_teacher import service

SMALL = """
[kid]
theme = "trains"

[[level]]
id = "A"
title = "First"
capstone = ""
max_lines = 10

  [[level.skill]]
  id = "one"
  title = "skill one"
  can_do = "I can do one."
  keywords = ["x"]
  steps = ["predict", "make"]

  [[level.skill]]
  id = "two"
  title = "skill two"
  can_do = "I can do two."
  keywords = ["if"]
  steps = ["predict", "parsons", "fix", "modify", "make"]

[[level]]
id = "B"
title = "Second"
capstone = "A game."
max_lines = 30

  [[level.skill]]
  id = "three"
  title = "skill three"
  can_do = "I can do three."
  keywords = []
  steps = ["make"]
"""

DAY = date(2026, 12, 1)


def day(n: int) -> date:
    return DAY + timedelta(days=n)


def mastered(skill_id: str, last_day: int) -> list[c.Done]:
    """Two Makes solved on his own, the second on `last_day`."""
    return [c.Done(skill_id, "make", day(last_day - 1), True),
            c.Done(skill_id, "make", day(last_day), True)]


def broken(text: str, old: str, new: str) -> str:
    if old not in text:
        raise AssertionError(f"test setup: {old!r} not in the ladder")
    return text.replace(old, new, 1)


class ShippedLadderTest(unittest.TestCase):
    def test_the_file_in_the_package_is_valid(self):
        ladder = service.load_ladder()
        self.assertGreaterEqual(len(ladder.levels), 10)
        self.assertEqual(ladder.levels[0].id, "L1")
        for skill in ladder.skills:
            self.assertTrue(skill.can_do.startswith("I can "), skill.id)

    def test_functions_come_before_lists_and_menus(self):
        order = [s.id for s in service.load_ladder().skills]
        self.assertLess(order.index("def_basic"), order.index("list_change"))
        self.assertLess(order.index("parameters"), order.index("menu_loop"))


class ParseTest(unittest.TestCase):
    def test_parses_levels_and_skills_in_order(self):
        ladder = c.parse_ladder(SMALL)
        self.assertEqual(ladder.theme, "trains")
        self.assertEqual([lv.id for lv in ladder.levels], ["A", "B"])
        self.assertEqual([s.id for s in ladder.skills], ["one", "two", "three"])
        self.assertEqual(ladder.skill("two").steps, ("predict", "parsons", "fix", "modify", "make"))
        self.assertEqual(ladder.skill("three").level_id, "B")
        self.assertIsNone(ladder.skill("nope"))

    def test_theme_is_optional(self):
        self.assertEqual(c.parse_ladder(broken(SMALL, '[kid]\ntheme = "trains"\n', "")).theme, "")

    def assertRefused(self, text: str, words: str):
        with self.assertRaises(c.LadderError) as caught:
            c.parse_ladder(text)
        self.assertIn(words, str(caught.exception))

    def test_refusals(self):
        cases = [
            ("not toml", "x = = 1", "not valid TOML"),
            ("no levels", "[kid]\ntheme = ''\n", "no [[level]]"),
            ("unknown top key", SMALL + "\n[extra]\n", "unknown key 'extra'"),
            ("unknown level key", broken(SMALL, 'max_lines = 10', 'max_lines = 10\ncolour = 1'),
             "level A: unknown key 'colour'"),
            ("unknown skill key", broken(SMALL, 'keywords = ["x"]', 'keywords = ["x"]\nlevel = 1'),
             "skill one: unknown key 'level'"),
            ("same level twice", broken(SMALL, 'id = "B"', 'id = "A"'), "level A: the id is used twice"),
            ("same skill twice", broken(SMALL, 'id = "three"', 'id = "one"'), "skill one is used twice"),
            ("no title", broken(SMALL, 'title = "skill one"', 'title = ""'), "title is missing"),
            ("no can_do", broken(SMALL, 'can_do = "I can do one."\n', ''), "can_do is missing"),
            ("max_lines zero", broken(SMALL, 'max_lines = 10', 'max_lines = 0'), "max_lines"),
            ("max_lines text", broken(SMALL, 'max_lines = 10', 'max_lines = "10"'), "max_lines"),
            ("max_lines bool", broken(SMALL, 'max_lines = 10', 'max_lines = true'), "max_lines"),
            ("unknown step", broken(SMALL, '["predict", "make"]', '["guess", "make"]'),
             "unknown step 'guess'"),
            ("steps out of order", broken(SMALL, '["predict", "make"]', '["make", "predict"]'),
             "keep the order"),
            ("step twice", broken(SMALL, '["predict", "make"]', '["predict", "predict", "make"]'),
             "each once"),
            ("no make", broken(SMALL, '["predict", "make"]', '["predict"]'), 'must be "make"'),
            ("no steps", broken(SMALL, '["predict", "make"]', '[]'), "steps must be a list"),
            ("keywords text", broken(SMALL, 'keywords = ["x"]', 'keywords = "x"'), "keywords"),
            ("theme number", broken(SMALL, 'theme = "trains"', 'theme = 3'), "theme must be text"),
        ]
        for name, text, words in cases:
            with self.subTest(name):
                self.assertRefused(text, words)

    def test_level_without_skills(self):
        text = SMALL + '\n[[level]]\nid = "C"\ntitle = "Empty"\ncapstone = ""\nmax_lines = 5\n'
        self.assertRefused(text, "level C: no [[level.skill]]")


class StatesTest(unittest.TestCase):
    def setUp(self):
        self.ladder = c.parse_ladder(SMALL)

    def states(self, done=(), known=(), skip=()):
        return c.skill_states(self.ladder, list(done), set(known), set(skip))

    def test_nothing_done(self):
        states = self.states()
        self.assertEqual({s.status for s in states.values()}, {c.Status.NOT_STARTED})

    def test_known_needs_no_exercises(self):
        self.assertIs(self.states(known=["one"])["one"].status, c.Status.KNOWN)

    def test_steps_done_make_it_in_progress(self):
        state = self.states([c.Done("two", "predict", day(0)), c.Done("two", "fix", day(1))])["two"]
        self.assertIs(state.status, c.Status.IN_PROGRESS)
        self.assertEqual(state.steps_done, {"predict", "fix"})

    def test_can_do_after_two_makes_on_his_own_on_different_days(self):
        state = self.states(mastered("one", 3))["one"]
        self.assertIs(state.status, c.Status.CAN_DO)
        self.assertEqual(state.can_do_on, day(3))

    def test_two_makes_on_the_same_day_are_not_enough(self):
        done = [c.Done("one", "make", day(0), True), c.Done("one", "make", day(0), True)]
        self.assertIs(self.states(done)["one"].status, c.Status.IN_PROGRESS)

    def test_makes_not_on_his_own_or_unanswered_do_not_count(self):
        done = [c.Done("one", "make", day(0), True), c.Done("one", "make", day(1), False),
                c.Done("one", "make", day(2), None)]
        self.assertIs(self.states(done)["one"].status, c.Status.IN_PROGRESS)

    def test_other_kinds_do_not_count_for_can_do(self):
        done = [c.Done("two", "modify", day(0), True), c.Done("two", "modify", day(1), True)]
        self.assertIs(self.states(done)["two"].status, c.Status.IN_PROGRESS)

    def test_order_of_records_does_not_matter(self):
        done = list(reversed(mastered("one", 3)))
        self.assertEqual(self.states(done)["one"].can_do_on, day(3))

    def test_removed_skills_are_ignored(self):
        states = self.states([c.Done("gone", "make", day(0), True)])
        self.assertNotIn("gone", states)

    def test_skip_to_make_counts_the_earlier_steps_as_done(self):
        state = self.states(skip=["two"])["two"]
        self.assertIs(state.status, c.Status.IN_PROGRESS)
        self.assertEqual(state.steps_done, {"predict", "parsons", "fix", "modify"})


class NextStepTest(unittest.TestCase):
    def setUp(self):
        self.ladder = c.parse_ladder(SMALL)

    def next(self, done=(), known=(), skip=(), today=DAY, allow_review=True):
        states = c.skill_states(self.ladder, list(done), set(known), set(skip))
        return c.next_step(self.ladder, states, today, allow_review)

    def test_starts_at_the_first_step_of_the_first_skill(self):
        self.assertEqual(self.next(), c.Step("one", "predict"))

    def test_skips_known_skills(self):
        self.assertEqual(self.next(known=["one"]), c.Step("two", "predict"))

    def test_takes_the_first_missing_step(self):
        done = [c.Done("two", "predict", day(0)), c.Done("two", "fix", day(0))]
        self.assertEqual(self.next(done, known=["one"]), c.Step("two", "parsons"))

    def test_more_makes_until_can_do(self):
        done = [c.Done("one", "predict", day(0)), c.Done("one", "make", day(0), False)]
        self.assertEqual(self.next(done), c.Step("one", "make"))

    def test_skip_to_make(self):
        self.assertEqual(self.next(known=["one"], skip=["two"]), c.Step("two", "make"))

    def test_moves_on_after_can_do(self):
        self.assertEqual(self.next(mastered("one", 1), today=day(2)), c.Step("two", "predict"))

    def test_review_comes_two_days_after_can_do(self):
        done = mastered("one", 1)
        self.assertFalse(self.next(done, today=day(2)).review)
        self.assertEqual(self.next(done, today=day(3)), c.Step("one", "predict", review=True))

    def test_review_gaps_grow_then_reviews_end(self):
        done = mastered("one", 1) + [c.Done("one", "predict", day(3), review=True),
                                     c.Done("one", "make", day(10), True, review=True)]
        states = c.skill_states(self.ladder, done, set())
        self.assertEqual(states["one"].reviews, 2)
        self.assertEqual(states["one"].next_review, day(10 + 21))
        later = done + [c.Done("one", "predict", day(31), review=True)]
        self.assertIsNone(c.skill_states(self.ladder, later, set())["one"].next_review)
        self.assertEqual(self.next(later, known=["two", "three"], today=day(100)), None)

    def test_a_weak_last_review_starts_the_reviews_again(self):
        done = mastered("one", 1) + [c.Done("one", "predict", day(3), review=True),
                                     c.Done("one", "make", day(10), True, review=True),
                                     c.Done("one", "make", day(31), False, review=True)]
        state = c.skill_states(self.ladder, done, set())["one"]
        self.assertEqual(state.next_review, day(31 + 2))
        self.assertTrue(state.needs_practice)

    def test_an_exercise_that_is_not_a_review_does_not_move_the_review(self):
        # The test run: a Fix finished the day the skill became can-do.
        done = mastered("one", 1) + [c.Done("one", "fix", day(1))]
        state = c.skill_states(self.ladder, done, set())["one"]
        self.assertEqual(state.reviews, 0)
        self.assertEqual(state.next_review, day(1 + 2))

    def test_at_most_one_review_a_day(self):
        done = mastered("one", 1)
        self.assertTrue(self.next(done, today=day(3)).review)
        self.assertEqual(self.next(done, today=day(3), allow_review=False), c.Step("two", "predict"))

    def test_a_review_not_on_his_own_comes_back_soon_and_keeps_can_do(self):
        done = mastered("one", 1) + [c.Done("one", "make", day(3), False, review=True)]
        state = c.skill_states(self.ladder, done, set())["one"]
        self.assertIs(state.status, c.Status.CAN_DO)
        self.assertTrue(state.needs_practice)
        self.assertEqual(state.next_review, day(3 + 2))

    def test_most_overdue_review_first(self):
        done = mastered("one", 5) + mastered("three", 1)
        self.assertEqual(self.next(done, known=["two"], today=day(20)).skill_id, "three")

    def test_review_kinds_take_turns(self):
        two = self.ladder.skill("two")
        self.assertEqual([c.review_kind(two, n) for n in range(3)], ["predict", "modify", "predict"])
        self.assertEqual(c.review_kind(self.ladder.skill("three"), 0), "make")

    def test_nothing_left(self):
        done = mastered("one", 1) + mastered("two", 1) + mastered("three", 1)
        self.assertIsNone(self.next(done, today=day(2)))


class PositionTest(unittest.TestCase):
    def setUp(self):
        self.ladder = c.parse_ladder(SMALL)

    def test_numbers(self):
        pos = c.position(self.ladder, "two", "fix")
        self.assertEqual((pos.level.id, pos.level_number, pos.skill_number, pos.step_number),
                         ("A", 1, 2, 3))

    def test_kind_outside_the_steps_has_no_step_number(self):
        self.assertIsNone(c.position(self.ladder, "one", "modify").step_number)

    def test_unknown_skill(self):
        self.assertIsNone(c.position(self.ladder, "gone", "make"))

    def test_current_level(self):
        states = c.skill_states(self.ladder, [], {"one", "two"})
        self.assertEqual(c.current_level(self.ladder, states).id, "B")
        everything = c.skill_states(self.ladder, [], {"one", "two", "three"})
        self.assertIsNone(c.current_level(self.ladder, everything))


class LevelTextTest(unittest.TestCase):
    def test_sorts_skills_by_what_he_knows(self):
        ladder = c.parse_ladder(SMALL)
        states = c.skill_states(ladder, [c.Done("two", "predict", DAY)], {"one"})
        text = c.level_text(ladder, states)
        self.assertIn("Knows: skill one (x).", text)
        self.assertIn("Practising now: skill two (if).", text)
        # Not learned yet: the title only, since keywords overlap with known skills.
        self.assertIn("Not learned yet, so do not use: skill three.", text)

    def test_nothing_known_yet(self):
        ladder = c.parse_ladder(SMALL)
        self.assertIn("Knows: nothing yet.", c.level_text(ladder, c.skill_states(ladder, [], set())))


class StepForTest(unittest.TestCase):
    """The step when the parent picks a skill."""

    def setUp(self):
        self.ladder = c.parse_ladder(SMALL)

    def states(self, done=(), known=()):
        return c.skill_states(self.ladder, list(done), set(known))

    def test_first_missing_step(self):
        done = [c.Done("two", "predict", day(0))]
        self.assertEqual(c.step_for(self.ladder, self.states(done), "two"), c.Step("two", "parsons"))

    def test_more_makes_once_every_step_is_done(self):
        done = [c.Done("one", "predict", day(0)), c.Done("one", "make", day(1), False)]
        self.assertEqual(c.step_for(self.ladder, self.states(done), "one"), c.Step("one", "make"))

    def test_a_skill_he_can_do_gets_a_review(self):
        step = c.step_for(self.ladder, self.states(known={"one"}), "one")
        self.assertEqual(step, c.Step("one", "predict", review=True))

    def test_unknown_skill(self):
        with self.assertRaises(KeyError):
            c.step_for(self.ladder, self.states(), "nine")


class FunctionsAllowedTest(unittest.TestCase):
    def setUp(self):
        self.ladder = c.parse_ladder(broken(SMALL, 'keywords = []', 'keywords = ["def"]'))

    def test_not_before_the_functions_skill(self):
        states = c.skill_states(self.ladder, [], set())
        self.assertFalse(c.functions_allowed(self.ladder, states, "two"))

    def test_the_functions_skill_itself(self):
        states = c.skill_states(self.ladder, [], set())
        self.assertTrue(c.functions_allowed(self.ladder, states, "three"))

    def test_after_he_starts_functions(self):
        states = c.skill_states(self.ladder, [c.Done("three", "make", day(0))], set())
        self.assertTrue(c.functions_allowed(self.ladder, states, "two"))

    def test_shipped_ladder_has_functions_at_l4(self):
        ladder = service.load_ladder()
        states = c.skill_states(ladder, [], {s.id for s in ladder.levels[0].skills})
        self.assertFalse(c.functions_allowed(ladder, states, "elif"))
        self.assertTrue(c.functions_allowed(ladder, states, "def_basic"))


class ProjectNameTest(unittest.TestCase):
    def test_names(self):
        cases = {"Ticket price calculator. Milestone 1: ask": "Ticket price calculator",
                 "My game, version 1: a guessing game": "My game, version 1",
                 "My game, version 3 (a copy of version 2): keep": "My game, version 3",
                 "": ""}
        for capstone, name in cases.items():
            with self.subTest(capstone):
                self.assertEqual(c.project_name(capstone), name)


class ExampleTest(unittest.TestCase):
    def test_every_shipped_skill_has_an_example(self):
        for skill in service.load_ladder().skills:
            self.assertTrue(skill.example.strip(), skill.id)

    def test_example_must_be_text(self):
        with self.assertRaisesRegex(c.LadderError, "skill one: example must be text"):
            c.parse_ladder(broken(SMALL, 'keywords = ["x"]', 'keywords = ["x"]\n  example = 3'))


class StepLabelTest(unittest.TestCase):
    def test_labels(self):
        ladder = c.parse_ladder(SMALL)
        self.assertEqual(c.step_label(ladder, "two", "fix"), "A First · skill two · Fix the bug")
        self.assertEqual(c.step_label(ladder, "one", "predict", review=True),
                         "A First · skill one · Predict (review)")
        self.assertEqual(c.step_label(ladder, None, "make"), "")
        self.assertEqual(c.step_label(ladder, "gone", "make"), "(removed skill) · Make it")


if __name__ == "__main__":
    unittest.main()


PROJECT = SMALL.replace('capstone = "A game."',
                        'capstone = "A game. Milestone 1: ask. Milestone 2: answer."')


class PathTest(unittest.TestCase):
    def setUp(self):
        self.ladder = c.parse_ladder(PROJECT)
        self.a, self.b = self.ladder.levels

    def states(self, done=(), known=()):
        return c.skill_states(self.ladder, list(done), set(known))

    def rows(self, level, states, projects=None):
        return [(r.state, r.skill.id if r.skill else r.milestone)
                for r in c.path_rows(level, states, projects)]

    def test_only_the_first_skill_not_done_is_now(self):
        self.assertEqual(self.rows(self.a, self.states()),
                         [("now", "one"), ("later", "two")])
        self.assertEqual(self.rows(self.a, self.states(known=["one"])),
                         [("done", "one"), ("now", "two")])

    def test_the_project_is_one_later_row_until_the_skills_are_done(self):
        self.assertEqual(self.rows(self.b, self.states()), [("now", "three"), ("later", 0)])

    def test_then_each_milestone_is_a_row(self):
        states = self.states(known=["three"])
        self.assertEqual(self.rows(self.b, states, {"B": 1}),
                         [("done", "three"), ("done", 1), ("now", 2)])
        self.assertEqual(self.rows(self.b, states),
                         [("done", "three"), ("now", 1), ("later", 2)])

    def test_stations(self):
        stations = c.path_stations(self.ladder, self.states())
        self.assertEqual([state for _, state in stations], ["now", "later"])
        known_b = self.states(known=["three"])
        self.assertEqual([state for _, state in c.path_stations(self.ladder, known_b, {"B": 2})],
                         ["now", "done"], "a later level the parent marked known is done")
        self.assertEqual([state for _, state in c.path_stations(
            self.ladder, self.states(known=["one", "two", "three"]), {"B": 2})], ["done", "done"])

    def groups(self, states, today):
        return [(level.id, [(s.id, new) for s, new in skills])
                for level, skills in c.can_do_groups(self.ladder, states, today)]

    def test_can_do_groups_newest_level_first(self):
        self.assertEqual(self.groups(self.states(), DAY), [], "nothing yet")
        states = self.states(mastered("three", 1), known=["one"])
        self.assertEqual(self.groups(states, day(1)),
                         [("B", [("three", True)]), ("A", [("one", False)])],
                         "a level with nothing done is left out; known is never new")

    def test_a_skill_to_learn_in_plain_words(self):
        self.assertEqual(c.to_learn_text(self.ladder.skill("one")), "Do one.")
        elif_ = service.load_ladder().skill("elif")
        self.assertEqual(c.to_learn_text(elif_), "Choose between more than two cases with elif.")

    def test_new_lasts_seven_days(self):
        states = self.states(mastered("three", 1))
        self.assertEqual(self.groups(states, day(7)), [("B", [("three", True)])])
        self.assertEqual(self.groups(states, day(8)), [("B", [("three", False)])])


class MilestoneNameTest(unittest.TestCase):
    def test_names_for_the_kid_or_the_milestone_text(self):
        level = c.parse_ladder(PROJECT).level("B")
        self.assertEqual(c.milestone_name(level, 2), "answer.")
        named = c.parse_ladder(PROJECT.replace(
            "max_lines = 30", 'max_lines = 30\nmilestone_names = ["Ask it", "Answer it"]'))
        self.assertEqual(c.milestone_name(named.level("B"), 2), "Answer it")

    def test_one_name_per_milestone(self):
        with self.assertRaisesRegex(c.LadderError, "1 names, but the capstone has 2"):
            c.parse_ladder(PROJECT.replace("max_lines = 30",
                                           'max_lines = 30\nmilestone_names = ["Ask it"]'))

    def test_every_project_in_the_shipped_ladder_has_kid_names(self):
        for level in service.load_ladder().levels:
            if level.capstone:
                self.assertEqual(len(level.milestone_names), len(c.milestones(level.capstone)),
                                 level.id)


class WordsTest(unittest.TestCase):
    """`words`: what Ctrl+Space offers in the kid's editor."""

    def states(self, ladder, started=()):
        return {s.id: c.SkillState(c.Status.IN_PROGRESS if s.id in started
                                   else c.Status.NOT_STARTED) for s in ladder.skills}

    def test_words_are_python_names(self):
        ladder = c.parse_ladder(broken(SMALL, 'keywords = ["x"]',
                                       'keywords = ["x"]\n  words = ["print", "input"]'))
        self.assertEqual(ladder.skill("one").words, ("print", "input"))
        self.assertEqual(ladder.skill("two").words, ())
        for bad in ('["count = count + 1"]', '["for item"]', '"print"', '[3]'):
            with self.subTest(bad), self.assertRaisesRegex(c.LadderError,
                                                           "skill one: words must be a list"):
                c.parse_ladder(broken(SMALL, 'keywords = ["x"]', f'keywords = ["x"]\n  words = {bad}'))
        with self.assertRaisesRegex(c.LadderError, "skill one: a word is in words twice"):
            c.parse_ladder(broken(SMALL, 'keywords = ["x"]', 'keywords = ["x"]\n  words = ["a", "a"]'))

    def test_only_words_of_started_skills_and_the_current_one(self):
        ladder = service.load_ladder()
        nothing = c.taught_words(ladder, self.states(ladder))
        self.assertEqual(nothing, [])
        first = dict(c.taught_words(ladder, self.states(ladder), current="print_input"))
        self.assertEqual(first, {"print": ladder.skill("print_input").can_do,
                                 "input": ladder.skill("print_input").can_do})
        level_1 = [s.id for s in ladder.level("L1").skills]
        words = dict(c.taught_words(ladder, self.states(ladder, level_1)))
        self.assertIn("range", words)
        self.assertNotIn("def", words, "def comes at Level 4")
        self.assertNotIn("while", words)

    def test_a_word_keeps_the_line_of_the_first_skill_that_teaches_it(self):
        ladder = c.parse_ladder(broken(broken(SMALL, 'keywords = ["x"]',
                                              'keywords = ["x"]\n  words = ["if"]'),
                                       'keywords = ["if"]', 'keywords = ["if"]\n  words = ["if"]'))
        words = c.taught_words(ladder, self.states(ladder, {"one", "two"}))
        self.assertEqual(words, [("if", "I can do one.")])

    def test_shipped_words(self):
        ladder = service.load_ladder()
        every = [w for s in ladder.skills for w in s.words]
        self.assertIn("print", every)
        self.assertEqual(ladder.skill("def_basic").words, ("def",))
