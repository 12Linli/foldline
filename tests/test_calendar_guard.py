"""Smoke tests for examples/calendar_guard.py.

The invariant under test: a calendar write happens exactly once and
only for a unique verified instant. Gap, unanswered fold, cancel,
invalid choice, bad input and fold="both" (status "ok", two
conversions) must all leave the calendar untouched.
"""
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "calendar_guard", ROOT / "examples" / "calendar_guard.py")
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

NY = "America/New_York"
FOLD = "2026-11-01 01:30"
GAP = "2026-03-08 02:30"


class CalendarGuardTests(unittest.TestCase):
    def setUp(self):
        self.calendar = guard.Calendar()

    def test_normal_time_books_once(self):
        outcome = guard.book(self.calendar, "Dentist",
                             "2026-06-15 12:00", NY)
        self.assertEqual(outcome["status"], "booked")
        self.assertTrue(outcome["written"])
        self.assertEqual(len(self.calendar.events), 1)
        self.assertEqual(self.calendar.events[0]["utc"],
                         "2026-06-15 16:00:00 UTC")

    def test_gap_refused_zero_candidates_zero_writes(self):
        outcome = guard.book(self.calendar, "Flight", GAP, NY)
        self.assertEqual(outcome["status"], "needs_new_time")
        self.assertFalse(outcome["written"])
        self.assertEqual(outcome["candidates"], [])
        self.assertEqual(self.calendar.events, [])

    def test_fold_waits_for_choice_with_both_candidates(self):
        outcome = guard.book(self.calendar, "Call", FOLD, NY)
        self.assertEqual(outcome["status"], "needs_choice")
        self.assertFalse(outcome["written"])
        self.assertEqual(self.calendar.events, [])
        self.assertEqual([c["utc"] for c in outcome["candidates"]],
                         ["2026-11-01 05:30:00 UTC",
                          "2026-11-01 06:30:00 UTC"])
        self.assertEqual([c["shanghai"] for c in outcome["candidates"]],
                         ["2026-11-01 13:30:00 Asia/Shanghai",
                          "2026-11-01 14:30:00 Asia/Shanghai"])

    def test_later_choice_reverifies_and_books_once(self):
        guard.book(self.calendar, "Call", FOLD, NY)  # unanswered: no write
        outcome = guard.book(self.calendar, "Call", FOLD, NY,
                             choice="later")
        self.assertEqual(outcome["status"], "booked")
        self.assertEqual(len(self.calendar.events), 1)
        self.assertEqual(self.calendar.events[0]["utc"],
                         "2026-11-01 06:30:00 UTC")
        self.assertEqual(self.calendar.events[0]["offset"], "-05:00")

    def test_earlier_choice_books_the_other_instant(self):
        outcome = guard.book(self.calendar, "Call", FOLD, NY,
                             choice="earlier")
        self.assertEqual(outcome["status"], "booked")
        self.assertEqual(self.calendar.events[0]["utc"],
                         "2026-11-01 05:30:00 UTC")

    def test_cancel_invalid_choice_and_bad_input_write_nothing(self):
        for kwargs in ({"choice": "cancel"}, {"choice": "whenever"},
                       {"choice": ""}):
            with self.subTest(kwargs=kwargs):
                outcome = guard.book(self.calendar, "Call", FOLD, NY,
                                     **kwargs)
                self.assertFalse(outcome["written"])
        outcome = guard.book(self.calendar, "Call", "not a time", NY)
        self.assertEqual(outcome["status"], "error")
        self.assertFalse(outcome["written"])
        outcome = guard.book(self.calendar, "Call", FOLD, "Mars/Olympus")
        self.assertEqual(outcome["status"], "error")
        self.assertEqual(self.calendar.events, [])

    def test_fold_both_is_ok_but_not_bookable(self):
        # verify_time(fold="both") returns status "ok" with two
        # conversions; booking must still wait for a unique choice.
        checked = guard.check(FOLD, NY, fold="both")
        self.assertEqual(checked["status"], "ok")
        self.assertEqual(len(checked["conversions"]), 2)
        outcome = guard.book(self.calendar, "Call", FOLD, NY,
                             fold="both")
        self.assertEqual(outcome["status"], "needs_choice")
        self.assertFalse(outcome["written"])
        self.assertEqual(self.calendar.events, [])

    def test_gap_shift_only_on_explicit_choice(self):
        outcome = guard.book(self.calendar, "Flight", GAP, NY,
                             choice="shift")
        self.assertEqual(outcome["status"], "booked")
        self.assertEqual(self.calendar.events[0]["local"],
                         "2026-03-08 03:30:00")

    def test_example_runs_standalone(self):
        r = subprocess.run(
            [sys.executable, str(ROOT / "examples" / "calendar_guard.py")],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("needs_new_time (writes: 0)", r.stdout)
        self.assertIn("needs_choice (writes: 0)", r.stdout)
        self.assertIn("calendar holds 2 event(s)", r.stdout)


if __name__ == "__main__":
    unittest.main()
