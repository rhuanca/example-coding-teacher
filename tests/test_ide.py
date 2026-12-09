"""The in-page IDE: vendored files, the Pyodide download, the runner's error
reports (under CPython), the headers, /sw.js and the try page."""

import bz2
import contextlib
import hashlib
import importlib.util
import io
import sys
import tarfile
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from coding_teacher import vendor
from coding_teacher.web.app import SECURITY_HEADERS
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

    def test_the_try_page_is_for_the_kid(self):
        self.assertEqual(self.client().get("/kid/try").headers["location"], "/login")
        page = self.login("kid").get("/kid/try").text
        self.assertIn('<textarea id="code" name="code"', page)
        self.assertIn("/static/ide.js", page)
        self.assertIn('<section class="ide" hidden>', page, "no buttons without JavaScript")


if __name__ == "__main__":
    unittest.main()
