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


class PrecisionTests(unittest.TestCase):
    """Offset seconds / microseconds must never be truncated."""

    def test_historical_offset_seconds_preserved(self):
        from foldline import describe
        # Shanghai LMT +08:05:43 pre-1901; Monrovia -00:44:30 pre-1972.
        # (Amsterdam pre-1937 +00:19:32 is not usable here: the tzdata
        # wheel that supplies zoneinfo on Windows rounds that era to
        # +00:00, while system tzdb keeps the seconds -- the assertion
        # must hold under both databases.)
        _, c = kind_of("1900-01-01 12:00", "Asia/Shanghai")
        self.assertEqual(describe(c[0])["offset"], "+08:05:43")
        self.assertEqual(describe(c[0])["offset_seconds"], 29143)
        _, c = kind_of("1970-01-01 12:00", "Africa/Monrovia")
        self.assertEqual(describe(c[0])["offset"], "-00:44:30")

    def test_microseconds_preserved(self):
        from foldline import describe
        _, c = kind_of("2026-06-15 12:00:00.123456", "America/New_York")
        d = describe(c[0])
        self.assertEqual(d["local"], "2026-06-15 12:00:00.123456")
        self.assertIn(".123456", d["utc"])
        self.assertAlmostEqual(d["epoch"] % 1, 0.123456, places=6)

    def test_cross_dateline_and_half_hour_zone(self):
        from foldline import verify_time
        r = verify_time("2026-01-15 12:00", "Pacific/Auckland",
                        to_zone="Pacific/Honolulu")
        self.assertEqual(r["status"], "ok")
        # Auckland is a day ahead of Honolulu.
        self.assertTrue(r["conversions"][0]["to"]["local"]
                        .startswith("2026-01-14"))
        r = verify_time("2026-06-15 12:00", "Asia/Tehran", to_zone="UTC")
        self.assertEqual(r["conversions"][0]["from"]["offset"], "+03:30")

    def test_tool_api_refuses_instead_of_guessing(self):
        from foldline import TOOL_SCHEMA, verify_time
        r = verify_time("2026-11-01 01:30", "America/New_York",
                        to_zone="UTC")
        self.assertEqual((r["status"], r["kind"]), ("refused", "fold"))
        self.assertEqual(len(r["candidates"]), 2)
        self.assertEqual(verify_time("nope", "UTC")["status"], "error")
        self.assertEqual(TOOL_SCHEMA["name"], "foldline_verify_time")

    def test_invalid_policies_rejected(self):
        zone = parse_zone("America/New_York")
        naive = parse_local("2026-06-15 12:00")
        with self.assertRaises(InputError):
            resolve(naive, zone, fold="guess")
        with self.assertRaises(InputError):
            resolve(naive, zone, gap="clamp")


class NextTransitionTests(unittest.TestCase):
    def _next(self, text, zone_name):
        from foldline import next_transition
        zone = parse_zone(zone_name)
        return next_transition(zone, resolve(parse_local(text), zone)[0])

    def test_us_spring_forward(self):
        r = self._next("2026-01-01 00:00", "America/New_York")
        self.assertEqual(r["at_utc"], "2026-03-08 07:00:00 UTC")
        self.assertEqual((r["offset_before"], r["offset_after"], r["kind"]),
                         ("-05:00", "-04:00", "gap"))

    def test_us_fall_back_after_spring(self):
        r = self._next("2026-03-09 00:00", "America/New_York")
        self.assertEqual(r["at_utc"], "2026-11-01 06:00:00 UTC")
        self.assertEqual(r["kind"], "fold")

    def test_no_transition_zone_returns_none(self):
        self.assertIsNone(self._next("2026-01-01 00:00", "Asia/Shanghai"))

    def test_lord_howe_half_hour(self):
        r = self._next("2026-06-01 00:00", "Australia/Lord_Howe")
        self.assertEqual((r["offset_before"], r["offset_after"]),
                         ("+10:30", "+11:00"))

    def test_apia_date_line_skip(self):
        r = self._next("2011-12-01 00:00", "Pacific/Apia")
        self.assertEqual(r["at_utc"], "2011-12-30 10:00:00 UTC")
        self.assertEqual((r["offset_before"], r["offset_after"]),
                         ("-10:00", "+14:00"))

    def test_naive_after_rejected_and_version(self):
        from foldline import __version__, next_transition
        with self.assertRaises(InputError):
            next_transition(parse_zone("UTC"), datetime(2026, 1, 1))
        self.assertEqual(__version__, "0.3.1")


