"""Foldline test suite. Run: python3 -m unittest discover -s tests -v

Every DST fact below is a real IANA tzdb transition, chosen to cover:
US/EU 1-hour jumps, a 30-minute jump (Lord Howe), southern-hemisphere
seasons (Sydney), a 24-hour date-line skip (Apia, 2011), non-hour
offsets (Kathmandu +05:45, Chatham +12:45/+13:45), and hostile input.
"""
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from foldline import (InputError, RefusedTime, classify, parse_duration,
                      parse_local, parse_zone, resolve)

ROOT = Path(__file__).resolve().parent.parent


def kind_of(text, zone):
    return classify(parse_local(text), parse_zone(zone))


class ClassifyTests(unittest.TestCase):
    def test_normal_time(self):
        kind, cands = kind_of("2026-06-15 12:00", "America/New_York")
        self.assertEqual(kind, "normal")
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0].utcoffset(), timedelta(hours=-4))

    def test_us_spring_gap(self):
        kind, cands = kind_of("2026-03-08 02:30", "America/New_York")
        self.assertEqual((kind, cands), ("gap", []))

    def test_us_fall_fold_offsets_and_order(self):
        kind, cands = kind_of("2026-11-01 01:30", "America/New_York")
        self.assertEqual(kind, "fold")
        self.assertEqual([c.utcoffset() for c in cands],
                         [timedelta(hours=-4), timedelta(hours=-5)])
        self.assertEqual(cands[1].timestamp() - cands[0].timestamp(), 3600)

    def test_gap_boundaries(self):
        # 01:59:59 exists, 02:00:00 does not, 03:00:00 exists again.
        self.assertEqual(kind_of("2026-03-08 01:59:59",
                                 "America/New_York")[0], "normal")
        self.assertEqual(kind_of("2026-03-08 02:00:00",
                                 "America/New_York")[0], "gap")
        self.assertEqual(kind_of("2026-03-08 03:00:00",
                                 "America/New_York")[0], "normal")

    def test_fold_boundaries(self):
        self.assertEqual(kind_of("2026-11-01 00:59:59",
                                 "America/New_York")[0], "normal")
        self.assertEqual(kind_of("2026-11-01 01:00:00",
                                 "America/New_York")[0], "fold")
        self.assertEqual(kind_of("2026-11-01 02:00:00",
                                 "America/New_York")[0], "normal")

    def test_eu_gap_and_fold(self):
        self.assertEqual(kind_of("2026-03-29 02:30", "Europe/Berlin")[0],
                         "gap")
        self.assertEqual(kind_of("2026-10-25 02:30", "Europe/Berlin")[0],
                         "fold")

    def test_lord_howe_half_hour_dst(self):
        # Australia/Lord_Howe shifts only 30 minutes.
        kind, cands = kind_of("2026-04-05 01:45", "Australia/Lord_Howe")
        self.assertEqual(kind, "fold")
        self.assertEqual(cands[1].timestamp() - cands[0].timestamp(), 1800)
        self.assertEqual(kind_of("2026-10-04 02:15",
                                 "Australia/Lord_Howe")[0], "gap")
        self.assertEqual(kind_of("2026-10-04 02:30",
                                 "Australia/Lord_Howe")[0], "normal")

    def test_southern_hemisphere(self):
        # Sydney DST ends in April, starts in October (reversed seasons).
        self.assertEqual(kind_of("2026-04-05 02:30", "Australia/Sydney")[0],
                         "fold")
        self.assertEqual(kind_of("2026-10-04 02:30", "Australia/Sydney")[0],
                         "gap")

    def test_apia_skipped_a_whole_day(self):
        # Samoa jumped the date line: 2011-12-30 never existed there.
        self.assertEqual(kind_of("2011-12-30 12:00", "Pacific/Apia")[0],
                         "gap")
        self.assertEqual(kind_of("2011-12-29 12:00", "Pacific/Apia")[0],
                         "normal")
        self.assertEqual(kind_of("2011-12-31 12:00", "Pacific/Apia")[0],
                         "normal")

    def test_no_dst_zones_are_always_normal(self):
        for zone in ("Asia/Shanghai", "Asia/Kathmandu", "UTC"):
            self.assertEqual(kind_of("2026-03-08 02:30", zone)[0], "normal")

    def test_quarter_hour_offsets(self):
        _, cands = kind_of("2026-06-15 12:00", "Asia/Kathmandu")
        self.assertEqual(cands[0].utcoffset(),
                         timedelta(hours=5, minutes=45))
        _, cands = kind_of("2026-01-15 12:00", "Pacific/Chatham")
        self.assertEqual(cands[0].utcoffset(),
                         timedelta(hours=13, minutes=45))


