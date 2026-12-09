"""Runs the kid's program in the browser (inside Pyodide, in a Web Worker) and
explains an error in plain words. Pure Python: the tests import it under CPython.

run(code) returns None when the program ended normally, or a dict:
{"line": 7, "error": "NameError: name 'scor' is not defined", "hint": "..."}.
"""

import sys
import traceback

FILENAME = "my_program"
BLOCKED = ("js", "pyodide", "pyodide_js")  # his code cannot reach the page or the network

HINTS = {
    "IndentationError": "The spaces at the start of this line are not right. Lines inside an "
                        "if, for, while or def start with 4 more spaces than the line above.",
    "SyntaxError": "Python could not read this line. Look for a missing colon, bracket or quote, "
                   "here or at the end of the line above.",
    "NameError": "Python does not know this name. Check the spelling, and that the variable "
                 "gets its value before this line.",
    "ZeroDivisionError": "A number was divided by 0.",
    "IndexError": "The list has no item at this position. The first item is at position 0.",
    "KeyError": "The dictionary has no such key. Check the spelling.",
    "AttributeError": "This value has no method with that name. Check the spelling.",
    "RecursionError": "A function called itself again and again without stopping.",
}
TEXT_AND_NUMBER = ("You used text and a number together. Make the number text with str(), "
                   "use an f-string, or make the text a number with int().")
NOT_A_NUMBER = "int() got text that is not a whole number, such as a word or an empty answer."


def hint(error: BaseException) -> str:
    name = type(error).__name__
    message = str(error)
    if name == "TypeError" and "str" in message and "int" in message:
        return TEXT_AND_NUMBER
    if name == "ValueError" and "invalid literal for int()" in message:
        return NOT_A_NUMBER
    if isinstance(error, IndentationError):
        return HINTS["IndentationError"]
    return HINTS.get(name, "")


def _his_line(error: BaseException) -> int | None:
    """The last line of his own program in the traceback (not Python's own files)."""
    if isinstance(error, SyntaxError) and error.filename == FILENAME:
        return error.lineno
    lines = [frame.lineno for frame in traceback.extract_tb(error.__traceback__)
             if frame.filename == FILENAME]
    return lines[-1] if lines else None


def report(error: BaseException) -> dict:
    if isinstance(error, SyntaxError):
        text = f"{type(error).__name__}: {error.msg}"
    else:
        text = "".join(traceback.format_exception_only(error)).strip()
    return {"line": _his_line(error), "error": text, "hint": hint(error)}


def run(code: str) -> dict | None:
    """Run his program in a fresh namespace, as `python my_program.py` would."""
    saved = {name: sys.modules.get(name) for name in BLOCKED}
    for name in BLOCKED:
        sys.modules[name] = None  # `import js` now raises ImportError
    try:
        try:
            compiled = compile(code, FILENAME, "exec")
        except SyntaxError as error:
            return report(error)
        try:
            exec(compiled, {"__name__": "__main__"})  # noqa: S102 (his own program, in his browser)
        except SystemExit:
            return None
        except Exception as error:  # noqa: BLE001 (every error of his is reported, not raised)
            return report(error)
        return None
    finally:
        sys.stdout.flush()
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
