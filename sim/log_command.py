"""Claude Code hook: append every shell command Claude runs in this project to
sim/COMMANDS.md, with the time and Claude's description of it.

Wired in .claude/settings.local.json as a PreToolUse hook on Bash, so a command
is logged before it runs (also when it then fails). Never blocks anything.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

LOG = Path(__file__).resolve().parent / "COMMANDS.md"
HEADER = ("# Shell commands run by Claude\n\n"
          "Every command, logged before it ran by the hook in "
          "`.claude/settings.local.json`.\n")


def main() -> None:
    try:
        event = json.load(sys.stdin)
        tool_input = event.get("tool_input") or {}
        command = str(tool_input.get("command", "")).rstrip()
        description = str(tool_input.get("description", "")).strip()
        if not command:
            return
        if not LOG.exists():
            LOG.write_text(HEADER)
        stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        fence = "````" if "```" in command else "```"
        with LOG.open("a") as f:
            f.write(f"\n## {stamp} — {description or '(no description)'}\n\n"
                    f"{fence}bash\n{command}\n{fence}\n")
    except Exception:  # noqa: S110 (a log must never stop the work)
        pass


if __name__ == "__main__":
    main()