class BatchApiTests(unittest.TestCase):
    def test_mixed_batch_order_summary_and_echo(self):
        from foldline import verify_batch
        items = [
            {"time_text": "2026-06-15 12:00",
             "zone_name": "America/New_York"},
            {"time_text": "2026-11-01 01:30",
             "zone_name": "America/New_York"},          # fold: refused
            {"time_text": "2026-03-08 02:30",
             "zone_name": "America/New_York",
             "gap": "shift"},                            # ok via policy
            {"time_text": "nope", "zone_name": "UTC"},   # error
        ]
        r = verify_batch(items, to_zone="Asia/Shanghai")
        self.assertEqual(r["status"], "partial")
        self.assertEqual(r["summary"],
                         {"total": 4, "ok": 2, "refused": 1, "error": 1})
        self.assertEqual([e["index"] for e in r["results"]], [0, 1, 2, 3])
        self.assertEqual([e["input"] for e in r["results"]], items)
        self.assertEqual(
            [e["result"]["status"] for e in r["results"]],
            ["ok", "refused", "ok", "error"])
        # Batch default target applied; refused item keeps candidates.
        conv = r["results"][0]["result"]["conversions"][0]
        self.assertEqual(conv["to"]["zone"], "Asia/Shanghai")
        self.assertEqual(len(r["results"][1]["result"]["candidates"]), 2)

    def test_all_ok_and_none_ok_statuses(self):
        from foldline import verify_batch
        ok = verify_batch([{"time_text": "2026-06-15 12:00",
                            "zone_name": "UTC"}])
        self.assertEqual((ok["status"], ok["summary"]["ok"]), ("ok", 1))
        bad = verify_batch([{"time_text": "2026-11-01 01:30",
                             "zone_name": "America/New_York"}])
        self.assertEqual(bad["status"], "failed")

    def test_per_item_overrides_beat_batch_defaults(self):
        from foldline import verify_batch
        r = verify_batch(
            [{"time_text": "2026-11-01 01:30",
              "zone_name": "America/New_York", "fold": "both",
              "to_zone": "UTC"},
             {"time_text": "2026-11-01 01:30",
              "zone_name": "America/New_York", "fold": None}],
            to_zone="Asia/Shanghai", fold="earlier")
        first, second = (e["result"] for e in r["results"])
        self.assertEqual(len(first["conversions"]), 2)      # both, not 1
        self.assertEqual(first["conversions"][0]["to"]["zone"], "UTC")
        # Explicit None falls back to the batch default (earlier).
        self.assertEqual(len(second["conversions"]), 1)
        self.assertEqual(second["conversions"][0]["from"]["offset"],
                         "-04:00")
        self.assertEqual(second["conversions"][0]["to"]["zone"],
                         "Asia/Shanghai")

    def test_bad_items_do_not_poison_the_batch(self):
        from foldline import verify_batch
        r = verify_batch([
            {"time_text": "2026-06-15 12:00", "zone_name": "UTC"},
            {"time_text": "2026-06-15 12:00", "zone_name": "UTC",
             "guess": True},                       # unknown key
            {"zone_name": "UTC"},                  # missing time_text
            "2026-06-15 12:00 UTC",                # not an object
            {"time_text": "2026-06-15 12:00", "zone_name": "UTC",
             "fold": ""},                          # empty != default
        ])
        self.assertEqual([e["result"]["status"] for e in r["results"]],
                         ["ok", "error", "error", "error", "error"])
        self.assertIn("guess", r["results"][1]["result"]["detail"])

    def test_malformed_batch_itself_raises(self):
        from foldline import MAX_BATCH_SIZE, verify_batch
        item = {"time_text": "2026-06-15 12:00", "zone_name": "UTC"}
        for bad in ([], "2026-06-15", {"items": [item]}, None, 42):
            with self.subTest(bad=bad):
                with self.assertRaises(InputError):
                    verify_batch(bad)
        with self.assertRaises(InputError):
            verify_batch([item] * (MAX_BATCH_SIZE + 1))
        for kwargs in ({"fold": "guess"}, {"gap": "clamp"},
                       {"to_zone": "Mars/Olympus"}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(InputError):
                    verify_batch([item], **kwargs)


class BatchCliTests(unittest.TestCase):
    def run_cli(self, *argv, stdin=""):
        return subprocess.run(
            [sys.executable, str(ROOT / "foldline.py"), *argv],
            input=stdin, capture_output=True, text=True, timeout=30)

    def test_batch_stdin_json_all_ok_exit_0(self):
        import json
        r = self.run_cli(
            "batch", "--to", "UTC", "--json",
            stdin=json.dumps([
                {"time_text": "2026-06-15 12:00",
                 "zone_name": "America/New_York"},
                {"time_text": "2026-06-15 12:00",
                 "zone_name": "Asia/Kathmandu"}]))
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual(payload["summary"],
                         {"total": 2, "ok": 2, "refused": 0, "error": 0})
        self.assertEqual(
            payload["results"][1]["result"]["conversions"][0]
            ["from"]["offset"], "+05:45")

    def test_batch_exit_codes_refused_3_error_2(self):
        import json
        refused = json.dumps([{"time_text": "2026-11-01 01:30",
                               "zone_name": "America/New_York"}])
        self.assertEqual(self.run_cli("batch", stdin=refused).returncode, 3)
        # An error anywhere outranks a refusal, but output still prints.
        mixed = json.dumps([
            {"time_text": "2026-11-01 01:30",
             "zone_name": "America/New_York"},
            {"time_text": "nope", "zone_name": "UTC"}])
        r = self.run_cli("batch", stdin=mixed)
        self.assertEqual(r.returncode, 2)
        self.assertIn("summary: 0/2 ok, 1 refused, 1 error", r.stdout)

    def test_batch_object_form_file_and_flag_override(self):
        import json
        import tempfile
        doc = {"items": [{"time_text": "2026-11-01 01:30",
                          "zone_name": "America/New_York"}],
               "to_zone": "Asia/Shanghai", "fold": "earlier"}
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False) as fh:
            json.dump(doc, fh)
            path = fh.name
        r = self.run_cli("batch", path, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        conv = json.loads(r.stdout)["results"][0]["result"]
        self.assertEqual(conv["conversions"][0]["to"]["zone"],
                         "Asia/Shanghai")
        # --fold later overrides the file's earlier.
        r = self.run_cli("batch", path, "--json", "--fold", "later")
        conv = json.loads(r.stdout)["results"][0]["result"]
        self.assertEqual(conv["conversions"][0]["from"]["offset"],
                         "-05:00")

    def test_batch_bad_input_exit_2(self):
        for stdin in ("not json", "42", '{"items": []}',
                      '{"items": [], "surprise": 1}', '{"to_zone": "UTC"}'):
            with self.subTest(stdin=stdin):
                r = self.run_cli("batch", stdin=stdin)
                self.assertEqual(r.returncode, 2, r.stdout)
        r = self.run_cli("batch", str(ROOT / "no-such-file.json"))
        self.assertEqual(r.returncode, 2)


class SchemaTests(unittest.TestCase):
    def test_export_structure(self):
        from foldline import MAX_BATCH_SIZE, __version__, export_schemas
        doc = export_schemas()
        self.assertEqual(doc["version"], __version__)
        self.assertIn("2020-12", doc["$schema"])
        self.assertEqual(sorted(doc["$defs"]),
                         ["batch_input", "batch_result", "describe",
                          "verify_input", "verify_result"])
        batch_in = doc["$defs"]["batch_input"]
        self.assertEqual(batch_in["properties"]["items"]["maxItems"],
                         MAX_BATCH_SIZE)
        self.assertEqual(
            doc["$defs"]["verify_input"]["required"],
            ["time_text", "zone_name"])

    def test_checked_in_schema_file_matches_export(self):
        import json
        from foldline import export_schemas
        path = ROOT / "schemas" / "foldline.schema.json"
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                         export_schemas())

    def test_schema_cli_stdout_and_output_file(self):
        import json
        import tempfile
        from foldline import export_schemas
        r = subprocess.run(
            [sys.executable, str(ROOT / "foldline.py"), "schema"],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), export_schemas())
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "s.json")
            r = subprocess.run(
                [sys.executable, str(ROOT / "foldline.py"), "schema",
                 "-o", out], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(Path(out).read_text()),
                             export_schemas())

    def test_export_is_a_fresh_copy(self):
        from foldline import export_schemas
        doc = export_schemas()
        doc["$defs"].clear()
        self.assertIn("verify_input", export_schemas()["$defs"])

    def test_result_shapes_match_schema_keys(self):
        from foldline import export_schemas, verify_batch, verify_time
        defs = export_schemas()["$defs"]
        ok = verify_time("2026-06-15 12:00", "UTC", to_zone="UTC")
        refused = verify_time("2026-11-01 01:30", "America/New_York")
        error = verify_time("nope", "UTC")
        for result, branch in zip(
                (ok, refused, error),
                defs["verify_result"]["oneOf"]):
            self.assertEqual(sorted(result),
                             sorted(branch["required"]))
        describe_keys = sorted(defs["describe"]["required"])
        self.assertEqual(sorted(ok["conversions"][0]["from"]),
                         describe_keys)
        batch = verify_batch([{"time_text": "2026-06-15 12:00",
                               "zone_name": "UTC"}])
        self.assertEqual(sorted(batch),
                         sorted(defs["batch_result"]["required"]))
        self.assertEqual(sorted(batch["results"][0]),
                         ["index", "input", "result"])


