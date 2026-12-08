"""Drive the test-run app in a real browser (Playwright, headless Chromium), as
the dad or the kid. One call = one visit: the steps run in order, a screenshot
is saved after every step that changes the page, and the page's text is printed
at the end, which is all the role agents ever see.

    uv run --with playwright python sim/browser.py ROLE STEP [STEP ...]

ROLE is dad or kid. Each role keeps its login in sim/state-ROLE.json.
Steps:
    login                 log in as ROLE (dummy password from setup.py)
    goto PATH             open http://127.0.0.1:8765 + PATH
    fill SELECTOR=VALUE   type into a field; VALUE @path reads a file
    select SELECTOR=VALUE choose an option by its value
    check SELECTOR / uncheck SELECTOR
    click SELECTOR        Playwright selector, e.g. "text=Send my code" or "#code"
    shot NAME             an extra screenshot with this name
    wait SECONDS          let a background review finish
Screenshots go to sim/screenshots/dayN-NN-ROLE-NAME.png (N from sim/day.txt).
"""

import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
BASE = "http://127.0.0.1:8765"
SHOTS = HERE / "screenshots"
PASSWORDS = {"dad": "sim-dad-password", "kid": "sim-kid-password"}  # dummy, as in setup.py
VIEWPORT = {"width": 1100, "height": 900}


def day() -> int:
    path = HERE / "day.txt"
    return int(path.read_text()) if path.exists() else 1


def shot(page, role: str, name: str) -> str:
    SHOTS.mkdir(exist_ok=True)
    n = len(list(SHOTS.glob(f"day{day()}-*.png"))) + 1
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "page"
    path = SHOTS / f"day{day()}-{n:02d}-{role}-{slug}.png"
    page.screenshot(path=path, full_page=True)
    return path.name


def value_of(text: str) -> str:
    return Path(text[1:]).read_text() if text.startswith("@") else text


def print_fields(page) -> None:
    """The page text leaves out what is typed in fields: print each filled one,
    with its id, as the person would see it in the box."""
    fields = page.eval_on_selector_all(
        "main textarea, main input[type=text], main input:not([type])",
        "els => els.filter(e => e.value).map(e => [e.id || e.name, e.value])")
    if fields:
        print("----- filled fields -----")
        for name, value in fields:
            print(f"[{name}]\n{value}\n")


def launch(p):
    try:
        return p.chromium.launch()
    except Exception:  # the cached Chromium may not match this Playwright: use Chrome
        return p.chromium.launch(channel="chrome")


def run(role: str, steps: list[str]) -> int:
    state = HERE / f"state-{role}.json"
    with sync_playwright() as p:
        browser = launch(p)
        context = browser.new_context(viewport=VIEWPORT,
                                      storage_state=str(state) if state.exists() else None)
        page = context.new_page()
        saved = []
        for step in steps:
            action, _, arg = step.partition(" ")
            if action == "login":
                page.goto(f"{BASE}/login")
                page.fill("#username", role)
                page.fill("#password", PASSWORDS[role])
                page.click("button[type=submit]")
                page.wait_for_load_state()
                saved.append(shot(page, role, "login"))
            elif action == "goto":
                page.goto(BASE + arg)
                saved.append(shot(page, role, arg.strip("/").replace("/", "-") or "home"))
            elif action in ("fill", "select"):
                selector, _, value = arg.partition("=")
                if action == "fill":
                    page.fill(selector, value_of(value))
                else:
                    page.select_option(selector, value)
            elif action in ("check", "uncheck"):
                getattr(page, action)(arg)
            elif action == "click":
                page.click(arg)
                page.wait_for_load_state()
                saved.append(shot(page, role, "after " + arg.removeprefix("text=")))
            elif action == "shot":
                saved.append(shot(page, role, arg))
            elif action == "wait":
                page.wait_for_timeout(float(arg) * 1000)
                page.reload()
            else:
                print(f"Unknown step: {step}", file=sys.stderr)
                return 2
        context.storage_state(path=str(state))
        print(f"URL: {page.url}")
        print(f"Screenshots: {', '.join(saved) or '(none)'}")
        print("----- page text -----")
        print(page.inner_text("main") if page.query_selector("main") else page.inner_text("body"))
        print_fields(page)
        browser.close()
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in PASSWORDS:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    sys.exit(run(sys.argv[1], sys.argv[2:]))
