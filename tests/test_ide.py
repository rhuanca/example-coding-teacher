"""The in-page IDE: vendored files, the Pyodide download, the runner's error
reports (under CPython), the headers, /sw.js and the try page."""

import asyncio
import bz2
import contextlib
import hashlib
import importlib.util
import io
import re
import sys
import tarfile
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from coding_teacher import service, vendor
from coding_teacher.web.app import SECURITY_HEADERS
from tests.support import LADDER, FakeReviewer
from tests.test_web import WebTestCase

STATIC = Path(vendor.__file__).parent / "web" / "static"


def load_runner_support():
    spec = importlib.util.spec_from_file_location("runner_support", STATIC / "runner_support.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rs = load_runner_support()


def run(code: str, stdin: str = "") -> tuple[dict | None, str]:
    out = io.StringIO()
    old_stdin = sys.stdin
    sys.stdin = io.StringIO(stdin)
    try:
        with contextlib.redirect_stdout(out):
            result = rs.run(code)
    finally:
        sys.stdin = old_stdin
    return result, out.getvalue()


class VendoredFilesTest(unittest.TestCase):
    def test_committed_files_match_their_checksums(self):
        root = STATIC / "vendor"
        lines = (root / "SHA256SUMS").read_text().split("\n")
        entries = [line.split("  ", 1) for line in lines if line.strip()]
        self.assertGreater(len(entries), 5)
        for digest, name in entries:
            with self.subTest(name):
                self.assertEqual(hashlib.sha256((root / name).read_bytes()).hexdigest(), digest)


def fake_release(files=vendor.PYODIDE_FILES) -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as archive:
        for name in files:
            data = f"content of {name}".encode()
            info = tarfile.TarInfo(f"pyodide/{name}")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return bz2.compress(raw.getvalue())


class FetchPyodideTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name) / "pyodide"
        self.release = fake_release()
        self.urls = []

    def download(self, url):
        self.urls.append(url)
        return self.release

    def test_a_good_download_is_unpacked_once(self):
        with unittest.mock.patch.object(vendor, "PYODIDE_SHA256",
                                        hashlib.sha256(self.release).hexdigest()):
            self.assertTrue(vendor.fetch_pyodide(self.target, self.download))
            self.assertFalse(vendor.fetch_pyodide(self.target, self.download), "already there")
        self.assertEqual(self.urls, [vendor.PYODIDE_URL])
        self.assertEqual((self.target / "pyodide.mjs").read_text(), "content of pyodide.mjs")

    def test_a_wrong_checksum_writes_nothing(self):
        with self.assertRaisesRegex(vendor.VendorError, "Nothing was written"):
            vendor.fetch_pyodide(self.target, self.download)
        self.assertFalse(self.target.exists())

    def test_a_release_without_a_needed_file_is_refused(self):
        self.release = fake_release(vendor.PYODIDE_FILES[:-1])
        with (unittest.mock.patch.object(vendor, "PYODIDE_SHA256",
                                         hashlib.sha256(self.release).hexdigest()),
              self.assertRaisesRegex(vendor.VendorError, "lacks package.json")):
            vendor.fetch_pyodide(self.target, self.download)

    def test_the_pinned_url_is_the_official_release(self):
        self.assertTrue(vendor.PYODIDE_URL.startswith(
            "https://github.com/pyodide/pyodide/releases/download/"))


class RunnerSupportTest(unittest.TestCase):
    def test_a_program_that_ends_normally(self):
        result, out = run('name = input("Name: ")\nprint(f"Hi {name}")\n', "Sam\n")
        self.assertIsNone(result)
        self.assertEqual(out, "Name: Hi Sam\n")

    def test_an_error_names_his_line_and_explains(self):
        result, out = run('score = 3\nprint("start")\nprint(scor)\n')
        self.assertEqual(out, "start\n")
        self.assertEqual(result["line"], 3)
        self.assertEqual(result["error"], "NameError: name 'scor' is not defined")
        self.assertIn("Check the spelling", result["hint"])

    def test_an_error_inside_his_function_names_the_line_in_the_function(self):
        result, _ = run("def half(x):\n    return x / 0\n\nhalf(4)\n")
        self.assertEqual((result["line"], result["hint"]), (2, rs.HINTS["ZeroDivisionError"]))

    def test_syntax_errors(self):
        result, _ = run('if x == 1\n    print("one")\n')
        self.assertEqual(result["line"], 1)
        self.assertTrue(result["error"].startswith("SyntaxError: expected ':'"), result["error"])
        self.assertIn("missing colon", result["hint"])
        result, _ = run("if True:\nprint(1)\n")
        self.assertEqual(result["line"], 2)
        self.assertIn("4 more spaces", result["hint"])

    def test_text_and_number_mistakes(self):
        result, _ = run('age = input("Age: ")\nprint(age + 1)\n', "10\n")
        self.assertEqual((result["line"], result["hint"]), (2, rs.TEXT_AND_NUMBER))
        result, _ = run('n = int(input("Number: "))\n', "ten\n")
        self.assertEqual(result["hint"], rs.NOT_A_NUMBER)

    def test_exit_is_a_normal_end(self):
        self.assertEqual(run('print("bye")\nexit()\nprint("never")\n'), (None, "bye\n"))

    def test_his_code_cannot_import_the_browser(self):
        result, _ = run("import js\n")
        self.assertEqual(result["line"], 1)
        self.assertIn("ModuleNotFoundError", result["error"])
        self.assertNotIn("js", sys.modules, "the block is lifted after his program")

    def test_each_run_starts_fresh(self):
        run("secret = 7\n")
        result, _ = run("print(secret)\n")
        self.assertIn("NameError", result["error"])