class ResolveTests(unittest.TestCase):
    def test_fold_refused_by_default(self):
        with self.assertRaises(RefusedTime) as ctx:
            resolve(parse_local("2026-11-01 01:30"),
                    parse_zone("America/New_York"))
        self.assertEqual(ctx.exception.kind, "fold")

    def test_gap_refused_by_default(self):
        with self.assertRaises(RefusedTime) as ctx:
            resolve(parse_local("2026-03-08 02:30"),
                    parse_zone("America/New_York"))
        self.assertEqual(ctx.exception.kind, "gap")

    def test_fold_earlier_later_both(self):
        zone = parse_zone("America/New_York")
        naive = parse_local("2026-11-01 01:30")
        earlier = resolve(naive, zone, fold="earlier")[0]
        later = resolve(naive, zone, fold="later")[0]
        both = resolve(naive, zone, fold="both")
        self.assertEqual([earlier, later], both)
        self.assertEqual(earlier.astimezone(timezone.utc).hour, 5)
        self.assertEqual(later.astimezone(timezone.utc).hour, 6)

    def test_gap_shift_preserves_minutes_into_gap(self):
        zone = parse_zone("America/New_York")
        shifted = resolve(parse_local("2026-03-08 02:30"), zone,
                          gap="shift")[0]
        self.assertEqual(shifted.strftime("%H:%M"), "03:30")
        self.assertEqual(shifted.utcoffset(), timedelta(hours=-4))

    def test_gap_shift_half_hour_zone(self):
        zone = parse_zone("Australia/Lord_Howe")
        shifted = resolve(parse_local("2026-10-04 02:15"), zone,
                          gap="shift")[0]
        self.assertEqual(shifted.strftime("%H:%M"), "02:45")


class ParseTests(unittest.TestCase):
    def test_valid_locals(self):
        self.assertEqual(parse_local("2024-02-29 23:59:59").day, 29)
        self.assertEqual(parse_local("2026-01-01T00:00").hour, 0)
        self.assertEqual(parse_local("2026-01-01 00:00:00.5").microsecond,
                         500000)

    def test_hostile_locals_rejected(self):
        bad = ["", "  ", "tomorrow", "2026-02-30 10:00",  # impossible date
               "2026-13-01 10:00", "2026-01-01 24:00",
               "2026-01-01 23:59:60",          # leap second: refuse
               "2026-1-1 1:00",                # single digits
               "2026-01-01",                   # date only
               "2026-01-01 10:00+08:00",       # offset is not wall clock
               "2026-01-01 10:00Z", "01/01/2026 10:00",
               "2026-01-01 10:00; rm -rf /", "'; DROP TABLE--",
               "２０２６-01-01 10:00",          # full-width digits
               "2026-01-01 10:00\n2026-01-02 10:00"]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(InputError):
                    parse_local(text)

    def test_zones(self):
        self.assertEqual(str(parse_zone("UTC")), "UTC")
        for bad in ["", "Mars/Olympus", "+08:00", "-0500",
                    "America/New York", "../../etc/passwd"]:
            with self.subTest(zone=bad):
                with self.assertRaises(InputError):
                    parse_zone(bad)

    def test_durations(self):
        self.assertEqual(parse_duration("P1DT2H30M"),
                         timedelta(days=1, hours=2, minutes=30))
        self.assertEqual(parse_duration("P2W"), timedelta(weeks=2))
        self.assertEqual(parse_duration("-PT30S"), timedelta(seconds=-30))
        self.assertEqual(parse_duration("PT0.5S"),
                         timedelta(milliseconds=500))
        self.assertEqual(parse_duration("pt90m"), timedelta(minutes=90))

    def test_hostile_durations_rejected(self):
        for bad in ["", "P", "PT", "2H", "P1Y", "P1M",  # years/months vary
                    "PT1H2D", "P1DT2H3H", "PT-5M", "P999999999999D",
                    "PT1.5H", "P1D2H"]:
            with self.subTest(duration=bad):
                with self.assertRaises(InputError):
                    parse_duration(bad)


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        return subprocess.run(
            [sys.executable, str(ROOT / "foldline.py"), *argv],
            capture_output=True, text=True, timeout=30)

    def test_convert_normal(self):
        r = self.run_cli("convert", "2026-06-15 12:00", "America/New_York",
                         "--to", "Asia/Shanghai")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("2026-06-16 00:00:00 +08:00", r.stdout)

    def test_convert_fold_refused_exit_3(self):
        r = self.run_cli("convert", "2026-11-01 01:30", "America/New_York",
                         "--to", "UTC")
        self.assertEqual(r.returncode, 3)
        self.assertIn("occurs twice", r.stderr)

    def test_convert_fold_both(self):
        r = self.run_cli("convert", "2026-11-01 01:30", "America/New_York",
                         "--to", "UTC", "--fold", "both")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("05:30", r.stdout)
        self.assertIn("06:30", r.stdout)

    def test_bad_input_exit_2(self):
        r = self.run_cli("convert", "not a time", "America/New_York",
                         "--to", "UTC")
        self.assertEqual(r.returncode, 2)

    def test_add_absolute_vs_wall_across_spring_forward(self):
        # 00:30 EST + 2h elapsed = 03:30 EDT (the 02:00 hour vanishes);
        # +2h on the wall clock = 02:30, which does not exist.
        r = self.run_cli("add", "2026-03-08 00:30", "America/New_York",
                         "PT2H", "--mode", "absolute")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("03:30:00 -04:00", r.stdout)
        self.assertIn("disagree", r.stdout)
        r = self.run_cli("add", "2026-03-08 00:30", "America/New_York",
                         "PT2H", "--mode", "wall")
        self.assertEqual(r.returncode, 3)

    def test_add_wall_across_fall_back(self):
        # 00:30 EDT + 2h wall = 02:30 EST; +2h elapsed = 01:30 EST (fold).
        r = self.run_cli("add", "2026-11-01 00:30", "America/New_York",
                         "PT2H", "--mode", "wall")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("02:30:00 -05:00", r.stdout)
        self.assertIn("disagree", r.stdout)

    def test_json_output(self):
        import json
        r = self.run_cli("classify", "2026-11-01 01:30",
                         "America/New_York", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual(payload["kind"], "fold")
        self.assertEqual(len(payload["candidates"]), 2)


if __name__ == "__main__":
    unittest.main()
