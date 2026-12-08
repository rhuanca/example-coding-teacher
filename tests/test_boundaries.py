"""Module boundaries that must not erode as the app grows.

- core.py and curriculum.py stay pure: stdlib imports only, and no I/O modules.
- Only reviewer.py and generator.py may import the Anthropic SDK.
"""

import ast
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "src" / "coding_teacher"
LLM_MODULES = {"reviewer.py", "generator.py"}
PURE_MODULES = ["core.py", "curriculum.py", "answers.py", "visuals.py"]
NO_IO_IN_CORE = {"sqlite3", "socket", "subprocess", "os", "io", "urllib", "http", "asyncio"}


def top_level_imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:  # `from .db import x` is an import of our own package
                names.add("coding_teacher")
            elif node.module:
                names.add(node.module.split(".")[0])
    return names


class ImportScanTest(unittest.TestCase):
    def test_relative_import_is_seen(self):
        import tempfile

        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("from .db import connect\n")
        self.addCleanup(Path(f.name).unlink)
        self.assertIn("coding_teacher", top_level_imports(Path(f.name)))


class BoundariesTest(unittest.TestCase):
    def test_pure_modules_import_only_stdlib_without_io(self):
        for name in PURE_MODULES:
            with self.subTest(name):
                imports = top_level_imports(PACKAGE / name)
                self.assertLessEqual(imports, set(sys.stdlib_module_names), imports)
                self.assertFalse(imports & NO_IO_IN_CORE, imports & NO_IO_IN_CORE)

    def test_only_llm_modules_import_anthropic(self):
        offenders = [
            str(path.relative_to(PACKAGE))
            for path in PACKAGE.rglob("*.py")
            if path.name not in LLM_MODULES and "anthropic" in top_level_imports(path)
        ]
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
