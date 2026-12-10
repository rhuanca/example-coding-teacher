"""The kid's pages: icons (static/icons.svg) beside the words they stand for."""

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from coding_teacher import curriculum, service
from tests.support import LADDER
from tests.test_web import WebTestCase

WEB = Path(curriculum.__file__).parent / "web"
SVG = "{http://www.w3.org/2000/svg}"


def sprite_ids() -> set[str]:
    root = ET.parse(WEB / "static" / "icons.svg").getroot()
    return {s.get("id") for s in root.iter(f"{SVG}symbol")}


def icons_on(page: str) -> list[str]:
    return re.findall(r'<use href="/static/icons\.svg#([\w-]*)"></use>', page)


class SpriteTest(unittest.TestCase):
    def test_every_icon_a_template_names_is_drawn(self):
        named = set()
        for template in (WEB / "templates").rglob("*.html"):
            named |= set(re.findall(r'icon\("([\w-]+)"\)', template.read_text()))
        self.assertTrue(named)
        self.assertLessEqual(named, sprite_ids())

    def test_icons_are_lines_in_the_text_colour(self):
        text = (WEB / "static" / "icons.svg").read_text()
        self.assertNotIn("<animate", text)
        self.assertNotIn("<script", text)
        self.assertNotIn("#", re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL),
                         "no fixed colours: the icons take the colour of the text")


class StepIconsTest(WebTestCase):
    def test_each_step_box_has_its_kind_icon_and_its_word(self):
        kid = self.login("kid")
        ex = service.create_exercise(self.conn, "P", "Read it.", skill_id="elif", kind="predict",
                                     code="print(1)", answer="1")
        page = kid.get(f"/kid/exercise/{ex}").text
        boxes = page[page.index('<ol class="step-boxes"'):page.index("</ol>")]
        skill = next(s for lv in LADDER.levels for s in lv.skills if s.id == "elif")
        self.assertEqual(len(icons_on(boxes)), len(skill.steps))
        self.assertLessEqual(set(icons_on(boxes)), sprite_ids())
        for kind in skill.steps:
            self.assertIn(curriculum.KIND_LABELS[kind], boxes)
        self.assertIn('aria-hidden="true"', boxes, "a screen reader reads the word, not the icon")

    def test_every_kind_has_an_icon(self):
        # Render one exercise of each kind: the step box for it must draw a known icon.
        kid = self.login("kid")
        skills = [s for lv in LADDER.levels for s in lv.skills]
        for kind in curriculum.KINDS:
            with self.subTest(kind=kind):
                skill = next(s for s in skills if kind in s.steps)
                ex = service.create_exercise(self.conn, kind, "Do it.", skill_id=skill.id,
                                             kind=kind, code="print(1)", answer="1")
                page = kid.get(f"/kid/exercise/{ex}").text
                now = re.search(r'<li class="now">(.*?)</li>', page, re.DOTALL)
                self.assertIsNotNone(now)
                self.assertEqual(len(icons_on(now.group(1))), 1)
                self.assertLessEqual(set(icons_on(now.group(1))), sprite_ids())


if __name__ == "__main__":
    unittest.main()
