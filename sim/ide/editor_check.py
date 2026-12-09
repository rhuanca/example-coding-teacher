"""The editor on the real exercise page, in headless Chrome (throwaway database,
dummy passwords, no AI key):

    uv run --with playwright python sim/ide/editor_check.py

Checks: the given program is in the editor, Tab indents 4 spaces, Esc then Tab
leaves the editor, a draft survives a reload (and says so), the sent code is what
he typed, and no console errors. Screenshots go to sim/screenshots/ide/.
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spike import BASE, SHOTS, serve

from coding_teacher import service
from tests.test_web import PASSWORD


def code(page):
    return page.evaluate("() => document.querySelector('.CodeMirror').CodeMirror.getValue()")


def main() -> int:
    case = serve()
    ex = service.create_exercise(case.conn, "Grades", "Add a line that prints the total.",
                                 skill_id="for_range", code="total = 0\nfor n in [1, 2]:\n    total = total + n")
    SHOTS.mkdir(parents=True, exist_ok=True)
    problems, results = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_context(viewport={"width": 1100, "height": 900}).new_page()
        page.on("console", lambda m: m.type in ("error", "warning")
                and "status of 404" not in m.text and problems.append(f"console: {m.text[:160]}"))
        page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
        page.goto(BASE + "/login")
        page.fill("#username", "kid")
        page.fill("#password", PASSWORD)
        page.click("button[type=submit]")
        page.goto(f"{BASE}/kid/exercise/{ex}")

        results.append("given program in the editor: " + str(code(page).startswith("total = 0")))
        hint = page.inner_text("#code-hint")
        results.append("hint: " + hint)
        page.click(".CodeMirror-line >> nth=2")
        page.keyboard.press("End")
        page.keyboard.press("Enter")  # Python mode keeps the 4-space indent
        page.keyboard.press("Shift+Tab")  # back to the start of the line
        page.keyboard.type("print(total)")
        page.keyboard.press("Enter")
        page.keyboard.press("Tab")
        page.keyboard.type("# indented")
        results.append("after typing: " + repr(code(page)))

        # Ctrl+Space: taught words with their "I can" line, and his own names.
        page.keyboard.press("Enter")
        page.keyboard.press("Shift+Tab")
        page.keyboard.type("t")
        page.keyboard.press("Control+Space")
        page.wait_for_selector(".CodeMirror-hints")
        results.append("Ctrl+Space after 't': " + repr(page.inner_text(".CodeMirror-hints")))
        page.screenshot(path=str(SHOTS / "editor-2-words.png"), full_page=True)
        page.keyboard.press("Enter")
        page.keyboard.type(" = ")
        page.keyboard.type("r")
        page.keyboard.press("Control+Space")
        page.wait_for_selector(".CodeMirror-hints")
        results.append("Ctrl+Space after 'r': " + repr(page.inner_text(".CodeMirror-hints")))
        page.screenshot(path=str(SHOTS / "editor-3-taught.png"), full_page=True)
        page.keyboard.press("Escape")
        results.append("list closed by Esc: " + str(page.locator(".CodeMirror-hints").count() == 0))
        page.keyboard.type("x")
        page.keyboard.press("Control+Space")
        results.append("nothing found: " + repr(page.inner_text(".CodeMirror-hints")))
        page.keyboard.press("Escape")
        page.keyboard.press("Backspace")
        page.keyboard.press("Backspace")
        page.keyboard.type("w")
        page.keyboard.press("Control+Space")
        results.append("'while' is not offered yet: " + repr(page.inner_text(".CodeMirror-hints")))
        page.keyboard.press("Escape")
        results.append("after words: " + repr(code(page)))

        page.keyboard.press("Escape")
        page.keyboard.press("Tab")
        focused = page.evaluate("() => document.activeElement.id || document.activeElement.tagName")
        results.append("Esc then Tab moves focus to: " + focused)

        page.reload()
        page.wait_for_selector(".CodeMirror")
        kept = code(page)
        results.append("after reload, draft kept: " + str("print(total)" in kept))
        results.append("note: " + page.inner_text(".draft-note"))
        page.screenshot(path=str(SHOTS / "editor-1-draft.png"), full_page=True)

        page.click("button.primary")
        page.wait_for_load_state()
        sent = service.submissions_for(case.conn, ex)[-1].code
        # Browsers send a textarea with \r\n line ends (the plain box did too).
        results.append("sent code equals the editor: " + str(sent.replace("\r\n", "\n") == kept))
        drafts = page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('draft-'))")
        results.append("drafts left after sending: " + repr(drafts))
        browser.close()
    print("\n".join(results))
    print("PROBLEMS:" if problems else "No console errors.")
    print("\n".join(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
