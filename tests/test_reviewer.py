import asyncio
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import anthropic
import httpx2

from coding_teacher import reviewer
from coding_teacher.reviewer import (
    REVIEW_SCHEMA,
    ReviewFailed,
    build_user_message,
    code_facts,
    parse_response,
    review_code,
)

CHANGE_1 = {
    "category": "structure",
    "line_hint": "lines 1-5",
    "why_for_parent": "All code is at top level.",
    "draft_for_kid": "Put lines 1 to 5 inside a function called main.",
}
CHANGE_2 = {
    "category": "naming",
    "line_hint": "line 2",
    "why_for_parent": "x says nothing.",
    "draft_for_kid": "On line 2, rename x to total.",
}
GOOD_REPLY = {
    "parent_summary": "Works. Next: functions.",
    "praise": " Line 4 adds each number to the total. ",
    "changes": [CHANGE_1, CHANGE_2],
}
LEVEL = "Knows: if and else.\nNot learned yet, so do not use: making a function."


def fake_response(text=None, stop_reason="end_turn"):
    content = [SimpleNamespace(type="thinking", thinking="")]
    if text is not None:
        content.append(SimpleNamespace(type="text", text=text))
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=content,
        model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=321, output_tokens=123),
    )


class FakeClient:
    def __init__(self, response=None, error=None):
        self.kwargs = None
        create = self._create

        self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))
        self._response, self._error = response, error

    async def _create(self, **kwargs):
        self.kwargs = kwargs
        if self._error:
            raise self._error
        return self._response


class CodeFactsTest(unittest.TestCase):
    def test_counts_functions(self):
        facts = code_facts("def a():\n    pass\n\ndef b():\n    pass\n")
        self.assertIn("2 functions (a, b)", facts)

    def test_no_functions(self):
        self.assertIn("0 functions (none)", code_facts("x = 1\nprint(x)\n"))

    def test_syntax_error_line(self):
        self.assertIn("SyntaxError on line 2", code_facts("x = 1\nif x\n    pass\n"))

    def test_does_not_run_code(self):
        with mock.patch("builtins.print") as fake_print:
            code_facts("print('hello')\n")
        fake_print.assert_not_called()


class PromptTest(unittest.TestCase):
    def test_code_is_numbered_and_delimited(self):
        msg = build_user_message("Add numbers", "a = 1\nb = 2", 1, [], LEVEL)
        self.assertIn("<child_code>\n  1 | a = 1\n  2 | b = 2\n</child_code>", msg)
        self.assertIn("<exercise>\nAdd numbers\n</exercise>", msg)

    def test_round_two_includes_earlier_feedback(self):
        msg = build_user_message("t", "x = 1", 2, ["Change 1 of 1: rename x"], LEVEL)
        self.assertIn("round 2", msg)
        self.assertIn("rename x", msg)
        self.assertIn("Do not ask for the same change again", msg)

    def test_says_what_the_child_knows(self):
        msg = build_user_message("t", "x = 1", 1, [], LEVEL)
        self.assertIn(f"<child_level>\n{LEVEL}\n</child_level>", msg)
        self.assertIn("not learned yet", reviewer.SYSTEM_PROMPT)
        self.assertNotIn("knows variables, functions", reviewer.SYSTEM_PROMPT)

    def test_schema_asks_for_praise_and_a_list_of_changes(self):
        self.assertEqual(REVIEW_SCHEMA["required"], ["parent_summary", "praise", "changes"])
        self.assertEqual(REVIEW_SCHEMA["properties"]["changes"]["type"], "array")
        self.assertFalse(REVIEW_SCHEMA["additionalProperties"])
        self.assertIn("zero, one or two", reviewer.SYSTEM_PROMPT)


class ParseResponseTest(unittest.TestCase):
    def test_good_reply(self):
        review = parse_response(fake_response(json.dumps(GOOD_REPLY)))
        self.assertEqual(review.praise, "Line 4 adds each number to the total.")
        self.assertEqual(review.changes[0].category, "structure")
        self.assertEqual(review.changes[1].draft_for_kid, "On line 2, rename x to total.")
        self.assertEqual((review.input_tokens, review.output_tokens), (321, 123))

    def test_no_change_is_a_good_reply(self):
        review = parse_response(fake_response(json.dumps({**GOOD_REPLY, "changes": []})))
        self.assertEqual(review.changes, ())

    def test_at_most_two_changes_are_kept(self):
        three = {**GOOD_REPLY, "changes": [CHANGE_1, CHANGE_2, CHANGE_1]}
        self.assertEqual(len(parse_response(fake_response(json.dumps(three))).changes), 2)

    def test_refusal(self):
        with self.assertRaisesRegex(ReviewFailed, "declined"):
            parse_response(fake_response(None, stop_reason="refusal"))

    def test_cut_off(self):
        with self.assertRaisesRegex(ReviewFailed, "cut off"):
            parse_response(fake_response("{", stop_reason="max_tokens"))

    def test_no_text(self):
        with self.assertRaisesRegex(ReviewFailed, "empty"):
            parse_response(fake_response(None))

    def test_bad_json_and_missing_field(self):
        bad_change = {**GOOD_REPLY, "changes": [{"category": "naming"}]}
        for text in ["not json", json.dumps({"parent_summary": "x"}), json.dumps(bad_change),
                     json.dumps({**GOOD_REPLY, "changes": "none"})]:
            with self.subTest(text=text), self.assertRaisesRegex(ReviewFailed, "format"):
                parse_response(fake_response(text))