class BoundaryPerformanceTests(unittest.TestCase):
    def test_calendar_boundaries(self):
        self.assertEqual(parse_local("2000-02-29 00:00").day, 29)
        with self.assertRaises(InputError):   # 1900 was not a leap year
            parse_local("1900-02-29 00:00")
        self.assertEqual(parse_local("0001-01-01 00:00").year, 1)
        self.assertEqual(parse_local("9999-12-31 23:59:59").year, 9999)
        self.assertEqual(
            parse_local("2026-01-01 00:00:00.999999").microsecond, 999999)
        self.assertEqual(
            parse_local("2026-01-01 00:00:00.000001").microsecond, 1)

    def test_extreme_years_describe_without_overflow(self):
        from foldline import describe
        _, c = kind_of("0001-01-01 12:00", "UTC")
        self.assertLess(describe(c[0])["epoch"], 0)
        _, c = kind_of("9999-12-31 12:00", "UTC")
        self.assertEqual(describe(c[0])["epoch"], 253402257600)

    def test_zero_and_huge_durations(self):
        self.assertEqual(parse_duration("PT0S"), timedelta(0))
        self.assertEqual(parse_duration("P0D"), timedelta(0))
        # timedelta's exact ceiling is accepted; one day past it is not.
        self.assertEqual(parse_duration("P999999999D"),
                         timedelta(days=999999999))
        with self.assertRaises(InputError):
            parse_duration("P1000000000D")

    def test_next_transition_is_strictly_after(self):
        from foldline import next_transition
        zone = parse_zone("America/New_York")
        # 03:00 EDT is exactly the spring-forward instant (07:00 UTC):
        # the *next* transition is the fall-back, not this one.
        at = resolve(parse_local("2026-03-08 03:00"), zone)[0]
        self.assertEqual(next_transition(zone, at)["at_utc"],
                         "2026-11-01 06:00:00 UTC")
        before = resolve(parse_local("2026-03-08 01:59:59"), zone)[0]
        self.assertEqual(next_transition(zone, before)["at_utc"],
                         "2026-03-08 07:00:00 UTC")

    def test_full_batch_is_fast(self):
        # Performance guard, not a benchmark: a max-size batch measured
        # ~0.13s locally; 2s leaves CI plenty of headroom while still
        # catching an accidental quadratic/round-trip blow-up.
        import time
        from foldline import MAX_BATCH_SIZE, verify_batch
        zones = ["America/New_York", "Europe/Berlin", "Asia/Shanghai",
                 "Australia/Lord_Howe", "Pacific/Chatham"]
        items = [{"time_text": "2026-06-15 12:00",
                  "zone_name": zones[i % len(zones)]}
                 for i in range(MAX_BATCH_SIZE)]
        start = time.perf_counter()
        r = verify_batch(items, to_zone="UTC")
        elapsed = time.perf_counter() - start
        self.assertEqual(r["summary"]["ok"], MAX_BATCH_SIZE)
        self.assertLess(elapsed, 2.0,
                        f"1000-item batch took {elapsed:.2f}s")