class HeadersTest(WebTestCase):
    def test_python_may_run_as_webassembly_but_nothing_loads_from_elsewhere(self):
        csp = SECURITY_HEADERS["Content-Security-Policy"]
        self.assertEqual(csp, "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
                              "worker-src 'self'; frame-ancestors 'none'")
        self.assertNotIn("'unsafe-eval'", csp.replace("'wasm-unsafe-eval'", ""))
        response = self.client().get("/login")
        self.assertEqual(response.headers["content-security-policy"], csp)
        self.assertNotIn("cross-origin-embedder-policy", response.headers)

    def test_the_service_worker_is_served_from_the_root(self):
        response = self.client().get("/sw.js")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "text/javascript; charset=utf-8")
        self.assertIn("serviceWorkerFetchListener", response.text)



class ExerciseEditorTest(WebTestCase):
    def page(self, exercise_id):
        return self.login("kid").get(f"/kid/exercise/{exercise_id}").text

    def test_the_editor_loads_where_he_writes_code(self):
        page = self.page(service.create_exercise(self.conn, "T", "B", code="total = 0"))
        self.assertIn('<textarea id="code" name="code"', page, "the plain box stays without JS")
        self.assertIn('/static/editor.js"></script>', page)
        self.assertIn("codemirror-5.65.20/lib/codemirror.css", page)
        self.assertIn("/static/ide.js", page)
        self.assertIn('<section class="ide" aria-label="Run your program" hidden>', page,
                      "no Run button without JavaScript")
        start = page.index('<form method="post" action="/kid/exercise/')
        form = page[start:page.index("</form>", start)]
        self.assertIn('class="ide"', form, "Run sits under the editor")
        console = form[form.index('class="ide"'):form.index("</section>")]
        self.assertEqual(len(re.findall(r"<button", console)), 3)
        for button in re.findall(r"<button[^>]*>", console):
            self.assertIn('type="button"', button, "no button of the console sends the form")
        self.assertNotIn("<form", form[1:], "no form inside the form")

    def test_each_round_keeps_its_own_draft(self):
        ex = service.create_exercise(self.conn, "T", "B")
        self.assertIn(f'data-draft="exercise-{ex}-0"', self.page(ex))
        service.kid_submit(self.conn, ex, "x = 1", None)
        asyncio.run(service.run_review(self.conn, FakeReviewer(), ex, "m", 50, LADDER))
        service.send_feedback(self.conn, ex, ["Rename x.", "Name it."])
        self.assertIn(f'data-draft="exercise-{ex}-1"', self.page(ex))

    def test_round_two_starts_from_the_code_he_sent(self):
        ex = service.create_exercise(self.conn, "T", "B", code="given = 0")
        service.kid_submit(self.conn, ex, "mine = 1", None)
        asyncio.run(service.run_review(self.conn, FakeReviewer(), ex, "m", 50, LADDER))
        service.send_feedback(self.conn, ex, ["Rename x.", "Name it."])
        self.assertIn('aria-describedby="code-hint">mine = 1</textarea>', self.page(ex))

    def test_no_editor_when_there_is_nothing_to_write(self):
        ex = service.create_exercise(self.conn, "T", "B")
        service.kid_submit(self.conn, ex, "x = 1", None)
        page = self.page(ex)
        self.assertNotIn("editor.js", page)
        self.assertNotIn("ide.js", page)
        self.assertNotIn("codemirror.css", page)


