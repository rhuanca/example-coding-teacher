"""An exercise belongs to the family's local day, not the UTC day."""

import asyncio
import os
import time
import unittest

from coding_teacher import service
from tests.support import FakeGenerator, make_suggest, memory_db

# At any moment at least one of these has a different date than UTC.
FAR_ZONES = ["Etc/GMT+12", "Etc/GMT-14"]  # UTC-12 and UTC+14 (POSIX signs are reversed)


class LocalDateTest(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        old = os.environ.get("TZ")
        self.addCleanup(self.restore_tz, old)

    @staticmethod
    def restore_tz(old):
        if old is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old
        time.tzset()

    def in_zone(self, zone):
        os.environ["TZ"] = zone
        time.tzset()
        return self.conn.execute("SELECT date('now', 'localtime')").fetchone()[0]

    def test_a_new_exercise_is_on_todays_list_in_any_time_zone(self):
        for zone in FAR_ZONES:
            with self.subTest(zone=zone):
                today = self.in_zone(zone)
                ex = service.create_exercise(self.conn, f"T {zone}", "B")
                self.assertEqual(service.get_exercise(self.conn, ex).assigned_on, today)
                self.assertIn(ex, [e.id for e in service.kid_today(self.conn)])

    def test_an_added_suggestion_is_on_todays_list_in_any_time_zone(self):
        for zone in FAR_ZONES:
            with self.subTest(zone=zone):
                today = self.in_zone(zone)
                draft = asyncio.run(make_suggest(self.conn, FakeGenerator())(""))[0]
                ex = service.add_draft(self.conn, draft.id)
                self.assertEqual(service.get_exercise(self.conn, ex).assigned_on, today)
                self.assertIn(ex, [e.id for e in service.kid_today(self.conn)])


if __name__ == "__main__":
    unittest.main()