class RangeBoundaryTests(unittest.TestCase):
    """Instants outside years 0001-9999 are structured errors.

    Regression: 0001-01-01 00:00 in Asia/Shanghai (still year 0000 in
    UTC) and 9999-12-31 23:59 in America/New_York (already year
    10000 in UTC) used to raise OverflowError out of verify_batch,
    discarding every other item's result.
    """

    def test_batch_isolates_out_of_range_items(self):
        from foldline import verify_batch
        for wall, zone in [("0001-01-01 00:00", "Asia/Shanghai"),
                           ("9999-12-31 23:59", "America/New_York")]:
            with self.subTest(wall=wall, zone=zone):
                batch = verify_batch([
                    {"time_text": wall, "zone_name": zone},
                    {"time_text": "2026-11-01 12:30", "zone_name": "UTC"},
                ])
                self.assertEqual(batch["status"], "partial")
                self.assertEqual([x["index"] for x in batch["results"]],
                                 [0, 1])
                self.assertEqual(
                    [x["result"]["status"] for x in batch["results"]],
                    ["error", "ok"])
                self.assertEqual(batch["summary"],
                                 {"total": 2, "ok": 1, "refused": 0,
                                  "error": 1})
                self.assertIn("representable date range",
                              batch["results"][0]["result"]["detail"])

    def test_out_of_range_in_middle_and_all_items(self):
        from foldline import verify_batch
        ok_item = {"time_text": "2026-06-15 12:00", "zone_name": "UTC"}
        bad_item = {"time_text": "0001-01-01 00:00",
                    "zone_name": "Asia/Shanghai"}
        batch = verify_batch([ok_item, bad_item, ok_item])
        self.assertEqual([x["result"]["status"]
                          for x in batch["results"]],
                         ["ok", "error", "ok"])
        batch = verify_batch([bad_item, dict(
            bad_item, time_text="9999-12-31 23:59",
            zone_name="America/New_York")])
        self.assertEqual(batch["status"], "failed")
        self.assertEqual(batch["summary"]["error"], 2)

    def test_refused_and_error_mix(self):
        from foldline import verify_batch
        batch = verify_batch([
            {"time_text": "2026-11-01 01:30",
             "zone_name": "America/New_York"},        # fold: refused
            {"time_text": "9999-12-31 23:59",
             "zone_name": "America/New_York"},        # out of range
            {"time_text": "2026-06-15 12:00", "zone_name": "UTC"},
        ])
        self.assertEqual(batch["status"], "partial")
        self.assertEqual(batch["summary"],
                         {"total": 3, "ok": 1, "refused": 1, "error": 1})
        self.assertEqual(len(batch["results"][0]["result"]
                             ["candidates"]), 2)

    def test_single_verify_out_of_range_is_schema_shaped_error(self):
        from foldline import verify_time
        for wall, zone in [("0001-01-01 00:00", "Asia/Shanghai"),
                           ("9999-12-31 23:59", "America/New_York")]:
            with self.subTest(wall=wall, zone=zone):
                result = verify_time(wall, zone)
                self.assertEqual(sorted(result), ["detail", "status"])
                self.assertEqual(result["status"], "error")

    def test_target_zone_conversion_out_of_range(self):
        # The source instant is representable; showing it in the
        # target zone is not. Both directions must error, not raise.
        from foldline import verify_time
        for wall, zone, target in [
                ("9999-12-31 23:59", "UTC", "Asia/Shanghai"),
                ("0001-01-01 00:00", "UTC", "America/New_York")]:
            with self.subTest(wall=wall, target=target):
                result = verify_time(wall, zone, to_zone=target)
                self.assertEqual(result["status"], "error")
                self.assertIn(target, result["detail"])

    def test_representable_extremes_still_ok(self):
        from foldline import verify_time
        cases = [("0001-01-01 00:00", "UTC", "0001-01-01 00:00:00"),
                 ("9999-12-31 23:59", "UTC", "9999-12-31 23:59:00"),
                 ("0001-01-01 12:00", "Asia/Shanghai",
                  "0001-01-01 03:54:17 UTC"),
                 ("9999-12-31 12:00", "America/New_York",
                  "9999-12-31 17:00:00 UTC")]
        for wall, zone, expected_utc in cases:
            with self.subTest(wall=wall, zone=zone):
                result = verify_time(wall, zone)
                self.assertEqual(result["status"], "ok", result)
                shown = result["conversions"][0]["from"]
                # Zero-padded year even for year 1, on every platform.
                self.assertTrue(shown["local"].startswith(wall[:4] + "-"))
                self.assertIn(expected_utc,
                              (shown["local"], shown["utc"]))

    def test_classify_and_describe_raise_input_error_not_overflow(self):
        from foldline import describe
        with self.assertRaises(InputError):
            kind_of("0001-01-01 00:00", "Asia/Shanghai")
        aware = datetime(9999, 12, 31, 23, 59,
                         tzinfo=parse_zone("America/New_York"))
        with self.assertRaises(InputError):
            describe(aware)

    def test_next_transition_near_range_end(self):
        from foldline import next_transition
        zone = parse_zone("America/New_York")
        start = resolve(parse_local("9999-06-01 00:00"), zone)[0]
        with self.assertRaises(InputError):
            next_transition(zone, start)

    def test_cli_batch_exit_codes_with_out_of_range_item(self):
        import json
        def run(items):
            return subprocess.run(
                [sys.executable, str(ROOT / "foldline.py"), "batch",
                 "--json"],
                input=json.dumps(items), capture_output=True,
                text=True, timeout=30)
        ok = {"time_text": "2026-06-15 12:00", "zone_name": "UTC"}
        bad = {"time_text": "0001-01-01 00:00",
               "zone_name": "Asia/Shanghai"}
        refused = {"time_text": "2026-11-01 01:30",
                   "zone_name": "America/New_York"}
        r = run([ok])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["status"], "ok")
        r = run([bad, ok])     # error present: exit 2, full JSON kept
        self.assertEqual(r.returncode, 2, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["summary"]["ok"], 1)
        r = run([refused, ok])  # refused only: exit 3
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(json.loads(r.stdout)["summary"]["refused"], 1)
        r = run([refused, bad])  # error outranks refused
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_cli_convert_out_of_range_exit_2(self):
        r = subprocess.run(
            [sys.executable, str(ROOT / "foldline.py"), "convert",
             "9999-12-31 23:59", "UTC", "--to", "Asia/Shanghai"],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 2)
        self.assertIn("representable date range", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_offset_formatting_fixture(self):
        # Deterministic formatting check, independent of how complete
        # the host tzdb is: seconds appear iff the offset has them.
        from foldline import _fmt_offset
        self.assertEqual(_fmt_offset(timedelta(seconds=1172)),
                         "+00:19:32")          # Amsterdam pre-1937
        self.assertEqual(_fmt_offset(timedelta(seconds=-2670)),
                         "-00:44:30")          # Monrovia pre-1972
        self.assertEqual(_fmt_offset(timedelta(hours=5, minutes=45)),
                         "+05:45")
        self.assertEqual(_fmt_offset(timedelta(0)), "+00:00")


if __name__ == "__main__":
    unittest.main()
