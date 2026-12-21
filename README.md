# Foldline

**Code Olympics Winter Championship 2026 — Precision discipline**

A timezone converter that refuses to guess. Most datetime libraries
silently "resolve" two kinds of local times:

- **Gap times** never occur, because clocks jump forward
  (`2026-03-08 02:30` in `America/New_York`).
- **Fold times** occur twice, because clocks fall back
  (`2026-11-01 01:30` in `America/New_York` is both `-04:00` and `-05:00`).

Python's `zoneinfo` attaches an offset to both without telling you, which
is how scheduling bugs are born. Foldline detects gap/fold/normal by
round-tripping through UTC, explains exactly what you handed it, and
only converts when the answer is unambiguous — or when you explicitly
pick a side. Wrong input fails loudly with a specific reason and a
distinct exit code; nothing is ever silently repaired.

## Run it

Python 3.9+, standard library only, no install step:

```bash
python3 foldline.py classify "2026-11-01 01:30" America/New_York
# 2026-11-01 01:30 in America/New_York: fold
#   2026-11-01 01:30:00 -04:00 (EDT) = 2026-11-01 05:30:00 UTC
#   2026-11-01 01:30:00 -05:00 (EST) = 2026-11-01 06:30:00 UTC

python3 foldline.py convert "2026-11-01 01:30" America/New_York --to Asia/Shanghai
# refused (fold): ... occurs twice ... Re-run with --fold earlier|later|both.  (exit 3)

python3 foldline.py convert "2026-11-01 01:30" America/New_York --to Asia/Shanghai --fold both
python3 foldline.py convert "2026-03-08 02:30" America/New_York --to UTC --gap shift
# shifts forward past the gap, preserving minutes-into-the-gap: 03:30 -04:00

python3 foldline.py add "2026-03-08 00:30" America/New_York PT2H --mode absolute
# 03:30 -04:00, plus a note that wall-clock addition would land in the gap
```

Every command accepts `--json`. Exit codes: `0` ok, `2` bad input,
`3` gap/fold refused.

## Run the tests

```bash
python3 -m unittest discover -s tests -v
```

28 tests, all against real IANA tzdb transitions: US/EU one-hour jumps
with exact boundary seconds, Lord Howe's 30-minute DST, Sydney's
reversed seasons, Samoa's skipped day (2011-12-30), Kathmandu `+05:45`,
Chatham `+13:45`, and a hostile-input battery (impossible dates, leap
seconds, offsets posing as wall clocks, full-width digits, injection
strings, year/month durations whose length is undefined).

## Design decisions

- **Refuse by default.** `--fold`/`--gap` policies are opt-in; the
  default answer to an ambiguous question is an explanation, not a coin
  flip. This is the whole point of the tool.
- **Detection by round-trip, not by transition tables.** A candidate
  instant is real iff local → UTC → local reproduces the same wall time
  and offset. That stays correct for 30-minute shifts, date-line skips
  and historical oddities without special cases.
- **Wall vs absolute addition are different operations.** `add --mode
  wall` moves the clock reading (calendar semantics); `--mode absolute`
  moves elapsed time. When they disagree, Foldline prints both instead
  of hiding the difference.
- **Strict parsers.** Wall clocks must be exactly
  `YYYY-MM-DD HH:MM[:SS]`; durations are ISO-8601 without years/months
  (their length depends on the start date, so accepting them would be
  another silent guess). Fixed offsets like `+08:00` are rejected as
  zones because they carry no DST rules.
- **Standard library only**, so a judge can run it from a clean checkout
  with zero setup.

## AI use

Built with an AI coding assistant (Muse) during the competition window:
the assistant wrote the code and tests from the author's brief, and the
author reviewed the gap/fold semantics, the refusal-by-default policy
and the test cases. All code was written inside the 18–21 Dec 2026
window; commit history shows the build.

## License

MIT
