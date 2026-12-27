#!/usr/bin/env python3
"""Foldline: a timezone converter that refuses to guess.

Most datetime libraries silently "resolve" two kinds of local times:

* GAP times, which never occur because clocks jump forward
  (e.g. 2026-03-08 02:30 in America/New_York), and
* FOLD times, which occur twice because clocks fall back
  (e.g. 2026-11-01 01:30 in America/New_York).

Python's zoneinfo happily attaches an offset to both without telling you.
Foldline detects them by round-tripping through UTC, reports exactly what
kind of local time you gave it, and only converts when the answer is
unambiguous -- or when you explicitly pick a side of the fold.

Commands:
    foldline convert "2026-11-01 01:30" America/New_York --to Asia/Shanghai
    foldline convert "2026-03-08 02:30" America/New_York --to UTC --gap shift
    foldline add "2026-03-08 00:30" America/New_York PT2H --mode absolute
    foldline classify "2026-10-04 02:15" Australia/Lord_Howe
    foldline batch examples/batch.json --json   # verify many times at once
    foldline schema                             # print the JSON Schemas

Exit codes: 0 ok, 2 bad input, 3 ambiguous/nonexistent local time refused.
Standard library only. Python 3.9+.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = timezone.utc

__version__ = "0.3.1"
__all__ = ["__version__", "InputError", "RefusedTime", "parse_local",
           "parse_zone", "parse_duration", "classify", "describe",
           "resolve", "verify_time", "verify_batch", "MAX_BATCH_SIZE",
           "next_transition", "TOOL_SCHEMA", "BATCH_TOOL_SCHEMA",
           "export_schemas", "main"]


class InputError(ValueError):
    """Malformed or out-of-range user input. Always fatal, never guessed."""


class RefusedTime(ValueError):
    """A gap/fold local time the caller did not tell us how to resolve."""

    def __init__(self, kind, detail):
        super().__init__(detail)
        self.kind = kind  # "gap" or "fold"
        self.detail = detail


# ---------------------------------------------------------------- parsing

_LOCAL_RE = re.compile(
    r"^([0-9]{4})-([0-9]{2})-([0-9]{2})[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]{1,6}))?)?$"
)
_DURATION_RE = re.compile(
    r"^(?P<sign>[+-])?P(?:(?P<weeks>[0-9]+)W|"
    r"(?:(?P<days>[0-9]+)D)?"
    r"(?:T(?:(?P<hours>[0-9]+)H)?(?:(?P<minutes>[0-9]+)M)?"
    r"(?:(?P<seconds>[0-9]+(?:\.[0-9]+)?)S)?)?)$"
)


def parse_local(text):
    """Parse 'YYYY-MM-DD HH:MM[:SS[.ffffff]]' into a naive datetime.

    Rejects offsets, 'Z', single-digit fields, impossible dates and
    anything else that is not exactly a wall-clock reading.
    """
    if not isinstance(text, str) or not text.strip():
        raise InputError("empty local time")
    m = _LOCAL_RE.match(text.strip())
    if not m:
        raise InputError(
            f"not a wall-clock time 'YYYY-MM-DD HH:MM[:SS]': {text!r}")
    year, mon, day, hh, mm, ss, frac = m.groups()
    try:
        return datetime(int(year), int(mon), int(day), int(hh), int(mm),
                        int(ss or 0), int((frac or "0").ljust(6, "0")))
    except ValueError as exc:  # Feb 30, hour 24, leap second, ...
        raise InputError(f"impossible calendar time {text!r}: {exc}") from exc


def parse_zone(name):
    if not isinstance(name, str) or not name.strip():
        raise InputError("empty timezone name")
    name = name.strip()
    if name.upper() in ("UTC", "GMT", "Z"):
        return UTC
    # Reject fixed-offset spellings: a zone must carry its DST rules.
    if re.fullmatch(r"[+-][0-9]{2}:?[0-9]{2}", name):
        raise InputError(
            f"{name!r} is a fixed offset, not a timezone; "
            "pass an IANA name like 'America/New_York'")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise InputError(f"unknown timezone {name!r}") from exc


def parse_duration(text):
    """Parse an ISO-8601 duration (P1DT2H, PT90M, P2W, -PT30S) strictly."""
    if not isinstance(text, str) or not text.strip():
        raise InputError("empty duration")
    m = _DURATION_RE.match(text.strip().upper())
    if not m or not any(m.group(g) for g in
                        ("weeks", "days", "hours", "minutes", "seconds")):
        raise InputError(f"not an ISO-8601 duration like 'P1DT2H30M': {text!r}")
    g = m.groupdict()
    try:
        delta = timedelta(
            weeks=int(g["weeks"] or 0), days=int(g["days"] or 0),
            hours=int(g["hours"] or 0), minutes=int(g["minutes"] or 0),
            seconds=float(g["seconds"] or 0))
    except OverflowError as exc:
        raise InputError(f"duration out of range: {text!r}") from exc
    return -delta if g["sign"] == "-" else delta


# ------------------------------------------------------- gap/fold detection

def _range_error(what):
    """InputError for a wall clock whose instant cannot be represented.

    datetime covers years 0001-9999, so a local time near either end
    can convert to a UTC (or target-zone) reading outside that range
    (e.g. 0001-01-01 00:00 in Asia/Shanghai is still year 0000 in UTC).
    That is bad input for this library, not a crash: callers get the
    same structured error as any other unusable input.
    """
    return InputError(
        f"{what} converts outside the representable date range "
        "(0001-01-01 to 9999-12-31); no exact instant can be reported")


def _round_trips(aware):
    """True if aware -> UTC -> same zone reproduces the same wall time."""
    try:
        back = aware.astimezone(UTC).astimezone(aware.tzinfo)
    except OverflowError as exc:
        raise _range_error(
            f"{aware.replace(tzinfo=None)} in {aware.tzinfo}") from exc
    return (back.replace(tzinfo=None) == aware.replace(tzinfo=None)
            and back.utcoffset() == aware.utcoffset())


def classify(naive, zone):
    """Classify a wall-clock reading in a zone.

    Returns (kind, candidates) where kind is 'normal', 'fold' or 'gap'
    and candidates are the aware datetimes (fold=0 first) that truly
    round-trip. A gap time has zero candidates; a fold time has two
    with different offsets; a normal time has exactly one instant
    (both fold values describe it, so only fold=0 is returned).
    """
    if not isinstance(naive, datetime) or naive.tzinfo is not None:
        raise InputError("classify() needs a naive datetime wall clock")
    if zone is None or not hasattr(zone, "utcoffset"):
        raise InputError("classify() needs a tzinfo zone")
    first = naive.replace(tzinfo=zone, fold=0)
    second = naive.replace(tzinfo=zone, fold=1)
    ok_first, ok_second = _round_trips(first), _round_trips(second)
    if ok_first and ok_second:
        if first.utcoffset() != second.utcoffset():
            return "fold", [first, second]
        return "normal", [first]
    if ok_first:
        return "normal", [first]
    if ok_second:
        return "normal", [second]
    return "gap", []


def _fmt_offset(delta):
    """Format a UTC offset exactly, including historical seconds.

    Pre-standardisation offsets are not whole minutes (e.g.
    Europe/Amsterdam was +00:19:32 before 1937, Africa/Monrovia
    -00:44:30 before 1972); truncating to HH:MM would misstate the
    instant, so a :SS field is emitted whenever seconds are non-zero.
    """
    total = int(delta.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    base = f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"
    return base + (f":{total % 60:02d}" if total % 60 else "")


def _fmt_wall(aware):
    """Wall-clock reading, preserving microseconds when present."""
    # Manual fields: strftime %Y does not zero-pad years < 1000 on
    # every platform, which would break the YYYY-MM-DD contract.
    text = (f"{aware.year:04d}-{aware.month:02d}-{aware.day:02d} "
            f"{aware.hour:02d}:{aware.minute:02d}:{aware.second:02d}")
    if aware.microsecond:
        text += f".{aware.microsecond:06d}"
    return text


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _epoch_seconds(aware):
    """Exact epoch seconds by arithmetic, never via timestamp().

    timestamp() delegates to the platform C library and raises
    OverflowError/OSError for years near 0001/9999 on some systems
    (notably Windows); timedelta arithmetic is exact everywhere.
    Returns int when whole, float only when microseconds exist.
    """
    delta = aware - _EPOCH
    micros = ((delta.days * 86400 + delta.seconds) * 1_000_000
              + delta.microseconds)
    return micros // 1_000_000 if micros % 1_000_000 == 0 \
        else micros / 1_000_000


def describe(aware):
    if not isinstance(aware, datetime) or aware.tzinfo is None:
        raise InputError("describe() needs an aware datetime")
    try:
        utc_reading = aware.astimezone(UTC)
    except OverflowError as exc:
        raise _range_error(
            f"{aware.replace(tzinfo=None)} in {aware.tzinfo}") from exc
    return {
        "local": _fmt_wall(aware),
        "zone": str(aware.tzinfo),
        "offset": _fmt_offset(aware.utcoffset()),
        "offset_seconds": int(aware.utcoffset().total_seconds()),
        "abbrev": aware.tzname(),
        "utc": _fmt_wall(utc_reading) + " UTC",
        "epoch": _epoch_seconds(aware),
        "iso": aware.isoformat(),
    }


def resolve(naive, zone, fold="error", gap="error"):
    """Turn a wall-clock reading into one aware datetime, or refuse.

    fold: 'error' (default), 'earlier', 'later', 'both'
    gap:  'error' (default), 'shift' (move forward past the gap by the
          exact gap length, preserving minutes-into-the-gap)
    Returns a list of aware datetimes (two only when fold='both').
    """
    if fold not in ("error", "earlier", "later", "both"):
        raise InputError(f"unknown fold policy {fold!r}")
    if gap not in ("error", "shift"):
        raise InputError(f"unknown gap policy {gap!r}")
    kind, candidates = classify(naive, zone)
    if kind == "normal":
        return candidates
    if kind == "fold":
        if fold == "earlier":
            return [candidates[0]]
        if fold == "later":
            return [candidates[1]]
        if fold == "both":
            return candidates
        a, b = (describe(c) for c in candidates)
        raise RefusedTime("fold",
                          f"{naive} occurs twice in {zone}: "
                          f"earlier is {a['offset']} ({a['utc']}), "
                          f"later is {b['offset']} ({b['utc']}). "
                          "Re-run with --fold earlier|later|both.")
    # gap: neither fold round-trips. Gap length = offset jump across it.
    # In a gap, fold=0 carries the pre-transition offset, fold=1 the
    # post-transition one (PEP 495), so after - before is the gap size.
    before = naive.replace(tzinfo=zone, fold=0).utcoffset()
    after = naive.replace(tzinfo=zone, fold=1).utcoffset()
    gap_len = after - before
    if gap == "shift" and gap_len > timedelta(0):
        try:
            shifted = naive + gap_len
        except OverflowError as exc:
            raise _range_error(f"{naive} in {zone} shifted past the gap") \
                from exc
        kind2, cand2 = classify(shifted, zone)
        if kind2 == "normal":
            return cand2
    raise RefusedTime("gap",
                      f"{naive} never occurs in {zone}: clocks jump "
                      f"{_fmt_offset(before)} -> {_fmt_offset(after)} "
                      f"({gap_len} gap). Re-run with --gap shift to move "
                      "forward past the gap.")



def next_transition(zone, after):
    """Find the next UTC-offset transition in `zone` strictly after
    the aware datetime `after`, or None if none occurs within two
    years (e.g. Asia/Shanghai has had no DST since 1991).

    Returns a dict with the transition instant (UTC and local readings
    on both sides) and the offsets before/after. Detection scans the
    offset in 6-hour steps, then bisects to one-second precision, so
    it needs no transition tables and works for any IANA zone.
    """
    if not isinstance(after, datetime) or after.tzinfo is None:
        raise InputError("next_transition() needs an aware datetime")
    if zone is None or not hasattr(zone, "utcoffset"):
        raise InputError("next_transition() needs a tzinfo zone")
    try:
        start = after.astimezone(UTC)
    except OverflowError as exc:
        raise _range_error(f"{after} in {after.tzinfo}") from exc
    base_offset = start.astimezone(zone).utcoffset()
    step = timedelta(hours=6)
    try:
        horizon = start + timedelta(days=731)
    except OverflowError as exc:
        raise InputError(
            "next_transition() cannot scan two years past "
            f"{_fmt_wall(start)} UTC: that leaves the representable "
            "date range (0001-01-01 to 9999-12-31)") from exc
    lo, hi = start, start + step
    while hi <= horizon:
        if hi.astimezone(zone).utcoffset() != base_offset:
            # Bisect (lo, hi] for the first second with the new offset.
            while (hi - lo) > timedelta(seconds=1):
                mid = lo + (hi - lo) / 2
                if mid.astimezone(zone).utcoffset() == base_offset:
                    lo = mid
                else:
                    hi = mid
            hi = hi.replace(microsecond=0)  # transitions fall on whole seconds
            before_local = (hi - timedelta(seconds=1)).astimezone(zone)
            after_local = hi.astimezone(zone)
            return {
                "zone": str(zone),
                "at_utc": _fmt_wall(hi) + " UTC",
                "epoch": _epoch_seconds(hi),
                "offset_before": _fmt_offset(before_local.utcoffset()),
                "offset_after": _fmt_offset(after_local.utcoffset()),
                "local_before": describe(before_local),
                "local_after": describe(after_local),
                "kind": ("gap" if after_local.utcoffset()
                         > before_local.utcoffset() else "fold"),
            }
        lo, hi = hi, hi + step
    return None

# ------------------------------------------------- deterministic tool API

def verify_time(time_text, zone_name, to_zone=None, fold="error",
                gap="error"):
    """Structured, deterministic verification for agent/tool callers.

    Never guesses: gap/fold inputs return status="refused" with the
    candidates instead of raising, so a calling agent can ask the user
    which side they meant. Bad input returns status="error".
    """
    try:
        naive, zone = parse_local(time_text), parse_zone(zone_name)
        kind, candidates = classify(naive, zone)
        resolved = resolve(naive, zone, fold=fold, gap=gap)
    except RefusedTime as exc:
        return {"status": "refused", "kind": exc.kind,
                "detail": exc.detail,
                "candidates": [describe(c) for c in candidates]}
    except InputError as exc:
        return {"status": "error", "detail": str(exc)}
    rows = []
    for aware in resolved:
        try:
            row = {"from": describe(aware)}
            if to_zone:
                target = parse_zone(to_zone)
                try:
                    converted = aware.astimezone(target)
                except OverflowError as exc:
                    raise _range_error(
                        f"{time_text} in {zone_name} shown in "
                        f"{to_zone}") from exc
                row["to"] = describe(converted)
        except InputError as exc:
            return {"status": "error", "detail": str(exc)}
        rows.append(row)
    return {"status": "ok", "kind": kind, "conversions": rows}


TOOL_SCHEMA = {
    "name": "foldline_verify_time",
    "description": ("Verify and convert a wall-clock time between IANA "
                    "timezones. Refuses gap (nonexistent) and fold "
                    "(ambiguous) local times unless a policy is given; "
                    "never guesses."),
    "input_schema": {
        "type": "object",
        "properties": {
            "time_text": {"type": "string",
                          "description": "YYYY-MM-DD HH:MM[:SS[.ffffff]]"},
            "zone_name": {"type": "string",
                          "description": "IANA zone, e.g. America/New_York"},
            "to_zone": {"type": "string",
                        "description": "optional target IANA zone"},
            "fold": {"enum": ["error", "earlier", "later", "both"],
                     "default": "error"},
            "gap": {"enum": ["error", "shift"], "default": "error"},
        },
        "required": ["time_text", "zone_name"],
        "additionalProperties": False,
    },
}

# ------------------------------------------------------------ batch verify

#: Hard cap on one batch, so a hostile or accidental mega-batch fails
#: loudly instead of tying up the caller. 1000 items verify in ~0.1s.
MAX_BATCH_SIZE = 1000

_BATCH_ITEM_KEYS = frozenset(
    ("time_text", "zone_name", "to_zone", "fold", "gap"))


def verify_batch(items, to_zone=None, fold="error", gap="error"):
    """Verify many wall-clock times in one structured call.

    `items` is a list/tuple of dicts shaped like verify_time() calls:
    {"time_text": ..., "zone_name": ..., "to_zone": ..., "fold": ...,
    "gap": ...}. The to_zone/fold/gap arguments are batch-wide defaults;
    a per-item value overrides them (an explicit None means "use the
    default"). Order is preserved and one bad item never poisons the
    rest: each entry is {"index", "input", "result"} where result is
    exactly what verify_time() returns for that item.

    Returns {"status", "summary", "results"}: status is "ok" when every
    item verified, "partial" when some did, "failed" when none did;
    summary counts total/ok/refused/error.

    Raises InputError only for a malformed batch itself (not a list,
    empty, over MAX_BATCH_SIZE, or invalid batch-wide defaults).
    """
    if fold not in ("error", "earlier", "later", "both"):
        raise InputError(f"unknown fold policy {fold!r}")
    if gap not in ("error", "shift"):
        raise InputError(f"unknown gap policy {gap!r}")
    if to_zone is not None:
        parse_zone(to_zone)  # validate the default once, up front
    if isinstance(items, (str, bytes, dict)) or \
            not isinstance(items, (list, tuple)):
        raise InputError("batch items must be a list of objects")
    if not items:
        raise InputError("batch is empty: give at least one item")
    if len(items) > MAX_BATCH_SIZE:
        raise InputError(
            f"batch has {len(items)} items; the limit is "
            f"{MAX_BATCH_SIZE} per batch")

    results = []
    counts = {"ok": 0, "refused": 0, "error": 0}
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            result = {"status": "error",
                      "detail": "batch item must be an object with "
                                "time_text and zone_name"}
            echo = item if isinstance(
                item, (str, int, float, bool)) or item is None \
                else repr(item)
        else:
            echo = dict(item)
            unknown = sorted(set(item) - _BATCH_ITEM_KEYS)
            if unknown:
                result = {"status": "error",
                          "detail": "unknown batch item key(s): "
                                    + ", ".join(unknown)}
            elif "time_text" not in item or "zone_name" not in item:
                result = {"status": "error",
                          "detail": "batch item needs time_text and "
                                    "zone_name"}
            else:
                def pick(key, default):
                    value = item.get(key)
                    return default if value is None else value
                result = verify_time(
                    item["time_text"], item["zone_name"],
                    to_zone=pick("to_zone", to_zone),
                    fold=pick("fold", fold),
                    gap=pick("gap", gap))
        counts[result["status"]] += 1
        results.append({"index": index, "input": echo, "result": result})

    if counts["ok"] == len(items):
        status = "ok"
    elif counts["ok"]:
        status = "partial"
    else:
        status = "failed"
    return {"status": status,
            "summary": {"total": len(items), **counts},
            "results": results}


BATCH_TOOL_SCHEMA = {
    "name": "foldline_verify_batch",
    "description": ("Verify and convert many wall-clock times between "
                    "IANA timezones in one call. Each item is judged "
                    "independently: gap/fold items come back refused "
                    "with candidates, bad items come back as errors, "
                    "and neither stops the rest of the batch."),
    "input_schema": {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_BATCH_SIZE,
                "items": TOOL_SCHEMA["input_schema"],
            },
            "to_zone": {"type": "string",
                        "description": "default target IANA zone"},
            "fold": {"enum": ["error", "earlier", "later", "both"],
                     "default": "error"},
            "gap": {"enum": ["error", "shift"], "default": "error"},
        },
        "required": ["items"],
        "additionalProperties": False,
    },
}

# ---------------------------------------------------------- JSON Schemas

_DESCRIBE_SCHEMA = {
    "type": "object",
    "description": "One resolved instant, described exactly.",
    "properties": {
        "local": {"type": "string",
                  "description": "YYYY-MM-DD HH:MM:SS[.ffffff]"},
        "zone": {"type": "string"},
        "offset": {"type": "string",
                   "description": "+HH:MM, or +HH:MM:SS when the "
                                  "historical offset has seconds"},
        "offset_seconds": {"type": "integer"},
        "abbrev": {"type": ["string", "null"]},
        "utc": {"type": "string"},
        "epoch": {"type": "number"},
        "iso": {"type": "string"},
    },
    "required": ["local", "zone", "offset", "offset_seconds", "abbrev",
                 "utc", "epoch", "iso"],
    "additionalProperties": False,
}

_VERIFY_RESULT_SCHEMA = {
    "description": "verify_time() result: exactly one of ok / refused "
                   "/ error. Refused is not a failure to parse -- it "
                   "means the wall clock is ambiguous or nonexistent "
                   "and no policy was given.",
    "oneOf": [
        {"type": "object",
         "properties": {
             "status": {"const": "ok"},
             "kind": {"enum": ["normal", "fold", "gap"]},
             "conversions": {
                 "type": "array", "minItems": 1,
                 "items": {
                     "type": "object",
                     "properties": {
                         "from": {"$ref": "#/$defs/describe"},
                         "to": {"$ref": "#/$defs/describe"}},
                     "required": ["from"],
                     "additionalProperties": False}}},
         "required": ["status", "kind", "conversions"],
         "additionalProperties": False},
        {"type": "object",
         "properties": {
             "status": {"const": "refused"},
             "kind": {"enum": ["fold", "gap"]},
             "detail": {"type": "string"},
             "candidates": {"type": "array",
                            "items": {"$ref": "#/$defs/describe"}}},
         "required": ["status", "kind", "detail", "candidates"],
         "additionalProperties": False},
        {"type": "object",
         "properties": {
             "status": {"const": "error"},
             "detail": {"type": "string"}},
         "required": ["status", "detail"],
         "additionalProperties": False},
    ],
}

_BATCH_RESULT_SCHEMA = {
    "type": "object",
    "description": "verify_batch() result. status is ok (all items "
                   "verified), partial (some), or failed (none).",
    "properties": {
        "status": {"enum": ["ok", "partial", "failed"]},
        "summary": {
            "type": "object",
            "properties": {
                "total": {"type": "integer", "minimum": 1},
                "ok": {"type": "integer", "minimum": 0},
                "refused": {"type": "integer", "minimum": 0},
                "error": {"type": "integer", "minimum": 0}},
            "required": ["total", "ok", "refused", "error"],
            "additionalProperties": False},
        "results": {
            "type": "array", "minItems": 1,
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer", "minimum": 0},
                    "input": {"description": "the item as given"},
                    "result": {"$ref": "#/$defs/verify_result"}},
                "required": ["index", "input", "result"],
                "additionalProperties": False}},
    },
    "required": ["status", "summary", "results"],
    "additionalProperties": False,
}


def export_schemas():
    """All Foldline JSON Schemas as one JSON-Schema (draft 2020-12)
    document, with $defs for the verify/batch inputs and results.

    This is the source of truth for schemas/foldline.schema.json in
    the repository (regenerate with `foldline schema -o <path>`); a
    test keeps the checked-in file identical to this output. A fresh
    deep copy is returned, so callers may mutate it freely.
    """
    doc = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://github.com/12Linli/foldline/schemas/"
               "foldline.schema.json",
        "title": "Foldline verify / batch-verify schemas",
        "version": __version__,
        "$defs": {
            "describe": _DESCRIBE_SCHEMA,
            "verify_input": TOOL_SCHEMA["input_schema"],
            "verify_result": _VERIFY_RESULT_SCHEMA,
            "batch_input": BATCH_TOOL_SCHEMA["input_schema"],
            "batch_result": _BATCH_RESULT_SCHEMA,
        },
    }
    return json.loads(json.dumps(doc))


# ---------------------------------------------------------------- commands

def cmd_classify(args):
    naive, zone = parse_local(args.time), parse_zone(args.zone)
    kind, candidates = classify(naive, zone)
    result = {"input": args.time, "zone": args.zone, "kind": kind,
              "candidates": [describe(c) for c in candidates]}
    _emit(result, args.json,
          f"{args.time} in {args.zone}: {kind}"
          + "".join(f"\n  {c['local']} {c['offset']} ({c['abbrev']})"
                    f" = {c['utc']}" for c in result["candidates"]))
    return 0


def cmd_convert(args):
    naive, zone = parse_local(args.time), parse_zone(args.zone)
    target = parse_zone(args.to)
    resolved = resolve(naive, zone, fold=args.fold, gap=args.gap)
    rows = []
    for aware in resolved:
        try:
            converted = aware.astimezone(target)
        except OverflowError as exc:
            raise _range_error(
                f"{args.time} in {args.zone} shown in {args.to}") from exc
        rows.append({"from": describe(aware), "to": describe(converted)})
    lines = [f"{r['from']['local']} {r['from']['offset']} {r['from']['zone']}"
             f"  ->  {r['to']['local']} {r['to']['offset']} {r['to']['zone']}"
             f"  ({r['to']['utc']})" for r in rows]
    _emit({"conversions": rows}, args.json, "\n".join(lines))
    return 0


def cmd_add(args):
    """Add a duration. 'absolute' adds elapsed time; 'wall' adds to the
    clock reading (what a calendar reminder means). Across a DST jump
    they differ, and Foldline says so instead of picking silently."""
    naive, zone = parse_local(args.time), parse_zone(args.zone)
    delta = parse_duration(args.duration)
    start = resolve(naive, zone, fold=args.fold, gap=args.gap)
    if len(start) != 1:
        raise InputError("--fold both cannot be combined with add")
    start = start[0]
    try:
        if args.mode == "absolute":
            result = (start.astimezone(UTC) + delta).astimezone(zone)
        else:
            result = resolve(naive + delta, zone,
                             fold=args.fold, gap=args.gap)[0]
    except OverflowError as exc:
        raise _range_error(
            f"{args.time} in {args.zone} plus {args.duration}") from exc
    other_mode = "wall" if args.mode == "absolute" else "absolute"
    try:
        if other_mode == "absolute":
            other = (start.astimezone(UTC) + delta).astimezone(zone)
        else:
            other = resolve(naive + delta, zone,
                            fold=args.fold, gap=args.gap)[0]
        differs = other != result
    except (RefusedTime, OverflowError):
        other, differs = None, True
    payload = {"start": describe(start), "duration": args.duration,
               "mode": args.mode, "result": describe(result),
               "modes_differ": differs}
    text = (f"{describe(start)['local']} {describe(start)['offset']} "
            f"{args.zone} + {args.duration} ({args.mode}) = "
            f"{describe(result)['local']} {describe(result)['offset']}")
    if differs:
        text += ("\nnote: wall-clock and absolute addition disagree here "
                 "(a DST transition is crossed)"
                 + (f"; {other_mode} would give "
                    f"{describe(other)['local']} "
                    f"{describe(other)['offset']}" if other else
                    f"; {other_mode} lands in a gap/fold"))
    _emit(payload, args.json, text)
    return 0



def cmd_next_transition(args):
    naive, zone = parse_local(args.time), parse_zone(args.zone)
    start = resolve(naive, zone)[0]
    result = next_transition(zone, start)
    payload = {"zone": args.zone, "after": describe(start),
               "next_transition": result}
    if result is None:
        text = (f"no offset transition in {args.zone} within two years "
                f"after {args.time}")
    else:
        text = (f"next transition in {args.zone}: {result['at_utc']} "
                f"({result['offset_before']} -> {result['offset_after']}, "
                f"clocks {'jump forward (gap)' if result['kind']=='gap' else 'fall back (fold)'})")
    _emit(payload, args.json, text)
    return 0

def cmd_batch(args):
    """Verify a JSON batch from a file (or stdin with '-').

    Input is either a JSON array of items, or an object
    {"items": [...], "to_zone": ..., "fold": ..., "gap": ...};
    --to/--fold/--gap flags override the object's defaults.
    Exit code: 0 when every item verifies, 2 when any item (or the
    batch itself) is bad input, otherwise 3 when any item is a
    refused gap/fold. The full structured result is printed either
    way, so a partial batch is still usable.
    """
    if args.path == "-":
        raw = sys.stdin.read()
    else:
        try:
            with open(args.path, encoding="utf-8") as fh:
                raw = fh.read()
        except OSError as exc:
            raise InputError(
                f"cannot read batch file {args.path!r}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputError(f"batch input is not valid JSON: {exc}") from exc
    defaults = {"to_zone": None, "fold": "error", "gap": "error"}
    if isinstance(data, dict):
        unknown = sorted(set(data) - {"items", "to_zone", "fold", "gap"})
        if unknown:
            raise InputError("unknown batch key(s): " + ", ".join(unknown))
        if "items" not in data:
            raise InputError('batch object needs an "items" array')
        for key in defaults:
            if data.get(key) is not None:
                defaults[key] = data[key]
        items = data["items"]
    elif isinstance(data, list):
        items = data
    else:
        raise InputError("batch input must be a JSON array of items or "
                         'an object with an "items" array')
    if args.to is not None:
        defaults["to_zone"] = args.to
    if args.fold is not None:
        defaults["fold"] = args.fold
    if args.gap is not None:
        defaults["gap"] = args.gap

    payload = verify_batch(items, **defaults)
    lines = []
    for entry in payload["results"]:
        result = entry["result"]
        head = f"#{entry['index']} {result['status']}"
        if result["status"] == "ok":
            conv = result["conversions"][0]
            line = (f"{head} ({result['kind']}): "
                    f"{conv['from']['local']} {conv['from']['offset']} "
                    f"{conv['from']['zone']}")
            if "to" in conv:
                line += (f" -> {conv['to']['local']} "
                         f"{conv['to']['offset']} {conv['to']['zone']}")
            if len(result["conversions"]) > 1:
                line += f" (+{len(result['conversions']) - 1} more)"
            lines.append(line)
        else:
            lines.append(f"{head}: {result['detail']}")
    s = payload["summary"]
    lines.append(f"summary: {s['ok']}/{s['total']} ok, "
                 f"{s['refused']} refused, {s['error']} error")
    _emit(payload, args.json, "\n".join(lines))
    if s["error"]:
        return 2
    if s["refused"]:
        return 3
    return 0


def cmd_schema(args):
    """Print the JSON Schemas, or write them to --output PATH."""
    text = json.dumps(export_schemas(), indent=2) + "\n"
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as fh:
                fh.write(text)
        except OSError as exc:
            raise InputError(
                f"cannot write schema file {args.output!r}: {exc}"
            ) from exc
        print(f"wrote {args.output}")
    else:
        sys.stdout.write(text)
    return 0


def _emit(payload, as_json, text):
    print(json.dumps(payload, indent=2) if as_json else text)


def build_parser():
    p = argparse.ArgumentParser(
        prog="foldline",
        description="Timezone conversion that refuses to guess "
                    "gap/fold local times.")
    p.add_argument("--version", action="version",
                   version=f"foldline {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp):
        sp.add_argument("time", help="'YYYY-MM-DD HH:MM[:SS]' wall clock")
        sp.add_argument("zone", help="IANA timezone, e.g. America/New_York")
        sp.add_argument("--json", action="store_true")

    def policies(sp):
        sp.add_argument("--fold", choices=["error", "earlier", "later",
                                           "both"], default="error",
                        help="how to treat a twice-occurring local time")
        sp.add_argument("--gap", choices=["error", "shift"], default="error",
                        help="how to treat a never-occurring local time")

    sp = sub.add_parser("classify", help="is this local time normal/gap/fold?")
    common(sp)
    sp.set_defaults(func=cmd_classify)

    sp = sub.add_parser("convert", help="convert between zones")
    common(sp)
    sp.add_argument("--to", required=True, help="target IANA timezone")
    policies(sp)
    sp.set_defaults(func=cmd_convert)

    sp = sub.add_parser("add", help="add an ISO-8601 duration")
    common(sp)
    sp.add_argument("duration", help="ISO-8601 duration, e.g. P1DT2H, PT90M")
    sp.add_argument("--mode", choices=["absolute", "wall"],
                    default="absolute")
    policies(sp)
    sp.set_defaults(func=cmd_add)

    sp = sub.add_parser("next-transition",
                        help="when does this zone next change offset?")
    common(sp)
    sp.set_defaults(func=cmd_next_transition)

    sp = sub.add_parser(
        "batch", help="verify many times from a JSON file (or stdin)")
    sp.add_argument("path", nargs="?", default="-",
                    help="JSON batch file, or '-' for stdin (default)")
    sp.add_argument("--to", default=None,
                    help="default target IANA timezone for all items")
    sp.add_argument("--fold", choices=["error", "earlier", "later",
                                       "both"], default=None,
                    help="default fold policy for all items")
    sp.add_argument("--gap", choices=["error", "shift"], default=None,
                    help="default gap policy for all items")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_batch)

    sp = sub.add_parser("schema",
                        help="print/export the JSON Schemas")
    sp.add_argument("-o", "--output", default=None,
                    help="write the schema document to this path "
                         "instead of stdout")
    sp.set_defaults(func=cmd_schema)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except RefusedTime as exc:
        print(f"refused ({exc.kind}): {exc.detail}", file=sys.stderr)
        return 3
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (OverflowError, OSError) as exc:
        print(f"error: out of representable range: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
