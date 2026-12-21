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

def _round_trips(aware):
    """True if aware -> UTC -> same zone reproduces the same wall time."""
    back = aware.astimezone(UTC).astimezone(aware.tzinfo)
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
    total = int(delta.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


def describe(aware):
    return {
        "local": aware.strftime("%Y-%m-%d %H:%M:%S"),
        "zone": str(aware.tzinfo),
        "offset": _fmt_offset(aware.utcoffset()),
        "abbrev": aware.tzname(),
        "utc": aware.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "epoch": int(aware.timestamp()),
    }


def resolve(naive, zone, fold="error", gap="error"):
    """Turn a wall-clock reading into one aware datetime, or refuse.

    fold: 'error' (default), 'earlier', 'later', 'both'
    gap:  'error' (default), 'shift' (move forward past the gap by the
          exact gap length, preserving minutes-into-the-gap)
    Returns a list of aware datetimes (two only when fold='both').
    """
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
        shifted = naive + gap_len
        kind2, cand2 = classify(shifted, zone)
        if kind2 == "normal":
            return cand2
    raise RefusedTime("gap",
                      f"{naive} never occurs in {zone}: clocks jump "
                      f"{_fmt_offset(before)} -> {_fmt_offset(after)} "
                      f"({gap_len} gap). Re-run with --gap shift to move "
                      "forward past the gap.")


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
        rows.append({"from": describe(aware),
                     "to": describe(aware.astimezone(target))})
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
    if args.mode == "absolute":
        result = (start.astimezone(UTC) + delta).astimezone(zone)
    else:
        result = resolve(naive + delta, zone,
                         fold=args.fold, gap=args.gap)[0]
    other_mode = "wall" if args.mode == "absolute" else "absolute"
    try:
        if other_mode == "absolute":
            other = (start.astimezone(UTC) + delta).astimezone(zone)
        else:
            other = resolve(naive + delta, zone,
                            fold=args.fold, gap=args.gap)[0]
        differs = other != result
    except RefusedTime:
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


def _emit(payload, as_json, text):
    print(json.dumps(payload, indent=2) if as_json else text)


def build_parser():
    p = argparse.ArgumentParser(
        prog="foldline",
        description="Timezone conversion that refuses to guess "
                    "gap/fold local times.")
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