class PredictRunTest(WebTestCase):
    def test_run_comes_after_he_answers_on_a_read_only_program(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "P", "Read it.", skill_id="elif", kind="predict",
                                     code="print(1)\nprint(2)", answer="1\n2")
        page = kid.get(f"/kid/exercise/{ex}").text
        self.assertNotIn("ide.js", page, "no Run before he writes his answer")
        self.assertNotIn("print(1)", page[page.index('id="result"'):], "the program is above")
        token = self.csrf(kid, f"/kid/exercise/{ex}")
        kid.post(f"/kid/exercise/{ex}/predict", data={"_csrf": token, "prediction": "1\n2"})
        page = kid.get(f"/kid/exercise/{ex}").text
        self.assertIn("Now run the program", page)
        self.assertIn('<textarea id="code" rows="2" readonly spellcheck="false">print(1)\nprint(2)'
                      "</textarea>", page)
        self.assertNotIn('name="code"', page, "nothing to send")
        self.assertIn("/static/ide.js", page)
        self.assertNotIn("taught-words", page, "no words to complete in a program he only reads")
        self.assertIn("Press Run. Did it print the same", page)
        self.assertNotIn("your computer", page)


class WordsPageTest(WebTestCase):
    def page(self):
        return self.login("kid").get("/kid/words").text

    def test_nothing_started_yet(self):
        page = self.page()
        self.assertIn("You have not started a skill yet.", page)
        self.assertIn('href="/kid/words" aria-current="page">Words I know</a>', page)

    def test_the_skill_of_an_open_exercise_with_its_example(self):
        service.create_exercise(self.conn, "T", "B", skill_id="print_input")
        page = self.page()
        self.assertIn("Level 1: Basics", page)
        self.assertIn("I can show text with print and ask a question with input.", page)
        self.assertIn("<code>input</code>", page)
        self.assertIn("What is your name?", page, "the example")
        self.assertNotIn("for loops", page, "nothing he has not started")

    def test_known_skills_are_listed_and_later_levels_are_not(self):
        service.mark_skills(self.conn, LADDER, [s.id for s in LADDER.level("L1").skills],
                            "known")
        page = self.page()
        self.assertIn("for loops with range", page)
        self.assertNotIn("Level 2", page)
        self.assertNotIn("<code>def</code>", page)

    def test_for_the_kid_only(self):
        self.assertEqual(self.client().get("/kid/words").headers["location"], "/login")

    def test_linked_under_the_editor(self):
        ex = service.create_exercise(self.conn, "T", "B", skill_id="print_input")
        page = self.login("kid").get(f"/kid/exercise/{ex}").text
        self.assertIn('<a href="/kid/words" target="_blank" rel="noopener">Words I know '
                      "(opens in a new tab)</a>", page)


class CompletionTest(WebTestCase):
    def page(self, exercise_id):
        return self.login("kid").get(f"/kid/exercise/{exercise_id}").text

    def test_on_by_default_and_the_parent_can_switch_it_off(self):
        self.assertTrue(service.completion_on(self.conn))
        service.set_completion(self.conn, False)
        self.assertFalse(service.completion_on(self.conn))
        service.set_completion(self.conn, True)
        self.assertTrue(service.completion_on(self.conn))

    def test_the_page_carries_the_words_of_this_skill(self):
        page = self.page(service.create_exercise(self.conn, "T", "B", skill_id="print_input"))
        self.assertIn('<script type="application/json" id="taught-words">', page)
        self.assertIn('["print", "I can show text with print', page)
        self.assertNotIn('"def"', page)
        self.assertIn("addon/hint/show-hint.js", page)
        self.assertIn("addon/hint/show-hint.css", page)

    def test_switched_off_the_page_has_no_words(self):
        service.set_completion(self.conn, False)
        page = self.page(service.create_exercise(self.conn, "T", "B", skill_id="print_input"))
        self.assertNotIn("taught-words", page)
        self.assertNotIn("show-hint", page)
        self.assertIn("/static/editor.js", page, "the editor stays")

    def test_the_switch_on_the_plan_page(self):
        dad = self.login("dad")
        self.assertIn("Now: <strong>on</strong>", dad.get("/parent/plan").text)
        token = self.csrf(dad, "/parent/plan")
        r = dad.post("/parent/plan/completion", data={"_csrf": token, "completion": "off"})
        self.assertEqual(r.status_code, 303)
        self.assertFalse(service.completion_on(self.conn))
        self.assertIn("Now: <strong>off</strong>", dad.get("/parent/plan").text)
        dad.post("/parent/plan/completion", data={"_csrf": token, "completion": "on"})
        self.assertTrue(service.completion_on(self.conn))

    def test_only_the_parent_switches_it(self):
        kid = self.login("kid")
        r = kid.post("/parent/plan/completion",
                     data={"_csrf": self.csrf(kid, "/kid"), "completion": "off"})
        self.assertNotEqual(r.status_code, 303)
        self.assertTrue(service.completion_on(self.conn))


if __name__ == "__main__":
    unittest.main()
