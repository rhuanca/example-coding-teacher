"""Make the test-run database sim/sim.db: the users dad (parent) and kid (kid),
with dummy passwords, and level L1 marked known (the kid knows the basics).

    uv run python sim/setup.py           # refuses if sim/sim.db exists
    uv run python sim/setup.py --fresh   # deletes it first
"""

import contextlib
import sys
from pathlib import Path

from coding_teacher import db, service
from coding_teacher.passwords import hash_password

HERE = Path(__file__).resolve().parent
DB = HERE / "sim.db"
PASSWORDS = {"dad": "sim-dad-password", "kid": "sim-kid-password"}  # dummy, local only


def main() -> int:
    if DB.exists():
        if "--fresh" not in sys.argv:
            print(f"{DB} exists. Use --fresh to start again.", file=sys.stderr)
            return 1
        for path in HERE.glob("sim.db*"):
            path.unlink()
    with contextlib.closing(db.connect(str(DB))) as conn:
        db.init_db(conn)
        db.add_user(conn, "dad", "parent", hash_password(PASSWORDS["dad"]))
        db.add_user(conn, "kid", "kid", hash_password(PASSWORDS["kid"]))
        ladder = service.load_ladder()
        service.mark_skills(conn, ladder, [s.id for s in ladder.level("L1").skills], "known")
    (HERE / "day.txt").write_text("1\n")
    print(f"Ready: {DB} with users dad and kid; L1 marked known; day 1.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
