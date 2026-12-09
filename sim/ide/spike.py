"""The Run console on the kid's exercise page: run the app on a throwaway in-memory
database (dummy passwords, no AI key) and drive it in headless Chrome.

    uv run --with playwright python sim/ide/spike.py

Checks: no CSP violations, Python gets ready, input() works on the first visit and
after a reload, Stop ends an endless loop and a program waiting at input(), an
error names his line, and nothing he does in the console sends his code.
Screenshots go to sim/screenshots/ide/.
"""

import sys
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.test_web import PASSWORD, WebTestCase

PORT = 8766
BASE = f"http://127.0.0.1:{PORT}"
SHOTS = ROOT / "sim" / "screenshots" / "ide"


def serve():
    case = WebTestCase("run")
    case.run = lambda: None
    case.setUp()
    server = uvicorn.Server(uvicorn.Config(case.app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            return case
        time.sleep(0.05)
    raise SystemExit("server did not start")


def set_code(page, code):
    page.evaluate("code => document.querySelector('.CodeMirror').CodeMirror.setValue(code)", code)


def console_text(page):
    return page.inner_text("pre.console")


def answer(page, text):
    page.wait_for_selector(".console-input:not([hidden])", timeout=15000)
    page.fill("#console-answer", text)
    page.press("#console-answer", "Enter")


def wait_status(page, words, timeout=60000):
    page.wait_for_function("w => document.querySelector('.ide-status').textContent.includes(w)",
                           arg=words, timeout=timeout)


def main() -> int:
    case = serve()
    from coding_teacher import service
    ex = service.create_exercise(case.conn, "Guess", "Make a guessing game.",
                                 skill_id="random", code="print('start here')\n")
    SHOTS.mkdir(parents=True, exist_ok=True)
    problems, results = [], []
    step = ["login"]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_context(viewport={"width": 1100, "height": 900}).new_page()
        # Expected and harmless: no favicon (404 at login), and the read that Stop cuts off
        # when it ends a worker waiting at input().
        expected = ("status of 404", "__SyncMessageServiceWorkerInput__/read",
                    "Error thrown in read")
        page.on("console", lambda m: m.type in ("error", "warning")
                and not (any(x in m.text for x in expected)
                         and step[0] in ("login", "stop at input"))
                and problems.append(f"[{step[0]}] console {m.type}: {m.text[:160]}"))
        page.on("pageerror", lambda e: problems.append(f"[{step[0]}] page error: {e}"))
        page.add_init_script("document.addEventListener('securitypolicyviolation', e => "
                             "console.error('CSP violation: ' + e.violatedDirective + ' ' + e.blockedURI))")
        page.goto(BASE + "/login")
        page.fill("#username", "kid")
        page.fill("#password", PASSWORD)
        page.click("button[type=submit]")

        start = time.monotonic()
        step[0] = "first visit"
        page.goto(f"{BASE}/kid/exercise/{ex}")
        wait_status(page, "Python is ready")
        results.append(f"first visit: ready in {time.monotonic() - start:.1f} s")

        set_code(page, 'name = input("Your name: ")\nage = int(input("Age: "))\n'
                       'print(f"Hello {name}, next year you are {age + 1}.")\n')
        page.click("button.run")
        answer(page, "Sam")
        answer(page, "10")
        wait_status(page, "finished")
        results.append("first visit, input(): " + repr(console_text(page)))
        page.screenshot(path=str(SHOTS / "spike-1-input.png"), full_page=True)

        step[0] = "reload"
        page.reload()
        start = time.monotonic()
        wait_status(page, "Python is ready")
        results.append(f"after reload: ready in {time.monotonic() - start:.1f} s")
        set_code(page, 'x = input("Type: ")\nprint("got", x)\n')
        page.click("button.run")
        answer(page, "yes")
        wait_status(page, "finished")
        results.append("after reload, input(): " + repr(console_text(page)))

        step[0] = "stop loop"
        set_code(page, "while True:\n    pass\n")
        page.click("button.run")
        time.sleep(1)
        start = time.monotonic()
        page.click("button.stop")
        wait_status(page, "Python is ready")
        results.append(f"Stop endless loop: new Python ready in {time.monotonic() - start:.1f} s; "
                       + repr(console_text(page)))

        step[0] = "stop at input"
        set_code(page, 'a = input("Waiting: ")\n')
        page.click("button.run")
        page.wait_for_selector(".console-input:not([hidden])", timeout=15000)
        page.click("button.stop")
        wait_status(page, "Python is ready")
        results.append("Stop at input(): ok; answer box hidden = "
                       + str(page.is_hidden(".console-input")))

        step[0] = "error"
        set_code(page, 'score = 3\nprint("start")\nprint(scor)\n')
        page.click("button.run")
        wait_status(page, "stopped")
        results.append("error: " + repr(console_text(page)))
        results.append("marked line: " + str(page.evaluate(
            "() => [...document.querySelectorAll('.CodeMirror-code > div')]"
            ".findIndex(d => d.querySelector('.line-stopped')) + 1")))
        page.screenshot(path=str(SHOTS / "spike-2-error.png"), full_page=True)

        step[0] = "import js"
        set_code(page, 'import js\n')
        page.click("button.run")
        wait_status(page, "stopped")
        results.append("import js: " + repr(console_text(page).strip().splitlines()[-2:]))
        results.append("code sent to Dad while running: "
                       + str(len(service.submissions_for(case.conn, ex))) + " times")
        results.append("still on the exercise page: " + str(page.url.endswith(f"/kid/exercise/{ex}")))
        browser.close()
    print("\n".join(results))
    print("PROBLEMS:" if problems else "No console errors, no CSP violations.")
    print("\n".join(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