class AidTest(unittest.TestCase):
    def test_every_change_must_say_whether_it_has_a_picture(self):
        change = reviewer._SUGGESTION_SCHEMA
        self.assertIn("aid", change["required"])
        self.assertEqual(set(reviewer.AID_SCHEMA["required"]),
                         set(reviewer.AID_SCHEMA["properties"]))
        self.assertIn("Never for logic", reviewer.SYSTEM_PROMPT)

    def test_a_picture_is_checked_against_the_code(self):
        aid = {"kind": "highlight", "lines": [2, 40], "before": "", "after": "", "columns": [],
               "rows": []}
        reply = {**GOOD_REPLY, "changes": [{**CHANGE_1, "aid": aid}, CHANGE_2]}
        review = parse_response(fake_response(json.dumps(reply)), code_lines=5)
        self.assertEqual(review.changes[0].aid, {"kind": "highlight", "lines": [2]})
        self.assertIsNone(review.changes[1].aid)

    def test_a_logic_fix_as_before_after_is_dropped(self):
        aid = {"kind": "before_after", "lines": [], "before": "if x = 1:", "after": "if x == 1:",
               "columns": [], "rows": []}
        reply = {**GOOD_REPLY, "changes": [{**CHANGE_1, "category": "logic", "aid": aid}]}
        self.assertIsNone(parse_response(fake_response(json.dumps(reply)), 5).changes[0].aid)

    def test_review_code_counts_the_lines_of_his_code(self):
        aid = {"kind": "highlight", "lines": [2], "before": "", "after": "", "columns": [],
               "rows": []}
        reply = {**GOOD_REPLY, "changes": [{**CHANGE_1, "aid": aid}]}
        client = FakeClient(response=fake_response(json.dumps(reply)))
        review = asyncio.run(review_code(client, "m", "t", "a = 1\nb = 2", 1, [], LEVEL))
        self.assertEqual(review.changes[0].aid["lines"], [2])


class ReviewCodeTest(unittest.TestCase):
    def test_request_shape(self):
        client = FakeClient(response=fake_response(json.dumps(GOOD_REPLY)))
        asyncio.run(review_code(client, "claude-opus-5-5", "task", "x = 1", 1, [], LEVEL))
        kw = client.kwargs
        self.assertEqual(kw["model"], "claude-opus-5-5")
        self.assertEqual(kw["output_config"]["format"]["schema"], REVIEW_SCHEMA)
        self.assertEqual(kw["output_config"]["effort"], "medium")
        self.assertNotIn("tool_choice", kw)
        self.assertEqual(kw["betas"], ["server-side-fallback-2026-07-01"])
        self.assertEqual(kw["fallbacks"], "default")
        self.assertIn("x = 1", kw["messages"][0]["content"])
        self.assertIn(LEVEL, kw["messages"][0]["content"])

    def test_api_errors_become_review_failed(self):
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        errors = [
            anthropic.APITimeoutError(request=request),
            anthropic.APIConnectionError(request=request),
            anthropic.APIStatusError(
                "boom", response=httpx2.Response(500, request=request), body=None
            ),
        ]
        for error in errors:
            with self.subTest(error=type(error).__name__), self.assertRaises(ReviewFailed):
                asyncio.run(review_code(FakeClient(error=error), "m", "t", "x", 1, [], LEVEL))


class CredentialTest(unittest.TestCase):
    """The API key may only ever go to the Claude API."""

    def test_client_talks_only_to_anthropic_even_if_env_says_otherwise(self):
        env = {
            "ANTHROPIC_API_KEY": "dummy-key-for-tests",
            "ANTHROPIC_BASE_URL": "https://evil.example",
        }
        with mock.patch.dict(os.environ, env):
            review_fn = reviewer.make_review_fn("claude-opus-5-5")
        client = review_fn.args[0]
        self.assertEqual(client.base_url.host, "api.anthropic.com")
        self.assertEqual(client.base_url.scheme, "https")

    def test_client_has_a_short_timeout(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "dummy-key-for-tests"}):
            client = reviewer.make_review_fn("m").args[0]
        self.assertLessEqual(client.timeout, 120)
        self.assertLessEqual(client.max_retries, 1)


if __name__ == "__main__":
    unittest.main()
